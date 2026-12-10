"""Deployment-owned OIDC client configuration."""

import hashlib
import json
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit


def identity_key(issuer: str, identifier: str) -> str:
    return hashlib.sha256(json.dumps([issuer, identifier]).encode()).hexdigest()


def https_url(value: str) -> bool:
    url = urlsplit(value)
    return bool(
        url.scheme == "https"
        and url.hostname
        and not (url.username or url.password or url.query or url.fragment)
    )


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    public_base_url: str

    roles_claim: str = ""
    groups_claim: str = ""
    required_group: str = ""
    required_org: str = ""
    only: bool = False

    @property
    def grant_policy(self) -> str | None:
        if self.roles_claim:
            return hashlib.sha256(
                json.dumps(
                    [
                        self.issuer,
                        self.client_id,
                        self.roles_claim,
                        self.groups_claim,
                        self.required_group,
                        self.required_org,
                    ]
                ).encode()
            ).hexdigest()
        return None

    def operator_role(self, claims: dict, known_roles: tuple[str, ...]) -> str | None:
        if claims.get("org") != self.required_org:
            return None
        roles = claims.get(self.roles_claim)
        groups = claims.get(self.groups_claim)
        if not all(
            isinstance(items, list) and all(isinstance(s, str) and s for s in items)
            for items in (roles, groups)
        ):
            return None
        recognized = [r for r in roles if r in known_roles]
        if len(recognized) == 1 and self.required_group in groups:
            return recognized[0]
        return None

    @classmethod
    def from_env(cls):
        keys = ("ISSUER", "CLIENT_ID", "CLIENT_SECRET", "PUBLIC_BASE_URL")
        values = [os.getenv("TEKES_QUOTA_OIDC_" + name, "") for name in keys]
        policy = [
            os.getenv("TEKES_QUOTA_OIDC_" + k, "")
            for k in ("ROLES_CLAIM", "GROUPS_CLAIM", "REQUIRED_GROUP", "REQUIRED_ORG")
        ]
        if any(policy) and (not all(s.strip() for s in policy) or policy[0] == policy[1]):
            raise ValueError(
                "OIDC grant policy requires distinct role/group claims, site group and organization"
            )
        only = os.getenv("TEKES_QUOTA_OIDC_ONLY", "0")
        if only not in ("0", "1"):
            raise ValueError("TEKES_QUOTA_OIDC_ONLY must be 0 or 1")
        if only == "0" and not any(values + policy):
            return None
        if not all(values) or not all(https_url(values[i]) for i in (0, 3)):
            raise ValueError("OIDC requires full client settings and HTTPS issuer/public base URLs")
        return cls(*values[:3], values[3].rstrip("/"), *policy, only=only == "1")
