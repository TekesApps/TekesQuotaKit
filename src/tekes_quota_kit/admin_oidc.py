"""Confidential OIDC client for the operator console."""

import secrets
import time
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.httpx_client import OAuth2Client
from authlib.oauth2.rfc6749.errors import OAuth2Error
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from .admin_auth import COOKIE, SESSION_TTL, AdminAccounts, _token_hash
from .core import utc_now
from .models import (
    AdminOidcBinding,
    AdminOidcFlow,
    AdminOidcLogoutEvent,
    AdminOidcSession,
    AdminSession,
)
from .oidc_config import OidcConfig, https_url, identity_key

FLOW_COOKIE = "tq_oidc_flow"
FLOW_TTL = timedelta(minutes=5)
CLOCK_SKEW = timedelta(seconds=5)
EVENT = "http://schemas.openid.net/event/backchannel-logout"


class Provider:
    def __init__(self, config: OidcConfig):
        self.config = config
        self.callback = config.public_base_url + "/v1/admin/oidc/callback"

    def metadata(self):
        response = httpx.get(self.config.issuer.rstrip("/") + "/.well-known/openid-configuration")
        response.raise_for_status()
        data = response.json()
        if data["issuer"] != self.config.issuer or not all(
            https_url(data[key]) for key in ("authorization_endpoint", "token_endpoint", "jwks_uri")
        ):
            raise ValueError("Invalid OIDC discovery metadata")
        return data

    def client(self):
        return OAuth2Client(
            self.config.client_id,
            self.config.client_secret,
            redirect_uri=self.callback,
            scope="openid",
            code_challenge_method="S256",
            timeout=8,
        )

    def claims(self, raw: str, uri: str, required: list[str]):
        response = httpx.get(uri)
        response.raise_for_status()
        header = jwt.get_unverified_header(raw)
        keys = [
            key
            for key in response.json()["keys"]
            if key.get("use", "sig") == "sig"
            and ("kid" not in header or key.get("kid") == header["kid"])
            and key.get("alg", "RS256") == "RS256"
            and key["kty"] == "RSA"
        ]
        if len(keys) != 1:
            raise ValueError("Missing or ambiguous signing key")
        claims = jwt.decode(
            raw,
            jwt.PyJWK.from_dict(keys[0]).key,
            algorithms=["RS256"],
            audience=self.config.client_id,
            issuer=self.config.issuer,
            leeway=CLOCK_SKEW,
            options={"require": ["iss", "aud", "iat", *required]},
        )
        return claims


