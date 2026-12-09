from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from . import __version__
from .admin import create_admin_router
from .admin_auth import UNSAFE_METHODS, AdminAccounts, require_admin_factory
from .admin_oidc import oidc_router
from .core import (
    DEFAULT_CATALOG_ROLE,
    DEFAULT_INIT_ROLE,
    MEMBERSHIP_ROLE,
    QuotaError,
    QuotaKit,
    SubjectId,
)
from .models import Client


class ClientConfig(BaseModel):
    client_id: str = Field(min_length=1, max_length=64)
    key: str = Field(min_length=32)
    tenant_id: str = Field(min_length=1, max_length=64)
    service_code: str = Field(min_length=1, max_length=64)
    role: Literal["issuer", "provider", "consumer", "membership", "default_catalog", "default_init"]


class DefaultPlanPackageConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    level_code: str = Field(min_length=1, max_length=64)
    validity_days: int | None = Field(ge=1, le=3660, strict=True)


class DefaultPlanConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    enabled: bool = Field(strict=True)
    packages: list[DefaultPlanPackageConfig] = Field(min_length=1, max_length=100)


class DefaultPlanUpdate(DefaultPlanConfig):
    revision: int = Field(ge=1, strict=True)


class DefaultPlanStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = Field(strict=True)
    revision: int = Field(ge=1, strict=True)


class DefaultInitializationSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    system: str = Field(min_length=1, max_length=64)
    event: str = Field(min_length=1, max_length=64)
    estate_id: str = Field(min_length=1, max_length=128)
    binding_id: str = Field(min_length=1, max_length=128)


class DefaultInitializationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_plan_id: str = Field(min_length=1, max_length=128)
    source: DefaultInitializationSource
    package_codes: list[
        Annotated[str, StringConstraints(strict=True, min_length=1, max_length=64, pattern=r"\S")]
    ] = Field(default_factory=list, min_length=1, max_length=100)

    @field_validator("package_codes")
    @classmethod
    def unique_package_codes(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Package codes must be unique")
        return value


class DescriptionConfig(BaseModel):
    # Null/omitted preserves existing text; an empty string clears it.
    description: str | None = Field(default=None, max_length=2000)


class LevelConfig(DescriptionConfig):
    publication_status: Literal["test", "formal"] | None = None


class QuotaConfig(DescriptionConfig):
    unit_code: str = Field(min_length=1, max_length=32)
    metering_mode: Literal["per_use", "reported_usage"]


class ServiceConfig(DescriptionConfig):
    # Existing integrations omitting the field must not re-enable a disabled Service.
    enabled: bool | None = Field(default=None, strict=True)
    status: Literal["enabled", "disabled", "incoming"] | None = None
    quota_code: str | None = Field(default=None, min_length=1, max_length=64)
    service_kind: Literal["atomic", "composite"] = "atomic"
    redemption_mode: Literal["instant", "durable"] | None = None
    charge_units: int | None = Field(default=None, gt=0)
    session_ttl_seconds: int | None = Field(default=None, ge=60, le=86400)


class ServiceStatusConfig(BaseModel):
    enabled: bool | None = Field(default=None, strict=True)
    status: Literal["enabled", "disabled", "incoming"] | None = None


class ServiceMemberConfig(BaseModel):
    max_uses: int | None = Field(default=None, gt=0, le=2147483647)


class LimitConfig(DescriptionConfig):
    limit_mode: Literal["finite", "unlimited"]
    limit_value: int | None = Field(default=None, ge=0)
    period_kind: Literal["day", "week", "month", "level_term"]
    timezone: str = "Asia/Shanghai"


class PackageConfig(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    service_code: str = Field(min_length=1, max_length=64)
    units: int = Field(gt=0, le=9223372036854775807, strict=True)


class PackageGrantConfig(BaseModel):
    package_code: str = Field(min_length=1, max_length=64)
    effective_at: datetime | None = None
    expires_at: datetime | None = None
    total_units: int | None = Field(default=None, gt=0, le=9223372036854775807, strict=True)


class MemberRequest(BaseModel):
    level_code: str = Field(min_length=1, max_length=64)
    expires_at: datetime | None = None
    renew_term: bool = False


class MembershipPurchaseRequest(BaseModel):
    level_code: str = Field(min_length=1, max_length=64)
    expected_level: str = Field(min_length=1, max_length=64)
    period_days: int = Field(ge=1, le=3660, strict=True)


class MemberItem(MemberRequest):
    subject_id: SubjectId


class MemberBatch(BaseModel):
    items: list[MemberItem] = Field(min_length=1, max_length=500)


def _utc_naive(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


class AssignmentConfig(BaseModel):
    level_code: str = Field(min_length=1, max_length=64)
    effective_at: datetime | None = None
    expires_at: datetime | None = None
    renew_term: bool = False


class UserLevelPackage(BaseModel):
    id: int | None = Field(default=None, gt=0, strict=True)
    level_code: str = Field(min_length=1, max_length=64)
    effective_at: datetime | None = None
    expires_at: datetime | None = None


class UserLevelPackages(BaseModel):
    revision: int = Field(ge=0, strict=True)
    packages: list[UserLevelPackage] = Field(max_length=100)


class IssueRequest(BaseModel):
    subject_id: SubjectId
    service_id: int = Field(gt=0)
    request_key: str | None = Field(default=None, min_length=1, max_length=128)


class RedeemRequest(BaseModel):
    subject_id: SubjectId
    service_id: int | None = Field(default=None, gt=0)
    service_code: str | None = Field(default=None, min_length=1, max_length=64)
    request_key: str | None = Field(default=None, min_length=1, max_length=128)
    duration_seconds: int | None = Field(default=None, ge=60, le=86400)


class TokenRequest(BaseModel):
    token: str = Field(min_length=1)


class SettleRequest(TokenRequest):
    consumed_units: int | None = Field(default=None, ge=0)


class BeginRequest(BaseModel):
    subject_id: SubjectId
    service_code: str = Field(min_length=1, max_length=64)
    request_key: str = Field(min_length=1, max_length=128)
    duration_seconds: int | None = Field(default=None, ge=60, le=86400)


class UseRequest(TokenRequest):
    child_service_code: str = Field(min_length=1, max_length=64)
    request_key: str = Field(min_length=1, max_length=128)


def create_app(kit: QuotaKit) -> FastAPI:
    app = FastAPI(title="TekesQuotaKit", version=__version__)

    @app.exception_handler(QuotaError)
    async def quota_error(_request, exc: QuotaError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "message": exc.message, **exc.details},
        )

    def bearer(authorization: Annotated[str | None, Header()] = None) -> str:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Bearer credential required")
        return authorization.removeprefix("Bearer ")

    accounts = AdminAccounts(kit)

    @app.middleware("http")
    async def audit_admin_changes(request, call_next):
        response = await call_next(request)
        if request.url.path.endswith(("/v1/admin/oidc/callback", "/v1/admin/oidc/login")):
            response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        actor = getattr(request.state, "operator_name", None)
        if actor and request.method in UNSAFE_METHODS:
            route = request.scope["route"].path
            target = "/".join(str(v) for v in request.path_params.values())

            await run_in_threadpool(
                accounts.record_request,
                actor,
                f"{request.method} {route}",
                target[:512],
                response.status_code,
            )
        return response

    admin = require_admin_factory(accounts, "system_admin")

    def issuer(key: Annotated[str, Depends(bearer)]) -> Client:
        return kit.client(key, "issuer")

    def membership(key: Annotated[str, Depends(bearer)]) -> Client:
        return kit.client(key, MEMBERSHIP_ROLE)

    def provider(key: Annotated[str, Depends(bearer)]) -> Client:
        return kit.client(key, "provider")

    def default_catalog(key: Annotated[str, Depends(bearer)]) -> Client:
        try:
            return kit.client(key, DEFAULT_CATALOG_ROLE)
        except SQLAlchemyError as exc:
            raise QuotaError(
                "default_catalog_unavailable", "Default catalog unavailable", 503
            ) from exc

    def default_initializer(key: Annotated[str, Depends(bearer)]) -> Client:
        try:
            return kit.client(key, DEFAULT_INIT_ROLE)
        except SQLAlchemyError as exc:
            raise QuotaError(
                "default_initialization_unavailable", "Default initialization unavailable", 503
            ) from exc

    @app.get("/v1/default-plans")
    def default_plans(
        caller: Annotated[Client, Depends(default_catalog)],
        limit: int = Query(default=100, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> JSONResponse:
        try:
            result = kit.list_default_plans(caller.tenant_id, limit, offset, summary=True)
        except SQLAlchemyError as exc:
            raise QuotaError(
                "default_catalog_unavailable", "Default catalog unavailable", 503
            ) from exc
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    @app.post("/v1/subjects/{subject_id}/default-initialization")
    def initialize_defaults(
        subject_id: SubjectId,
        payload: DefaultInitializationRequest,
        caller: Annotated[Client, Depends(default_initializer)],
    ) -> JSONResponse:
        try:
            result = kit.initialize_defaults(
                caller.tenant_id,
                subject_id,
                payload.default_plan_id,
                payload.source.model_dump(),
                package_codes=payload.package_codes or None,
            )
        except SQLAlchemyError as exc:
            raise QuotaError(
                "default_initialization_unavailable", "Default initialization unavailable", 503
            ) from exc
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    @app.get("/v1/admin/tenants/{tenant}/default-plans", dependencies=[Depends(admin)])
    def admin_default_plans(
        tenant: str,
        limit: int = Query(default=100, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        return kit.list_default_plans(tenant, limit, offset)

    @app.post("/v1/admin/tenants/{tenant}/default-plans", dependencies=[Depends(admin)])
    def create_default_plan(tenant: str, payload: DefaultPlanConfig) -> dict:
        return kit.create_default_plan(
            tenant, payload.name, payload.enabled, [item.model_dump() for item in payload.packages]
        )

    @app.get("/v1/admin/tenants/{tenant}/default-plans/{plan_id}", dependencies=[Depends(admin)])
    def get_default_plan(tenant: str, plan_id: str) -> dict:
        return kit.get_default_plan(tenant, plan_id)

    @app.patch(
        "/v1/admin/tenants/{tenant}/default-plans/{plan_id}/status", dependencies=[Depends(admin)]
    )
    def set_default_plan_status(tenant: str, plan_id: str, payload: DefaultPlanStatus) -> dict:
        return kit.set_default_plan_enabled(tenant, plan_id, payload.enabled, payload.revision)

    @app.put("/v1/admin/tenants/{tenant}/default-plans/{plan_id}", dependencies=[Depends(admin)])
    def update_default_plan(tenant: str, plan_id: str, payload: DefaultPlanUpdate) -> dict:
        return kit.update_default_plan(
            tenant,
            plan_id,
            payload.name,
            payload.enabled,
            [item.model_dump() for item in payload.packages],
            payload.revision,
        )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.put("/v1/admin/clients/{client_id}", dependencies=[Depends(admin)])
    def put_client(client_id: str, payload: ClientConfig) -> dict:
        if client_id != payload.client_id:
            raise HTTPException(status_code=400, detail="Client ID mismatch")
        kit.put_client(
            payload.client_id, payload.key, payload.tenant_id, payload.service_code, payload.role
        )
        return {"client_id": client_id}

    @app.delete("/v1/admin/tenants/{tenant}/clients/{client_id}", dependencies=[Depends(admin)])
    def delete_client(tenant: str, client_id: str) -> dict:
        kit.delete_client(client_id, tenant)
        return {"client_id": client_id, "deleted": True}

    @app.put("/v1/admin/tenants/{tenant}/quotas/{quota_code}", dependencies=[Depends(admin)])
    def put_quota(tenant: str, quota_code: str, payload: QuotaConfig) -> dict:
        kit.put_quota(
            tenant,
            quota_code,
            payload.unit_code,
            payload.metering_mode,
            description=payload.description,
        )
        return {"quota_code": quota_code}

    @app.put("/v1/admin/tenants/{tenant}/levels/{level_code}", dependencies=[Depends(admin)])
    def put_level(tenant: str, level_code: str, payload: LevelConfig | None = None) -> dict:
        kit.put_level(
            tenant,
            level_code,
            description=payload.description if payload else None,
            publication_status=payload.publication_status if payload else None,
        )
        return {"level_code": level_code}

    @app.put("/v1/admin/tenants/{tenant}/services/{service_code}", dependencies=[Depends(admin)])
    def put_service(tenant: str, service_code: str, payload: ServiceConfig) -> dict:
        service_id = kit.put_service(
            tenant,
            service_code,
            payload.quota_code,
            kind=payload.service_kind,
            redemption_mode=payload.redemption_mode,
            charge_units=payload.charge_units,
            session_ttl_seconds=payload.session_ttl_seconds,
            description=payload.description,
            enabled=payload.enabled,
            status=payload.status,
        )
        return {"service_id": service_id, "service_code": service_code}

    @app.patch(
        "/v1/admin/tenants/{tenant}/services/{service_code}/status", dependencies=[Depends(admin)]
    )
    def set_service_status(tenant: str, service_code: str, payload: ServiceStatusConfig) -> dict:
        return kit.set_service_status(tenant, service_code, payload.status, enabled=payload.enabled)

    @app.put(
        "/v1/admin/tenants/{tenant}/services/{parent}/members/{child}",
        dependencies=[Depends(admin)],
    )
    def put_service_member(
        tenant: str, parent: str, child: str, payload: ServiceMemberConfig
    ) -> dict:
        kit.put_service_member(tenant, parent, child, payload.max_uses)
        return {
            "parent_service_code": parent,
            "child_service_code": child,
            "max_uses": payload.max_uses,
        }

    @app.delete(
        "/v1/admin/tenants/{tenant}/services/{parent}/members/{child}",
        dependencies=[Depends(admin)],
    )
    def delete_service_member(tenant: str, parent: str, child: str) -> dict:
        kit.delete_service_member(tenant, parent, child)
        return {"deleted": True}

    @app.put(
        "/v1/admin/tenants/{tenant}/levels/{level_code}/limits/{quota_code}",
        dependencies=[Depends(admin)],
    )
    def put_limit(tenant: str, level_code: str, quota_code: str, payload: LimitConfig) -> dict:
        kit.put_limit(
            tenant,
            level_code,
            quota_code,
            payload.limit_mode,
            payload.limit_value,
            payload.period_kind,
            payload.timezone,
            description=payload.description,
        )
        return {"level_code": level_code, "quota_code": quota_code}

    @app.put("/v1/admin/tenants/{tenant}/packages/{code}", dependencies=[Depends(admin)])
    def put_package(tenant: str, code: str, payload: PackageConfig) -> dict:
        if not 0 < len(code) <= 64:
            raise HTTPException(422, "Package code must be 1 to 64 characters")
        kit.put_package(tenant, code, payload.name, payload.service_code, payload.units)
        return {"package_code": code}

    @app.delete("/v1/admin/tenants/{tenant}/packages/{code}", dependencies=[Depends(admin)])
    def delete_package(tenant: str, code: str) -> dict:
        kit.delete_package(tenant, code)
        return {"deleted": True}

    @app.put(
        "/v1/admin/tenants/{tenant}/subjects/{subject_id}/packages/{code}",
        dependencies=[Depends(admin)],
    )
    def put_package_grant(
        tenant: str, subject_id: SubjectId, code: str, payload: PackageGrantConfig
    ) -> dict:
        if not 0 < len(code) <= 64:
            raise HTTPException(422, "Grant code must be 1 to 64 characters")
        kit.put_package_grant(
            tenant,
            subject_id,
            code,
            payload.package_code,
            _utc_naive(payload.effective_at),
            _utc_naive(payload.expires_at),
            payload.total_units,
        )
        return {"grant_code": code}

    @app.delete(
        "/v1/admin/tenants/{tenant}/subjects/{subject_id}/packages/{code}",
        dependencies=[Depends(admin)],
    )
    def revoke_package_grant(tenant: str, subject_id: SubjectId, code: str) -> dict:
        kit.revoke_package_grant(tenant, subject_id, code)
        return {"revoked": True}

    @app.put(
        "/v1/admin/tenants/{tenant}/subjects/{subject_id}/level", dependencies=[Depends(admin)]
    )
    def assign(tenant: str, subject_id: SubjectId, payload: AssignmentConfig) -> dict:
        expiry = payload.expires_at
        if expiry is not None and expiry.tzinfo is not None:
            expiry = expiry.astimezone(UTC).replace(tzinfo=None)
        effective = payload.effective_at
        if effective is not None and effective.tzinfo is not None:
            effective = effective.astimezone(UTC).replace(tzinfo=None)
        kit.assign(
            tenant,
            subject_id,
            payload.level_code,
            expiry,
            effective_at=effective,
            renew_term=payload.renew_term,
        )
        return {"subject_id": subject_id, "level_code": payload.level_code}

    @app.get("/v1/admin/tenants/{tenant}/subjects", dependencies=[Depends(admin)])
    def list_subjects(
        tenant: str,
        limit: int = Query(default=10, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        subject_id: Annotated[SubjectId | None, Query()] = None,
        level_code: str | None = None,
    ) -> dict:
        return kit.list_package_subjects(tenant, limit, offset, subject_id, level_code)

    @app.get(
        "/v1/admin/tenants/{tenant}/subjects/{subject_id}/level-packages",
        dependencies=[Depends(admin)],
    )
    def user_level_packages(tenant: str, subject_id: SubjectId) -> dict:
        return kit.user_packages(tenant, subject_id)

    @app.put(
        "/v1/admin/tenants/{tenant}/subjects/{subject_id}/level-packages",
        dependencies=[Depends(admin)],
    )
    def save_user_level_packages(
        tenant: str,
        subject_id: SubjectId,
        payload: UserLevelPackages,
    ) -> dict:
        items = [
            dict(
                id=p.id,
                level_code=p.level_code,
                effective_at=_utc_naive(p.effective_at),
                expires_at=_utc_naive(p.expires_at),
            )
            for p in payload.packages
        ]
        return kit.save_user_packages(tenant, subject_id, items, payload.revision)

    @app.post("/v1/begin")
    def begin(payload: BeginRequest, caller: Annotated[Client, Depends(provider)]) -> dict:
        return kit.begin(
            caller,
            payload.subject_id,
            payload.service_code,
            payload.request_key,
            payload.duration_seconds,
        )

    @app.post("/v1/use")
    def use(
        payload: UseRequest,
        caller: Annotated[Client, Depends(provider)],
        x_subject_id: Annotated[SubjectId, Header()],
    ) -> dict:
        return kit.use(
            payload.token, caller, x_subject_id, payload.child_service_code, payload.request_key
        )

    @app.post("/v1/close")
    def close(
        payload: TokenRequest,
        caller: Annotated[Client, Depends(provider)],
        x_subject_id: Annotated[SubjectId, Header()],
    ) -> dict:
        return kit.close(payload.token, caller, x_subject_id)

    @app.post("/v1/stop")
    def stop(payload: TokenRequest, caller: Annotated[Client, Depends(provider)]) -> dict:
        return kit.settle(payload.token, caller, None)

    @app.post("/v1/token")
    def issue(payload: IssueRequest, caller: Annotated[Client, Depends(issuer)]) -> dict:
        return kit.issue(caller, payload.subject_id, payload.service_id, payload.request_key)

    @app.post("/v1/redeem")
    def redeem(
        payload: RedeemRequest,
        caller: Annotated[Client, Depends(provider)],
    ) -> dict:
        if (payload.service_id is None) == (payload.service_code is None):
            raise HTTPException(status_code=400, detail="Provide exactly one Service identifier")
        service = payload.service_id if payload.service_id is not None else payload.service_code
        return kit.redeem(
            caller, payload.subject_id, service, payload.request_key, payload.duration_seconds
        )

    @app.post("/v1/token/settle")
    def settle(
        payload: SettleRequest,
        caller: Annotated[Client, Depends(provider)],
    ) -> dict:
        return kit.settle(payload.token, caller, payload.consumed_units)

    @app.post("/v1/token/refund")
    def refund(
        payload: TokenRequest,
        caller: Annotated[Client, Depends(provider)],
        x_subject_id: Annotated[SubjectId, Header()],
    ) -> dict:
        return kit.refund(payload.token, caller, x_subject_id)

    @app.post("/v1/token/status")
    def token_status(
        payload: TokenRequest,
        caller: Annotated[Client, Depends(provider)],
        x_subject_id: Annotated[SubjectId, Header()],
    ) -> dict:
        return kit.token_status(payload.token, caller, x_subject_id)

    @app.get("/v1/quota")
    def balance(
        x_subject_id: Annotated[SubjectId, Header()],
        caller: Annotated[Client, Depends(issuer)],
    ) -> dict:
        return kit.balance(caller, x_subject_id)

    @app.get("/v1/tokens/unsettled")
    def unsettled(caller: Annotated[Client, Depends(provider)]) -> list[dict]:
        return kit.unsettled(caller)

    @app.get("/v1/membership/catalog")
    def membership_catalog(caller: Annotated[Client, Depends(membership)]) -> JSONResponse:
        return JSONResponse(
            kit.membership_catalog(caller.tenant_id), headers={"Cache-Control": "no-store"}
        )

    @app.put("/v1/members/{subject_id}/purchases/{order_code}")
    def grant_membership_purchase(
        subject_id: SubjectId,
        order_code: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")],
        payload: MembershipPurchaseRequest,
        caller: Annotated[Client, Depends(membership)],
    ) -> JSONResponse:
        return JSONResponse(
            kit.membership_purchase(
                caller.tenant_id,
                subject_id,
                order_code,
                payload.level_code,
                payload.expected_level,
                payload.period_days,
            ),
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/v1/members/{subject_id}/purchases/{order_code}/revoke")
    def revoke_membership_purchase(
        subject_id: SubjectId,
        order_code: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")],
        payload: MembershipPurchaseRequest,
        caller: Annotated[Client, Depends(membership)],
    ) -> JSONResponse:
        return JSONResponse(
            kit.membership_purchase(
                caller.tenant_id,
                subject_id,
                order_code,
                payload.level_code,
                payload.expected_level,
                payload.period_days,
                revoke=True,
            ),
            headers={"Cache-Control": "no-store"},
        )

    # Member sync: a `membership` client keeps the member list of its own business system.
    @app.put("/v1/members/{subject_id}")
    def put_member(
        subject_id: Annotated[SubjectId, Path()],
        payload: MemberRequest,
        caller: Annotated[Client, Depends(membership)],
    ) -> dict:
        kit.assign(
            caller.tenant_id,
            subject_id,
            payload.level_code,
            _utc_naive(payload.expires_at),
            renew_term=payload.renew_term,
        )
        return {"subject_id": subject_id, "member": kit.membership(caller.tenant_id, subject_id)}

    @app.get("/v1/members/{subject_id}")
    def get_member(
        subject_id: Annotated[SubjectId, Path()],
        caller: Annotated[Client, Depends(membership)],
    ) -> dict:
        return {"subject_id": subject_id, "member": kit.membership(caller.tenant_id, subject_id)}

    @app.get("/v1/members/{subject_id}/usage")
    def member_usage(
        subject_id: Annotated[SubjectId, Path()],
        caller: Annotated[Client, Depends(membership)],
    ) -> dict:
        return kit.subject_usage(caller.tenant_id, subject_id)

    @app.delete("/v1/members/{subject_id}")
    def end_member(
        subject_id: Annotated[SubjectId, Path()],
        caller: Annotated[Client, Depends(membership)],
    ) -> dict:
        return {"subject_id": subject_id, "ended": kit.end_membership(caller.tenant_id, subject_id)}

    @app.post("/v1/members/batch")
    def put_members(payload: MemberBatch, caller: Annotated[Client, Depends(membership)]) -> dict:
        results = []
        for item in payload.items:
            try:
                kit.assign(
                    caller.tenant_id,
                    item.subject_id,
                    item.level_code,
                    _utc_naive(item.expires_at),
                    renew_term=item.renew_term,
                )
                results.append({"subject_id": item.subject_id, "ok": True})
            except QuotaError as exc:
                results.append(
                    {
                        "subject_id": item.subject_id,
                        "ok": False,
                        "code": exc.code,
                        "message": exc.message,
                    }
                )
        failed = sum(1 for r in results if not r["ok"])
        return {"total": len(results), "failed": failed, "results": results}

    app.include_router(oidc_router(accounts))
    app.include_router(create_admin_router(kit, accounts, admin))
    return app
