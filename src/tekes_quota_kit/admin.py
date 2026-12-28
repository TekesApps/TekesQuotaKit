"""Authenticated administration views and one-time client provisioning."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import datetime
from importlib.resources import files
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import Numeric, and_, case, cast, func, or_, select

from . import __version__
from .admin_auth import (
    COOKIE,
    SESSION_TTL,
    AdminAccountError,
    AdminAccounts,
    cookie_path,
    cookie_secure,
    require_admin_factory,
)
from .core import (
    MEMBERSHIP_ROLE,
    QuotaError,
    QuotaKit,
    SubjectId,
    _period,
    normalize_subject,
    utc_now,
)
from .models import (
    Assignment,
    Client,
    Ledger,
    Level,
    LevelPackageAdmission,
    LevelPackageCharge,
    LevelPackageUsage,
    Limit,
    Package,
    PackageCharge,
    PackageGrant,
    Quota,
    Service,
    ServiceMember,
    SubjectPackages,
    Tenant,
    Token,
    TokenItem,
    Usage,
)

TABLES = {
    model.__tablename__: model
    for model in (
        Client,
        Level,
        LevelPackageAdmission,
        LevelPackageCharge,
        LevelPackageUsage,
        Quota,
        Limit,
        Assignment,
        SubjectPackages,
        Package,
        PackageGrant,
        PackageCharge,
        Service,
        ServiceMember,
        Usage,
        Token,
        TokenItem,
        Ledger,
    )
}
PRIVATE_COLUMNS = {"key_hash", "token_hash"}
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"}
SAFE_CODE = re.compile(r"^[A-Za-z0-9._-]+$")


ASSET_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.(js|css|svg|woff2)$")
ASSET_TYPES = {
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "svg": "image/svg+xml",
    "woff2": "font/woff2",
}
# antd injects component styles at runtime, so styles need 'unsafe-inline'. Scripts do not.
PAGE_CSP = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data: blob:; font-src 'self' data:; "
        "frame-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
}
_INLINE_SCRIPT_RE = re.compile(r"<script(?:\s[^>]*)?>(.*?)</script>", re.DOTALL | re.IGNORECASE)


def _manual_csp(html: str) -> dict[str, str]:
    hashes = [
        f"'sha256-{base64.b64encode(hashlib.sha256(body.encode('utf-8')).digest()).decode('ascii')}'"
        for body in _INLINE_SCRIPT_RE.findall(html)
    ]
    script_src = " ".join(hashes) if hashes else "'none'"
    return {
        "Content-Security-Policy": (
            f"default-src 'none'; script-src {script_src}; style-src 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self' data:; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
        ),
        "Referrer-Policy": "no-referrer",
    }


def _asset_bytes(name: str) -> bytes:
    return files("tekes_quota_kit").joinpath("admin_assets", name).read_bytes()


def _asset(name: str) -> str:
    return _asset_bytes(name).decode("utf-8")


def _usage_limit_context(
    db, tenant: str, rows: list[Usage], *, now: datetime | None = None
) -> dict[int, dict]:
    """Usage is the membership counter, not the independently ordered package counters.

    Batch the page's lookups. Old counters lack historical limit snapshots, so do not
    present today's limit as the cap for an old or differently configured period.
    """
    if not rows:
        return {}
    now = now or utc_now()
    assignments = db.scalars(
        select(Assignment)
        .where(
            Assignment.tenant_id == tenant,
            Assignment.subject_id.in_({r.subject_id for r in rows}),
            Assignment.package_code == "membership",
            Assignment.revoked_at.is_(None),
            Assignment.effective_at <= now,
            Assignment.expires_at.is_(None) | (Assignment.expires_at > now),
        )
        .order_by(Assignment.sort_order, Assignment.id)
    ).all()
    by_subject = {}
    for assignment in assignments:
        by_subject.setdefault(assignment.subject_id, assignment)
    limits = db.scalars(
        select(Limit).where(
            Limit.tenant_id == tenant,
            Limit.level_code.in_({a.level_code for a in assignments}),
            Limit.quota_code.in_({r.quota_code for r in rows}),
        )
    ).all()
    by_limit = {(r.level_code, r.quota_code): r for r in limits}
    result = {}
    for row in rows:
        item = {"limit_value": None, "limit_mode": None, "limit_status": "unavailable"}
        assignment = by_subject.get(row.subject_id)
        limit = by_limit.get((assignment.level_code, row.quota_code)) if assignment else None
        if limit is not None:
            try:
                start, end = _period(now, limit.period_kind, limit.timezone, assignment)
            except QuotaError:
                pass
            else:
                if (start, end) == (row.period_start, row.period_end):
                    item.update(
                        limit_value=limit.limit_value,
                        limit_mode=limit.limit_mode,
                        limit_status="current",
                    )
                else:
                    item["limit_status"] = "historical"
        result[row.id] = item
    return result


def _order_usage_by_consumption(db, query, tenant: str, direction: str, now: datetime):
    # Match the same first active membership as _usage_limit_context, without
    # loading every usage counter into memory or sorting only the current page.
    membership = (
        select(Assignment.id)
        .where(
            Assignment.tenant_id == Usage.tenant_id,
            Assignment.subject_id == Usage.subject_id,
            Assignment.package_code == "membership",
            Assignment.revoked_at.is_(None),
            Assignment.effective_at <= now,
            Assignment.expires_at.is_(None) | (Assignment.expires_at > now),
        )
        .order_by(Assignment.sort_order, Assignment.id)
        .limit(1)
        .correlate(Usage)
        .scalar_subquery()
    )
    periods = db.execute(
        select(Limit.period_kind, Limit.timezone)
        .where(Limit.tenant_id == tenant, Limit.limit_mode == "finite", Limit.limit_value > 0)
        .distinct()
    ).all()
    matches = []
    for kind, timezone in periods:
        if kind == "level_term":
            continue
        # Calendar periods do not depend on an Assignment.
        start, end = _period(now, kind, timezone, None)
        matches.append(
            and_(
                Limit.period_kind == kind,
                Limit.timezone == timezone,
                Usage.period_start == start,
                Usage.period_end == end,
            )
        )
    matches.append(
        and_(
            Limit.period_kind == "level_term",
            Usage.period_start == func.coalesce(Assignment.term_start, Assignment.effective_at),
            Usage.period_end == func.coalesce(Assignment.term_end, Assignment.expires_at),
        )
    )
    ratio = case(
        (
            and_(Limit.limit_mode == "finite", Limit.limit_value > 0, or_(*matches)),
            cast(Usage.used_units, Numeric(40, 16)) / func.nullif(Limit.limit_value, 0),
        ),
        else_=None,
    )
    return (
        query.outerjoin(Assignment, Assignment.id == membership)
        .outerjoin(
            Limit,
            and_(
                Limit.tenant_id == Usage.tenant_id,
                Limit.level_code == Assignment.level_code,
                Limit.quota_code == Usage.quota_code,
            ),
        )
        .order_by(
            ratio.is_(None).asc(),
            ratio.desc() if direction == "desc" else ratio.asc(),
            Usage.id.desc(),
        )
    )


class TenantRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    # Omitted or null keeps the stored definition.
    subject_id_definition: str | None = Field(default=None, max_length=500)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128)
    new_password: str | None = Field(default=None, max_length=128)


class OperatorStatus(BaseModel):
    status: Literal["active", "disabled"]


class ProvisionRequest(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=64)
    # Ignored for the `membership` role, which is not bound to a Service.
    service_code: str = Field(default="", max_length=64)
    role: str = Field(
        pattern=r"^(issuer|provider|consumer|membership|default_catalog|default_init)$"
    )
    base_url: str = Field(min_length=8, max_length=512)
    rotate: bool = False
    # What `subject_id` means in this business system. Saved on the business system; required
    # until one is stored, then optional (the stored one is reused).
    subject_id_definition: str | None = Field(default=None, max_length=500)


def _validated_base_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(char.isspace() for char in value)
    ):
        raise HTTPException(status_code=400, detail="Invalid API base URL")
    return value.rstrip("/")


# Both contracts carry the same rule, so the member-sync side and the Service side of a
# business system are told the same thing: one user ID scheme, chosen by the business system.
SUBJECT_ID_RULE = (
    "One string ID per person (1 to 128 characters of A-Z a-z 0-9 . _ : @ -, case-sensitive; "
    "a positive integer is accepted and read as its decimal string), chosen by the business "
    "system; member sync and every Service request must send the same ID for the same person"
)


def _user_id_rule(definition: str) -> list[str]:
    return [
        "## User ID rule (read first)",
        "",
        "Every request about a user carries that user's ID as `subject_id` (in the body) or",
        "`X-Subject-ID` (in a header). Kit does not define or look up user IDs. The business",
        "system chooses which ID to use, for example the primary key of its user table. The one",
        "rule is that it is the same ID everywhere.",
        "",
        "In this business system, `subject_id` is defined as:",
        "",
        *[f"> {line}" for line in definition.splitlines()],
        "",
        "`subject_id` is a string of 1 to 128 characters from `A-Z a-z 0-9 . _ : @ -`, such as",
        "a user table ID or a WeChat union_id. A positive JSON integer is also accepted and read",
        'as its decimal string, so `42` and `"42"` are the same user. Responses always return',
        "`subject_id` as a string. Kit compares IDs exactly: case matters and leading zeros are",
        'kept, so `"042"` and `"42"`, or `"AbC"` and `"abc"`, are different users.',
        "",
        "Rules:",
        "",
        "- Member registration and every Service request (redeem, issue, use, settle, balance)",
        "  must send the same ID for the same person. Kit matches them by this ID only.",
        "- Use exactly one kind of ID. Do not mix in an openid, phone number, member card number,",
        "  or order ID in some places. Convert any other identifier to the chosen ID before",
        "  calling Kit.",
        "- The ID must be stable for the life of the account and never reused for another",
        "  person. Switching to another kind of ID later creates new users whose quota is not",
        "  merged with the old ones.",
        "- If the member-sync side and the Service side are different services or teams, agree",
        "  on this ID before going live.",
        "",
        "A mismatch is silent until a request is made: the user is registered as a member under",
        "one ID, the Service request arrives with another, and Kit rejects it with HTTP 409",
        "`no_level` as if the user were not a member.",
        "",
        "Check before go-live: register one test user through member sync, then make one Service",
        "request with the same `subject_id`. Success means the IDs line up; `no_level` means they",
        "do not.",
        "",
    ]


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _base_url_note(base: str) -> list[str]:
    """Spell out that a loopback `api_base_url` is the production server's, not a workstation's."""
    host = (urlsplit(base).hostname or "").lower()
    if host not in LOOPBACK_HOSTS and not host.startswith("127."):
        return []
    return [
        "",
        f"**About `api_base_url` ({base}).** This is a loopback address on the business",
        "system's production server, where Kit runs next to the business backend. Only a",
        "process on that same server can reach it. It is not the `127.0.0.1` of a developer's",
        "workstation: calling it from a laptop reaches nothing, or whatever happens to listen",
        "there. Deploy the code that uses this credential on that production server. For local",
        "development, run your own Kit instance or ask the administrator for a test environment",
        "address; do not expose the production Kit to the internet to make local calls work.",
    ]


def _client_guide(
    client_id: str,
    key: str,
    config: ProvisionRequest,
    service: Service,
    metering_mode: str | None,
    members: list[dict],
    subject_id_definition: str,
) -> str:
    """Produce an agent-readable integration contract and the one plaintext client key."""
    base = _validated_base_url(config.base_url)
    values = {
        "schema": "tekes-quotakit-client/v1",
        "client_id": client_id,
        "tenant_id": config.tenant_id,
        "service_code": config.service_code,
        "role": config.role,
        "api_base_url": base,
        "client_key": key,
        "subject_id_definition": subject_id_definition,
        "subject_id_rule": SUBJECT_ID_RULE,
        "service_id": service.id,
        "enabled": service.enabled,
        "status": service.status,
        "service_kind": service.service_kind,
        "redemption_mode": service.redemption_mode,
        "quota_code": service.quota_code,
        "metering_mode": metering_mode,
        "charge_units": service.charge_units,
        "session_ttl_seconds": service.session_ttl_seconds,
        "configured_children": members,
    }
    lines = [
        f"# TekesQuotaKit client: {client_id}",
        "",
        "## Instructions for the client agent",
        "",
        "This is the complete integration contract for this one client credential.",
        "Read the configuration below and implement only the permitted flow for this role.",
        "Move `client_key` into the trusted backend's secret store or environment.",
        "Never commit this file or key, echo it in logs, or expose it to a browser or miniapp.",
        "Do not call admin APIs or use the Kit operator sessions or the deployment token secret.",
        "If this file is lost, ask an administrator to rotate the client; Kit stores only a hash.",
        "",
        *_user_id_rule(subject_id_definition),
        "## Exact configuration values",
        "",
        "```json",
        json.dumps(values, ensure_ascii=False, indent=2),
        "```",
        *_base_url_note(base),
        "",
        "`client_key` is the HTTP Bearer credential. It is not a use token.",
        "A use token is returned by `redeem` or `issue` for one subject and operation.",
        "`configured_children` lists current parent-child mappings; `max_uses: null` is unlimited.",
        "Service availability: HTTP 403 `service_disabled` means the Service exists but is",
        "disabled; HTTP 404 `unknown_service` means it does not exist in this tenant.",
        "Do not start work on either rejection. Existing accounting may still finish.",
        "",
        "Kit snapshots the mappings at redeem, so use that response's `authorized_services`",
        "when deciding which child may be used by a particular token.",
        "",
        "## Values supplied at runtime",
        "",
        "| Value | Source |",
        "| --- | --- |",
        "| `subject_id` | User ID string (or positive integer) from the client backend's auth |",
        "| `X-Subject-ID` | The same authenticated user ID on use or balance requests |",
        "| session `request_key` | Stable business session ID; retries reuse the same key |",
        "| attempt `request_key` | Stable ID of one child attempt; a real repeat gets a new key |",
        "| `token` | The preceding Kit redeem or issue response; retain per session |",
        "| `child_service_code` | A code from that token's `authorized_services` |",
        "| `duration_seconds` | Optional 60–86400 seconds chosen by the client backend |",
        "",
        "## Prerequisite: the user must be a member",
        "",
        "Kit only admits a `subject_id` that holds an active Level in this business system, and",
        "matches it to member registration by the ID rule above.",
        'Any other user is rejected with HTTP 409 `no_level`; treat that as "not a member".',
        "This client cannot add members. The business system keeps the member list in Kit",
        "through its separate member-sync client (role `membership`).",
        "",
        "## Permitted flow",
        "",
    ]
    if service.quota_code is None:
        lines.append(
            "This Service has no direct Quota. A parent Service credential must redeem it."
        )
    elif metering_mode == "reported_usage":
        if config.role in {"issuer", "consumer"}:
            lines.extend(
                [
                    f"1. `POST {base}/v1/token` with the Bearer credential.",
                    "   Body: `subject_id` from authentication, the integer `service_id` above,",
                    "   and one stable business `request_key`. Save the returned token.",
                ]
            )
        if config.role in {"provider", "consumer"}:
            lines.extend(
                [
                    f"2. `POST {base}/v1/token/settle` with the Bearer credential.",
                    "   Body: the issued `token` and the actual nonnegative `consumed_units`.",
                ]
            )
    elif service.redemption_mode == "durable":
        if config.role in {"provider", "consumer"}:
            lines.extend(
                [
                    f"1. `POST {base}/v1/redeem` with the Bearer credential.",
                    "   Body: authenticated `subject_id`, the `service_code` above,",
                    "   a stable session `request_key`; optional `duration_seconds`.",
                    "   Success charges `charge_units`. Save `token` and `authorized_services`.",
                    f"2. `POST {base}/v1/use` before each child operation.",
                    "   Headers: Bearer credential and `X-Subject-ID` for the same user.",
                    "   Body: token, authorized `child_service_code`, attempt `request_key`.",
                    "   Repeated attempts use new keys. `use` never charges Quota again.",
                    f"3. `POST {base}/v1/stop` with the Bearer credential and token.",
                    "   This closes the token. If it expires first, later `use` fails.",
                ]
            )
        else:
            lines.append("Durable redeem/use/stop require a provider or consumer role.")
    elif service.redemption_mode == "instant":
        if config.role in {"provider", "consumer"}:
            lines.extend(
                [
                    f"`POST {base}/v1/redeem` with the Bearer credential.",
                    "Body: authenticated `subject_id`, the `service_code` above,",
                    "and a stable business `request_key`. Success charges one use.",
                    "The same key returns 409 `already_redeemed` with the original token.",
                ]
            )
        else:
            lines.append("Instant redeem requires a provider or consumer credential.")
    if config.role in {"issuer", "consumer"}:
        lines.append(f"`GET {base}/v1/quota` with `X-Subject-ID` reads display balance only.")
    lines.extend(
        [
            "",
            "Stop the business operation when Kit rejects admission or use.",
            "A balance query never grants permission. Never invent a subject ID or a use token.",
            "Use only your client key. Operator sessions and the token secret stay with Kit.",
            "",
        ]
    )
    return "\n".join(lines)


def _download(client_id: str, guide: str) -> Response:
    return Response(
        guide,
        media_type="text/markdown; charset=utf-8",
        headers={
            **NO_STORE,
            "Content-Disposition": f'attachment; filename="{client_id}-quotakit.md"',
        },
    )


def _subject_id_definition(kit: QuotaKit, tenant: str, supplied: str | None) -> str:
    """Return the business system's definition, setting it from `supplied` the first time.

    Every contract of a business system quotes the same definition, so the member-sync side
    and the Service side are told the same thing about user IDs. Once set, it changes only
    through PUT /v1/admin/tenants/{tenant} (the console's 业务系统 page), never by issuing.
    """
    text = (supplied or "").strip()
    now = utc_now()
    with kit.sessions.begin() as db:
        row = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant))
        stored = row.subject_id_definition if row is not None else None
        if stored and text and text != stored:
            raise HTTPException(
                status_code=409,
                detail="用户 ID 定义已设定，签发时不能修改。请到“用户与接入 → 业务系统”修改",
            )
        if text and not stored:
            if row is None:
                row = Tenant(tenant_id=tenant, name=tenant, created_at=now, updated_at=now)
                db.add(row)
            row.subject_id_definition, row.updated_at = text, now
            stored = text
    if not stored:
        raise HTTPException(
            status_code=400,
            detail="请填写用户 ID 定义：说明 subject_id 对应业务系统里的哪个用户 ID",
        )
    return stored


def _levels(kit: QuotaKit, tenant: str) -> list[dict]:
    """Levels of a business system with the Limits each grants, for the member-sync contract."""
    with kit.sessions() as db:
        limits = db.scalars(select(Limit).where(Limit.tenant_id == tenant)).all()
        return [
            {
                "level_code": code,
                "limits": [
                    {
                        "quota_code": limit.quota_code,
                        "limit_mode": limit.limit_mode,
                        "limit_value": limit.limit_value,
                        "period_kind": limit.period_kind,
                        "timezone": limit.timezone,
                    }
                    for limit in limits
                    if limit.level_code == code
                ],
            }
            for code in db.scalars(
                select(Level.level_code).where(Level.tenant_id == tenant).order_by(Level.level_code)
            )
        ]


def _membership_guide(
    client_id: str,
    key: str,
    tenant_id: str,
    base_url: str,
    levels: list[dict],
    subject_id_definition: str,
) -> str:
    """Integration contract for a member-sync client, which maintains subject Levels."""
    base = _validated_base_url(base_url)
    values = {
        "schema": "tekes-quotakit-membership/v1",
        "client_id": client_id,
        "tenant_id": tenant_id,
        "role": "membership",
        "api_base_url": base,
        "client_key": key,
        "subject_id_definition": subject_id_definition,
        "subject_id_rule": SUBJECT_ID_RULE,
        "levels": levels,
    }
    example_expiry = "2026-11-08T00:00:00+08:00"
    lines = [
        f"# TekesQuotaKit member sync: {client_id}",
        "",
        "## Instructions for the client agent",
        "",
        "This is the complete contract for one member-sync credential. With it the business",
        "system keeps Kit's member list in step with its own memberships. Kit admits a user to",
        "a Service only while the user holds an active Level here.",
        "Move `client_key` into the trusted backend's secret store or environment.",
        "Never commit this file or key, echo it in logs, or expose it to a browser or miniapp.",
        "This credential can only manage members of this business system. It cannot call",
        "Services and cannot change rules.",
        "",
        *_user_id_rule(subject_id_definition),
        "## Exact configuration values",
        "",
        "```json",
        json.dumps(values, ensure_ascii=False, indent=2, default=str),
        "```",
        *_base_url_note(base),
        "",
        "`levels` lists the Level codes you may assign and the Limits each one grants.",
        "",
        "## What to send",
        "",
        "Send only users who hold a membership, not every user. `subject_id` follows the user",
        "ID rule above: the same ID the Service clients send for that person.",
        "`expires_at` is ISO 8601 with a timezone offset, for example",
        f"`{example_expiry}`; omit it for a membership without an end date.",
        "",
        "`renew_term` marks a real purchase or renewal. Set it to `true` on those events. It",
        "starts a new membership term and lets `expires_at` change. Use `false` when you only",
        "re-send the current state, for example during reconciliation. If a `false` request",
        "returns 400 `term_change_requires_renewal`, the expiry differs from Kit's, which means",
        "a renewal happened; send it again with `true`.",
        "",
        "Every call takes `Authorization: Bearer <client_key>`.",
        "",
        "## 1. Initial import, once at go-live",
        "",
        f"`POST {base}/v1/members/batch`, at most 500 items per call:",
        "",
        "```json",
        json.dumps(
            {
                "items": [
                    {
                        "subject_id": "42",
                        "level_code": levels[0]["level_code"] if levels else "member",
                        "expires_at": example_expiry,
                        "renew_term": True,
                    }
                ]
            },
            ensure_ascii=False,
            indent=2,
        ),
        "```",
        "",
        'The response is `{"total": n, "failed": k, "results": [...]}`, one result per',
        "item with `ok`, and `code` and `message` when it failed. Items are applied one by one,",
        "so a failure does not undo the others. Fix and resend only the failed items.",
        "",
        "## 2. On membership purchase or renewal",
        "",
        f"`PUT {base}/v1/members/{{subject_id}}`",
        "",
        "```json",
        json.dumps(
            {
                "level_code": levels[0]["level_code"] if levels else "member",
                "expires_at": example_expiry,
                "renew_term": True,
            },
            ensure_ascii=False,
            indent=2,
        ),
        "```",
        "",
        "The response returns the member's current Level, start, and expiry.",
        "",
        "For the user's entitlements, call `GET " + base + "/v1/members/{subject_id}/usage`.",
        "Each Quota's `service_details` includes `service_code`, `status` and boolean `enabled`;",
        "disabled Services are omitted; incoming is preview only and cannot be invoked.",
        "The `services` list includes only enabled entries.",
        "Keep this credential on your trusted backend; do not send it to the miniapp.",
        "",
        "## 3. On refund, cancellation, or account deletion",
        "",
        f"`DELETE {base}/v1/members/{{subject_id}}` ends the membership now. The response",
        "`ended` is `true` if a membership was active and `false` if there was none, so the",
        "call is safe to repeat. History is kept. A membership that simply expires needs no call.",
        "",
        "## 4. Checking one member",
        "",
        f"`GET {base}/v1/members/{{subject_id}}` returns `member: null` when the user has no",
        "active Level, otherwise the Level, start, and expiry. Use it for reconciliation.",
        "",
        "## Errors",
        "",
        "| Status | Code | Meaning |",
        "| --- | --- | --- |",
        "| 401 | `unauthorized` | Wrong key, or the key is not a member-sync credential |",
        "| 404 | `unknown_level` | `level_code` is not one of the Levels above |",
        "| 400 | `invalid_expiry` | `expires_at` is not after now |",
        "| 400 | `term_change_requires_renewal` | Expiry changed without `renew_term: true` |",
        "| 422 | (validation) | Malformed body or `subject_id` |",
        "",
        "Retry on network errors with the same body; all calls are safe to repeat.",
        "",
    ]
    return "\n".join(lines)


def _default_plan_guide(
    client_id: str,
    key: str,
    tenant: str,
    base_url: str,
    role: str,
    subject_id_definition: str,
) -> str:
    """One-time server credential contract for default-plan consumer endpoints."""
    read_only = role == "default_catalog"
    endpoint = (
        "GET /v1/default-plans?limit=100&offset=0"
        if read_only
        else "POST /v1/subjects/{subject_id}/default-initialization"
    )
    capability = (
        "read the tenant default-plan catalog" if read_only else "initialize a subject once"
    )
    lines = [
        "# TekesQuotaKit default plan client",
        "",
        f"Client ID: `{client_id}`",
        f"Tenant: `{tenant}` (bound to this credential; do not send a tenant in requests)",
        f"Role: `{role}`",
        f"API base URL: `{base_url}`",
        f"Client key (server-side secret): `{key}`",
        "",
        f"This credential may only {capability}. It is not a member-sync or service credential.",
        "The key is shown only in this download and is stored hashed by TekesQuotaKit.",
        "Keep this file private; do not commit it or expose the key to a browser.",
        "",
        "## Subject ID",
        f"Use this tenant's configured subject ID: `{subject_id_definition}`.",
        "Keep the same stable ID already used throughout this tenant. It is 1–128 ASCII letters,",
        "digits, `. _ : @ -`; pure numeric values must be positive.",
        "Case and leading zeroes matter.",
        "See the shared v1 contract for",
        "request fields, response facts, replay semantics, pagination and errors.",
        "",
        "## Endpoint",
        f"`{endpoint}` with `Authorization: Bearer <client key>`.",
        "",
    ]
    if read_only:
        lines.extend(
            [
                "Read pages with `limit=100` and offsets 0, 100, and so on through `total`.",
                "Items include disabled plans for display; do not offer disabled plans for new",
                "assignments.",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "Send backend-confirmed estate and binding IDs. QuotaKit records them for audit;",
                "it does not verify estate ownership.",
                "",
                "```json",
                "{",
                '  "default_plan_id": "plan ID from the saved binding snapshot",',
                '  "source": {"system": "skzy", "event": "first_estate_binding",',
                '             "estate_id": "verified estate ID",',
                '             "binding_id": "stable binding ID"}',
                "}",
                "```",
                "A successful response is the durable initialization fact (`status: applied`, UTC",
                "`applied_at`, ordered string `package_ids`). On retry for this subject, keep the",
                "original plan and source. A replay returns the first fact with `replayed: true`,",
                "even if the retry names a different plan. Report no award until success.",
                "",
            ]
        )
    lines.extend(
        [
            "## Errors",
            "",
            "- 401 `unauthorized` or existing `detail`: missing, invalid, or wrong role.",
            "- 404 `default_plan_not_found`: the requested plan is unknown in this tenant.",
            "- 409 `default_plan_disabled`: retain the binding snapshot; retry after correction.",
            "- 422 FastAPI `detail`: invalid subject ID or malformed body.",
            "- 503 `default_initialization_unavailable`: service/database failure; retry the same",
            "  subject and snapshot.",
            "",
            "The catalog endpoint reports failures as 503 `default_catalog_unavailable`.",
            "Coded errors use the existing `{code, message}` domain-error body.",
            "",
            "The catalog credential includes disabled plans and is read-only. The initializer",
            "cannot read the catalog. Keep the two credentials separate and server-side.",
            "",
        ]
    )
    return "\n".join(lines)


def create_admin_router(kit: QuotaKit, accounts: AdminAccounts, authenticate) -> APIRouter:
    router = APIRouter()
    require_admin = require_admin_factory(accounts)
    security = require_admin_factory(accounts, "security_admin")
    audit = require_admin_factory(accounts, "auditor")

    @router.get("/admin", response_class=HTMLResponse)
    def page() -> HTMLResponse:
        html = _asset("index.html")
        if accounts.oidc:
            mode = "only" if accounts.oidc.only else "enabled"
            html = html.replace('<div id="root"', f'<div data-oidc="{mode}" id="root"')
        return HTMLResponse(html, headers={**NO_STORE, **PAGE_CSP})

    @router.get("/admin/manual", response_class=HTMLResponse)
    def admin_manual() -> HTMLResponse:
        html = _asset("quota-manual.html")
        return HTMLResponse(html, headers={**NO_STORE, **_manual_csp(html)})

    @router.get("/admin/assets/{name}")
    def asset(name: str) -> Response:
        if not ASSET_NAME.fullmatch(name):
            raise HTTPException(status_code=404)
        try:
            body = _asset_bytes(f"assets/{name}")
        except FileNotFoundError:
            raise HTTPException(status_code=404) from None
        media_type = ASSET_TYPES[name.rsplit(".", 1)[1]]
        # Hashed file names are immutable; the page itself is never cached.
        return Response(
            body,
            media_type=media_type,
            headers={
                "Cache-Control": "public, max-age=31536000, immutable",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.post("/v1/admin/session/login")
    def login(payload: LoginRequest, request: Request, response: Response) -> dict:
        if request.headers.get("X-Admin-Request") != "1":
            raise HTTPException(status_code=403, detail="缺少请求保护头")
        path = cookie_path(request)
        try:
            token = accounts.login(payload.username.strip(), payload.password, payload.new_password)
        except AdminAccountError as exc:
            raise HTTPException(400, str(exc)) from exc
        user = accounts.session_user(token)
        if user is None:
            # A security operator can revoke this session while login is completing.
            raise HTTPException(401, "登录已失效，请重新登录")
        response.set_cookie(
            COOKIE,
            token,
            max_age=int(SESSION_TTL.total_seconds()),
            path=path,
            secure=cookie_secure(request),
            httponly=True,
            samesite="strict",
        )
        response.headers.update(NO_STORE)
        return {"data": {**user, "via": "session", "version": __version__}}

    from .appearance import appearance, save_appearance

    router.add_api_route(
        "/v1/admin/appearance", appearance, methods=["GET"], include_in_schema=False
    )
    theme_admin = require_admin_factory(accounts, "system_admin")

    @router.post("/v1/admin/appearance", include_in_schema=False)
    def update_appearance(body: dict, user: dict = Depends(theme_admin)) -> dict:  # noqa: B008
        return save_appearance(body)

    @router.get("/v1/admin/session")
    # `require_admin` is a closure, which postponed annotations cannot resolve inside
    # Annotated[...]; a default-argument dependency avoids that.
    def session(user: dict = Depends(require_admin)) -> dict:  # noqa: B008
        # The console shows the version that is actually running.
        return {"data": {**user, "version": __version__}}

    @router.post("/v1/admin/session/logout")
    def logout(
        request: Request,
        response: Response,
        user: dict = Depends(require_admin),  # noqa: B008
    ) -> dict:
        token = (
            request.headers["Authorization"].removeprefix("Bearer ")
            if user["via"] == "bearer"
            else request.cookies[COOKIE]
        )
        accounts.logout(token)
        response.delete_cookie(COOKIE, path=cookie_path(request))
        return {"data": {"status": "logged_out"}}

    @router.get("/v1/admin/operators", dependencies=[Depends(security)])
    def operators() -> dict:
        return {"data": accounts.list()}

    @router.post("/v1/admin/operators/{username}/revoke")
    def revoke(username: str, operator: dict = Depends(security)) -> dict:  # noqa: B008
        try:
            accounts.revoke(username, actor=operator["username"])
        except AdminAccountError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"data": {"status": "revoked"}}

    @router.put("/v1/admin/operators/{username}/status")
    def operator_status(
        username: str,
        payload: OperatorStatus,
        operator: dict = Depends(security),  # noqa: B008
    ) -> dict:
        try:
            accounts.set_status(username, payload.status, actor=operator["username"])
        except AdminAccountError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"data": {"status": payload.status}}

    @router.get("/v1/admin/audit/operations", dependencies=[Depends(audit)])
    def audit_operations() -> dict:
        return {"data": accounts.operations()}

    @router.get("/v1/admin/audit/sign-ins", dependencies=[Depends(audit)])
    def audit_sign_ins() -> dict:
        return {"data": accounts.audit_log()}

    @router.get("/v1/admin/tenants", dependencies=[Depends(authenticate)])
    def tenants() -> dict:
        """Registered business systems, plus tenant IDs that only appear in data."""
        with kit.sessions() as db:
            rows = {t.tenant_id: t for t in db.scalars(select(Tenant))}
            registered = {code: row.name for code, row in rows.items()}
            found = set(registered)
            for model in (Level, Quota, Service, Client, Assignment):
                found.update(db.scalars(select(model.tenant_id).distinct()))
        items = [
            {
                "tenant_id": t,
                "name": registered.get(t),
                "registered": t in registered,
                "subject_id_definition": rows[t].subject_id_definition if t in rows else None,
            }
            for t in sorted(found)
        ]
        return {"tenants": sorted(found), "items": items}

    @router.get(
        "/v1/admin/tenants/{tenant}/subjects/{subject_id}/usage",
        dependencies=[Depends(authenticate)],
    )
    def subject_usage(tenant: str, subject_id: SubjectId) -> dict:
        return kit.subject_usage(tenant, subject_id)

    @router.get("/v1/admin/tenants/{tenant}/overview", dependencies=[Depends(authenticate)])
    def overview(tenant: str) -> dict:
        """Counts for the console header. Members are people with an active Level now, not
        assignment rows, which keep history and grow with every renewal or level change."""
        now = utc_now()
        with kit.sessions() as db:

            def count(model) -> int:
                return db.scalar(
                    select(func.count()).select_from(model).where(model.tenant_id == tenant)
                )

            members = db.scalar(
                select(func.count(func.distinct(Assignment.subject_id))).where(
                    Assignment.tenant_id == tenant,
                    Assignment.effective_at <= now,
                    Assignment.revoked_at.is_(None),
                    (Assignment.expires_at.is_(None) | (Assignment.expires_at > now)),
                )
            )
            return {
                "services": count(Service),
                "levels": count(Level),
                "clients": count(Client),
                "active_members": members,
            }

    @router.put("/v1/admin/tenants/{tenant}", dependencies=[Depends(authenticate)])
    def register_tenant(tenant: str, payload: TenantRequest) -> dict:
        if len(tenant) > 64 or not SAFE_CODE.fullmatch(tenant):
            raise HTTPException(
                status_code=400,
                detail="代码只能使用字母、数字和 . _ -，最多 64 个字符",
            )
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="请填写业务系统名称")
        now = utc_now()
        with kit.sessions.begin() as db:
            row = db.scalar(select(Tenant).where(Tenant.tenant_id == tenant))
            if row is None:
                row = Tenant(tenant_id=tenant, name=name, created_at=now, updated_at=now)
                db.add(row)
            else:
                row.name, row.updated_at = name, now
            if payload.subject_id_definition is not None:
                row.subject_id_definition = payload.subject_id_definition.strip() or None
            definition = row.subject_id_definition
        return {"tenant_id": tenant, "name": name, "subject_id_definition": definition}

    @router.get("/v1/admin/tables", dependencies=[Depends(authenticate)])
    def table_names() -> dict:
        return {"tables": list(TABLES)}

    @router.get("/v1/admin/tables/{name}", dependencies=[Depends(authenticate)])
    def table_rows(
        name: str,
        request: Request,
        tenant: str = Query(min_length=1, max_length=64),
        limit: int = Query(default=100, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        consumption_order: Literal["asc", "desc"] | None = None,
    ) -> dict:
        model = TABLES.get(name)
        if model is None:
            raise HTTPException(status_code=404, detail="Unknown table")
        if consumption_order is not None and model is not Usage:
            raise HTTPException(status_code=400, detail="Consumption sorting is only for usage")
        columns = [
            column.name for column in model.__table__.columns if column.name not in PRIVATE_COLUMNS
        ]
        # Any other query parameter is an exact-match filter on a visible column, e.g.
        # ?subject_id=42&quota_code=door_open_count.
        filters = []
        for key, raw in request.query_params.items():
            if key in {"tenant", "limit", "offset", "consumption_order"}:
                continue
            if key not in columns:
                raise HTTPException(status_code=400, detail=f"Cannot filter by {key}")
            column = model.__table__.columns[key]
            kind = column.type.python_type
            if key == "subject_id":
                value = normalize_subject(raw)
                if value is None:
                    raise HTTPException(status_code=400, detail="Invalid subject_id")
            elif kind is int:
                if not raw.lstrip("-").isdigit():
                    raise HTTPException(status_code=400, detail=f"{key} must be an integer")
                value = int(raw)
            elif kind is str:
                value = raw
            else:
                raise HTTPException(status_code=400, detail=f"Cannot filter by {key}")
            filters.append(getattr(model, key) == value)
        with kit.sessions() as db:
            query = select(model)
            if model in {TokenItem, PackageCharge, LevelPackageCharge, LevelPackageAdmission}:
                query = query.join(Token, Token.id == model.token_id).where(
                    Token.tenant_id == tenant
                )
            elif model is LevelPackageUsage:
                query = query.join(Assignment, Assignment.id == model.assignment_id).where(
                    Assignment.tenant_id == tenant
                )
            else:
                query = query.where(model.tenant_id == tenant)
            for condition in filters:
                query = query.where(condition)
            count = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
            now = utc_now()
            query = (
                _order_usage_by_consumption(db, query, tenant, consumption_order or "desc", now)
                if model is Usage
                else query.order_by(model.id.desc())
            )
            rows = db.scalars(query.offset(offset).limit(limit)).all()
            contexts = _usage_limit_context(db, tenant, rows, now=now) if model is Usage else {}
        return {
            "table": name,
            "columns": columns
            + (["limit_value", "limit_mode", "limit_status"] if model is Usage else []),
            "total": count,
            "offset": offset,
            "rows": [
                {
                    **contexts.get(row.id, {}),
                    **{
                        column: (value.isoformat() + "Z" if isinstance(value, datetime) else value)
                        for column in columns
                        if (value := getattr(row, column)) is not None
                    },
                }
                for row in rows
            ],
        }

    @router.post("/v1/admin/clients/{client_id}/provision", dependencies=[Depends(authenticate)])
    def provision(client_id: str, config: ProvisionRequest) -> Response:
        codes = [client_id, config.tenant_id]
        if config.role not in {MEMBERSHIP_ROLE, "default_catalog", "default_init"}:
            codes.append(config.service_code)
        if not all(SAFE_CODE.fullmatch(value) for value in codes):
            raise HTTPException(
                status_code=400,
                detail="Codes may contain letters, numbers, dot, dash, underscore",
            )
        base = _validated_base_url(config.base_url)
        definition = _subject_id_definition(kit, config.tenant_id, config.subject_id_definition)
        key, service = kit.provision_client(
            client_id,
            config.tenant_id,
            config.service_code,
            config.role,
            rotate=config.rotate,
        )
        config.base_url = base
        if config.role in {"default_catalog", "default_init"}:
            return _download(
                client_id,
                _default_plan_guide(
                    client_id, key, config.tenant_id, base, config.role, definition
                ),
            )
        if service is None:
            levels = _levels(kit, config.tenant_id)
            return _download(
                client_id,
                _membership_guide(client_id, key, config.tenant_id, base, levels, definition),
            )
        with kit.sessions() as db:
            quota = db.scalar(
                select(Quota).where(
                    Quota.tenant_id == config.tenant_id,
                    Quota.quota_code == service.quota_code,
                )
            )
            metering_mode = quota.metering_mode if quota else None
            members = [
                {
                    "child_service_code": row.child_service_code,
                    "max_uses": row.max_uses,
                }
                for row in db.scalars(
                    select(ServiceMember)
                    .where(
                        ServiceMember.tenant_id == config.tenant_id,
                        ServiceMember.parent_service_code == config.service_code,
                    )
                    .order_by(ServiceMember.child_service_code)
                )
            ]
        return _download(
            client_id,
            _client_guide(client_id, key, config, service, metering_mode, members, definition),
        )

    return router