def oidc_router(accounts: AdminAccounts) -> APIRouter:
    router = APIRouter(prefix="/v1/admin/oidc")
    config = accounts.oidc
    if config is None:
        return router
    provider = Provider(config)
    cookie_path = urlsplit(config.public_base_url).path + "/v1/admin"
    flow_path = cookie_path + "/oidc/callback"

    @router.get("/login")
    def start():
        browser, nonce, verifier = (secrets.token_urlsafe(n) for n in (32, 32, 48))
        try:
            metadata = provider.metadata()
            with provider.client() as client:
                location, state = client.create_authorization_url(
                    metadata["authorization_endpoint"],
                    nonce=nonce,
                    code_verifier=verifier,
                )
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise HTTPException(503, "Identity provider unavailable") from None
        now = utc_now()
        with accounts.kit.sessions.begin() as db:
            db.execute(delete(AdminOidcFlow).where(AdminOidcFlow.expires_at <= now))
            db.add(
                AdminOidcFlow(
                    state_hash=_token_hash(state),
                    browser_hash=_token_hash(browser),
                    verifier=verifier,
                    nonce=nonce,
                    expires_at=now + FLOW_TTL,
                )
            )
        response = RedirectResponse(location, status_code=303)
        response.set_cookie(
            FLOW_COOKIE,
            browser,
            max_age=300,
            path=flow_path,
            httponly=True,
            secure=True,
            samesite="lax",
        )
        return response

    @router.get("/callback")
    def callback(request: Request):
        browser = request.cookies.get(FLOW_COOKIE, "")
        state = request.query_params.get("state", "")
        code = request.query_params.get("code", "")
        with accounts.kit.sessions.begin() as db:
            flow = db.scalar(
                select(AdminOidcFlow)
                .where(AdminOidcFlow.state_hash == _token_hash(state))
                .with_for_update()
            )
            if (
                not flow
                or flow.expires_at <= utc_now()
                or not secrets.compare_digest(flow.browser_hash, _token_hash(browser))
            ):
                raise HTTPException(400, "Invalid or expired sign-in")
            db.delete(flow)
        if not code or "error" in request.query_params:
            raise HTTPException(400, "Sign-in did not complete")
        try:
            metadata = provider.metadata()
            with provider.client() as client:
                tokens = client.fetch_token(
                    metadata["token_endpoint"],
                    grant_type="authorization_code",
                    code=code,
                    code_verifier=flow.verifier,
                )
            claims = provider.claims(
                tokens["id_token"], metadata["jwks_uri"], ["exp", "sub", "nonce"]
            )
            if (
                claims["nonce"] != flow.nonce
                or claims.get("azp", config.client_id) != config.client_id
                or (
                    isinstance(claims["aud"], list)
                    and len(claims["aud"]) > 1
                    and "azp" not in claims
                )
                or not claims["sub"]
                or "events" in claims
                or ("sid" in claims and not isinstance(claims["sid"], str))
            ):
                raise ValueError("Invalid login claims")
        except (
            httpx.HTTPError,
            OAuthError,
            OAuth2Error,
            jwt.PyJWTError,
            KeyError,
            ValueError,
            TypeError,
        ):
            raise HTTPException(401, "Cannot verify provider sign-in") from None
        try:
            token = accounts.federated_login(
                config.issuer, claims["sub"], claims.get("sid"), claims
            )
        except HTTPException as exc:
            accounts.record_request(
                "oidc",
                "sign-in denied",
                identity_key(config.issuer, claims["sub"]),
                exc.status_code,
            )
            raise
        response = RedirectResponse(config.public_base_url + "/admin", status_code=303)
        response.delete_cookie(
            FLOW_COOKIE, path=flow_path, secure=True, httponly=True, samesite="lax"
        )
        response.set_cookie(
            COOKIE,
            token,
            max_age=int(SESSION_TTL.total_seconds()),
            path=cookie_path,
            secure=True,
            httponly=True,
            samesite="strict",
        )
        return response

    def logout_event(token: str):
        try:
            metadata = provider.metadata()
            claims = provider.claims(token, metadata["jwks_uri"], ["jti", "events"])
            sid, sub = claims.get("sid"), claims.get("sub")
            if (
                not isinstance(claims["events"], dict)
                or claims["events"].get(EVENT) != {}
                or "nonce" in claims
                or not claims["jti"]
                or not (sid or sub)
                or (sid is not None and not isinstance(sid, str))
                or time.time() - claims["iat"] > FLOW_TTL.total_seconds()
            ):
                raise ValueError("Invalid logout claims")
        except httpx.HTTPError:
            raise HTTPException(503, "Identity provider unavailable") from None
        except (jwt.PyJWTError, KeyError, ValueError, TypeError):
            raise HTTPException(400, "Invalid logout notification") from None
        key = identity_key(config.issuer, claims["jti"])
        with accounts.kit.sessions.begin() as db:
            now = utc_now()
            db.execute(delete(AdminOidcLogoutEvent).where(AdminOidcLogoutEvent.expires_at <= now))
            try:
                with db.begin_nested():
                    # An accepted iat may lead our clock by up to CLOCK_SKEW.
                    db.add(
                        AdminOidcLogoutEvent(event_key=key, expires_at=now + FLOW_TTL + CLOCK_SKEW)
                    )
                    db.flush()
            except IntegrityError:
                # A committed duplicate already revoked this event's sessions.
                if (
                    db.scalar(
                        select(AdminOidcLogoutEvent.id)
                        .where(AdminOidcLogoutEvent.event_key == key)
                        .with_for_update()
                    )
                    is None
                ):
                    raise
                return
            sessions = select(AdminOidcSession.session_id)
            if sid:
                sessions = sessions.where(
                    AdminOidcSession.sid_key == identity_key(config.issuer, sid)
                )
            if sub:
                sessions = (
                    sessions.join(AdminSession, AdminSession.id == AdminOidcSession.session_id)
                    .join(
                        AdminOidcBinding,
                        AdminOidcBinding.admin_user_id == AdminSession.admin_user_id,
                    )
                    .where(AdminOidcBinding.identity_key == identity_key(config.issuer, sub))
                )
            # Select session ids before updating the same table (MySQL target table restriction).
            ids = list(db.scalars(sessions))
            if ids:
                db.execute(
                    update(AdminSession)
                    .where(AdminSession.id.in_(ids), AdminSession.revoked_at.is_(None))
                    .values(revoked_at=now)
                )
            accounts._record(db, "oidc", "backchannel logout", f"{len(ids)} matched sessions")

    @router.post("/backchannel-logout")
    async def backchannel(request: Request):
        if (
            request.headers.get("content-type", "").split(";")[0]
            != "application/x-www-form-urlencoded"
        ):
            raise HTTPException(400, "Expected form-encoded notification")
        try:
            tokens = parse_qs((await request.body()).decode("ascii")).get("logout_token", [])
        except UnicodeDecodeError:
            raise HTTPException(400, "Invalid notification encoding") from None
        if len(tokens) != 1:
            raise HTTPException(400, "Expected one logout token")
        await run_in_threadpool(logout_event, tokens[0])
        return Response(status_code=200, headers={"Cache-Control": "no-store"})

    return router
