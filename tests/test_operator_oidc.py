import base64
import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from authlib.integrations.httpx_client import OAuth2Client
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import make_url

from tekes_quota_kit import admin_auth, admin_oidc
from tekes_quota_kit.admin_auth import AdminAccountError, AdminAccounts
from tekes_quota_kit.api import create_app
from tekes_quota_kit.core import QuotaKit, utc_now
from tekes_quota_kit.models import AdminUser, Base
from tekes_quota_kit.operator_bootstrap import bootstrap

ISSUER = "https://identity.example.test/auth"
BASE = "https://console.example.test/quota"
CLIENT = "quota"
PASSWORD = "Strong!Initial83"


@pytest.fixture
def env(monkeypatch, tmp_path):
    for key, value in {
        "ISSUER": ISSUER,
        "PUBLIC_BASE_URL": BASE,
        "CLIENT_ID": CLIENT,
        "CLIENT_SECRET": "secret",
    }.items():
        monkeypatch.setenv("TEKES_QUOTA_OIDC_" + key, value)
    monkeypatch.setattr(admin_auth, "PBKDF2_ROUNDS", 1000)
    url = os.getenv("TEKES_QUOTA_OIDC_TEST_DATABASE_URL")
    if url:
        assert make_url(url).database.startswith("tekes_quota_test_")
    kit = QuotaKit(url or f"sqlite:///{tmp_path}/oidc.db", "test-key-" * 5)
    Base.metadata.create_all(kit.engine)
    accounts = AdminAccounts(kit)
    yield accounts
    if url:
        Base.metadata.drop_all(kit.engine)


def test_operator_cutover_interlocks_with_password_and_preserves_roles(env, tmp_path, monkeypatch):
    accounts = env
    for username, role in [
        ("case", "system_admin"),
        ("other", "security_admin"),
        ("audit", "auditor"),
    ]:
        accounts.create(username, PASSWORD, role)
    old = accounts.login("case", PASSWORD)
    accounts.bind("case", "CaseID")
    with pytest.raises(AdminAccountError, match="already bound"):
        accounts.bind("other", "CaseID")
    accounts.bind("other", "caseid")
    with pytest.raises(HTTPException) as unknown:
        accounts.federated_login(ISSUER, "CASEID", None)
    assert unknown.value.status_code == 403
    barrier = Barrier(2)

    def race_password():
        barrier.wait()
        try:
            return accounts.login("case", PASSWORD)
        except HTTPException as exc:
            assert exc.status_code == 401
            return None

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(race_password)
        barrier.wait()
        token = accounts.federated_login(ISSUER, "CaseID", "session1")
        competing = pending.result()
    assert accounts.session_user(old) is None
    assert not competing or accounts.session_user(competing) is None
    with pytest.raises(AdminAccountError):
        accounts.set_password("case", "Another!Secret238")
    with accounts.kit.sessions.begin() as db:
        user = db.scalar(select(AdminUser).where(AdminUser.username == "case"))
        user.password_changed_at = utc_now() - timedelta(days=110)
    accounts.check_roster()
    with monkeypatch.context() as isolated:
        for key in ("ISSUER", "CLIENT_ID", "CLIENT_SECRET", "PUBLIC_BASE_URL"):
            isolated.delenv("TEKES_QUOTA_OIDC_" + key)
        offline = AdminAccounts(accounts.kit)
        with pytest.raises(AdminAccountError, match="system_admin"):
            offline.check_roster()
        with pytest.raises(HTTPException):
            offline.login("case", PASSWORD)
        assert offline.session_user(token)
        assert TestClient(create_app(accounts.kit)).get("/v1/admin/oidc/login").status_code == 404
    assert set(bootstrap(offline, tmp_path / "handoff")) == {"security_admin", "auditor"}
    assert accounts.session_user(token)["role"] == "system_admin"
    client = TestClient(create_app(accounts.kit))
    bearer = {"Authorization": "Bearer " + token}
    assert client.get("/v1/admin/tables", headers=bearer).is_success
    assert client.get("/v1/admin/operators", headers=bearer).status_code == 403
    assert client.get("/v1/admin/audit/operations", headers=bearer).status_code == 403
    accounts.set_status("case", "disabled")
    assert accounts.session_user(token) is None
    with pytest.raises(AdminAccountError):
        accounts.remove_binding("case", "Another!Secret238")
    accounts.set_status("case", "active")
    token = accounts.federated_login(ISSUER, "CaseID", None)
    accounts.remove_binding("case", "Another!Secret238")
    assert accounts.session_user(token) is None
    assert accounts.session_user(accounts.login("case", "Another!Secret238"))["username"] == "case"
    accounts.remove_binding("other")
    assert accounts.login("other", PASSWORD)
    assert {entry["operation"] for entry in accounts.operations()} >= {
        "switch to OIDC",
        "recover local login",
        "cancel OIDC prebinding",
    }


