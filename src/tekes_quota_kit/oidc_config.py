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

    @classmethod
    def from_env(cls):
        keys = ("ISSUER", "CLIENT_ID", "CLIENT_SECRET", "PUBLIC_BASE_URL")
        values = [os.getenv("TEKES_QUOTA_OIDC_" + name, "") for name in keys]
        if not any(values):
            return None
        if not all(values) or not all(https_url(values[i]) for i in (0, 3)):
            raise ValueError("OIDC requires full client settings and HTTPS issuer/public base URLs")
        return cls(*values[:3], values[3].rstrip("/"))