def test_prefixed_code_flow_and_signed_logout(env, monkeypatch):
    accounts = env
    accounts.create("case", PASSWORD, "auditor")
    accounts.bind("case", "approved")
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    app = create_app(accounts.kit)
    client = TestClient(app, base_url=BASE.split("/quota")[0], follow_redirects=False)
    endpoint = "/v1/admin/oidc"
    assert 'data-oidc="enabled"' in client.get("/admin").text
    auth_request = {}

    def token(claims):
        now = int(time.time())
        return jwt.encode(
            {"iss": ISSUER, "aud": CLIENT, "iat": now, "exp": now + 60, **claims},
            private,
            algorithm="RS256",
            headers={"kid": "key"},
        )

    def provider(request):
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": ISSUER + "/authorize",
                    "jwks_uri": ISSUER + "/keys",
                    "token_endpoint": ISSUER + "/token",
                },
            )
        if request.url.path.endswith("keys"):
            return httpx.Response(200, json={"keys": [{**jwk, "kid": "key"}]})
        assert request.method == "POST" and request.url.path == "/auth/token"
        assert (
            request.headers["authorization"]
            == "Basic " + base64.b64encode(b"quota:secret").decode()
        )
        form = parse_qs(request.content.decode())
        assert form["redirect_uri"] == [BASE + endpoint + "/callback"]
        digest = hashlib.sha256(form["code_verifier"][0].encode()).digest()
        assert (
            base64.urlsafe_b64encode(digest).decode().rstrip("=")
            == auth_request["code_challenge"][0]
        )
        changes = {
            "denied": {"sub": "unassigned"},
            "badnonce": {"nonce": "wrong"},
            "other-client": {"aud": "other"},
            "other-issuer": {"iss": "https://other.example"},
            "expired": {"exp": 5},
            "future": {"iat": int(time.time()) + 30},
            "one": {"iat": int(time.time()) + 1},
        }.get(form["code"][0], {})
        return httpx.Response(
            200,
            json={
                "access_token": "unused",
                "token_type": "Bearer",
                "id_token": token(
                    {
                        "sub": "approved",
                        "sid": form["code"][0],
                        "nonce": auth_request["nonce"][0],
                        **changes,
                    }
                ),
            },
        )

    transport = httpx.MockTransport(provider)
    with httpx.Client(transport=transport) as remote:
        monkeypatch.setattr(admin_oidc.httpx, "get", remote.get)
        monkeypatch.setattr(
            admin_oidc, "OAuth2Client", lambda *a, **kw: OAuth2Client(*a, **kw, transport=transport)
        )

        def signin(code):
            start = client.get(endpoint + "/login")
            assert f"Path=/quota{endpoint}/callback" in start.headers["set-cookie"]
            assert "SameSite=lax" in start.headers["set-cookie"]
            auth_request.update(parse_qs(urlsplit(start.headers["location"]).query))
            assert auth_request["code_challenge_method"] == ["S256"]
            params = {"state": auth_request["state"][0], "code": code}
            # The proxy strips /quota after the browser has selected cookies by their public paths.
            assert client.get(endpoint + "/callback", params=params).status_code == 400
            headers = {"Cookie": "tq_oidc_flow=" + start.cookies["tq_oidc_flow"]}
            result = client.get(endpoint + "/callback", params=params, headers=headers)
            assert (
                client.get(endpoint + "/callback", params=params, headers=headers).status_code
                == 400
            )
            return result

        for code, status in [
            ("badnonce", 401),
            ("denied", 403),
            ("other-client", 401),
            ("other-issuer", 401),
            ("expired", 401),
            ("future", 401),
        ]:
            assert signin(code).status_code == status
        first = signin("one")
        assert first.status_code == 303 and first.headers["location"] == BASE + "/admin"
        assert "Path=/quota/v1/admin;" in first.headers.get_list("set-cookie")[1]
        assert first.headers["referrer-policy"] == "no-referrer"
        one = first.cookies[admin_auth.COOKIE]
        two = signin("two").cookies[admin_auth.COOKIE]

        def logout(claims):
            return client.post(
                endpoint + "/backchannel-logout", data={"logout_token": token(claims)}
            )

        event = {"jti": "e1", "events": {admin_oidc.EVENT: {}}, "sid": "one"}
        for change in [
            {"iss": "other"},
            {"aud": "other"},
            {"iat": 10},
            {"iat": int(time.time()) + 30},
            {"exp": int(time.time()) - 6},
            {"nonce": "n"},
            {"events": {}},
            {"sid": None},
            {"exp": 10},
        ]:
            assert logout({**event, **change}).status_code == 400
        assert accounts.session_user(one)
        assert logout(event).is_success and not accounts.session_user(one)
        assert accounts.session_user(two)
        fresh = signin("one").cookies[admin_auth.COOKIE]
        assert logout(event).is_success and accounts.session_user(fresh)
        # A provider leading by a fraction of a second can cross a NumericDate boundary.
        disable = {
            "jti": "e2",
            "events": {admin_oidc.EVENT: {}},
            "sub": "approved",
            "iat": int(time.time()) + 1,
        }
        assert logout(disable).is_success
        assert not accounts.session_user(two) and not accounts.session_user(fresh)
