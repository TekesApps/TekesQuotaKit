from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import DATETIME as MySQLDateTime
from sqlalchemy.dialects.mysql import VARCHAR as MySQLVarchar
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


ID_TYPE = BigInteger().with_variant(Integer, "sqlite")
# User IDs are opaque, case-sensitive strings; MySQL must compare them byte for byte.
SUBJECT_ID_TYPE = String(128).with_variant(
    MySQLVarchar(128, charset="ascii", collation="ascii_bin"), "mysql"
)
UTC_DATETIME = MySQLDateTime(fsp=6).with_variant(DateTime(), "sqlite")


class Tenant(Base):
    """A registered business system. Rules, clients and usage are scoped by `tenant_id`."""

    __tablename__ = "tq_tenants"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # What `subject_id` means in this business system, written by an operator, e.g.
    # "数康智医 resident_users.id". Every client contract of the tenant quotes it.
    subject_id_definition: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)


class Client(Base):
    __tablename__ = "tq_clients"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)


class Level(Base):
    __tablename__ = "tq_levels"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    level_code: Mapped[str] = mapped_column(String(64), nullable=False)
    publication_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="test", server_default="test"
    )
    description: Mapped[str | None] = mapped_column(String(2000))
    __table_args__ = (UniqueConstraint("tenant_id", "level_code", name="uq_tq_level_code"),)


class Quota(Base):
    __tablename__ = "tq_quotas"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    quota_code: Mapped[str] = mapped_column(String(64), nullable=False)
    unit_code: Mapped[str] = mapped_column(String(32), nullable=False)
    metering_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str | None] = mapped_column(String(2000))
    __table_args__ = (UniqueConstraint("tenant_id", "quota_code", name="uq_tq_quota_code"),)


class Service(Base):
    __tablename__ = "tq_services"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="enabled", server_default="enabled"
    )
    quota_code: Mapped[str | None] = mapped_column(String(64))
    service_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="atomic")
    redemption_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="instant")
    charge_units: Mapped[int | None] = mapped_column(BigInteger)
    session_ttl_seconds: Mapped[int | None] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(String(2000))
    __table_args__ = (
        UniqueConstraint("tenant_id", "service_code", name="uq_tq_service_code"),
        ForeignKeyConstraint(
            ["tenant_id", "quota_code"], ["tq_quotas.tenant_id", "tq_quotas.quota_code"]
        ),
    )


class ServiceMember(Base):
    __tablename__ = "tq_service_members"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    child_service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    max_uses: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "parent_service_code",
            "child_service_code",
            name="uq_tq_service_member",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "parent_service_code"],
            ["tq_services.tenant_id", "tq_services.service_code"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "child_service_code"],
            ["tq_services.tenant_id", "tq_services.service_code"],
        ),
    )


class Limit(Base):
    __tablename__ = "tq_limits"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    level_code: Mapped[str] = mapped_column(String(64), nullable=False)
    quota_code: Mapped[str] = mapped_column(String(64), nullable=False)
    limit_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    limit_value: Mapped[int | None] = mapped_column(BigInteger)
    period_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(2000))
    __table_args__ = (
        UniqueConstraint("tenant_id", "level_code", "quota_code", name="uq_tq_limit_code"),
        ForeignKeyConstraint(
            ["tenant_id", "level_code"], ["tq_levels.tenant_id", "tq_levels.level_code"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "quota_code"], ["tq_quotas.tenant_id", "tq_quotas.quota_code"]
        ),
    )


class Assignment(Base):
    __tablename__ = "tq_assignments"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    level_code: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    term_start: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    term_end: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    # Existing membership sync keeps one replaceable package backed by tq_usage.
    # Extra Level packages have independent usage; ordering never changes that identity.
    package_code: Mapped[str] = mapped_column(String(64), nullable=False, default="membership")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revoked_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    __table_args__ = (
        Index("ix_tq_assignment_subject", "tenant_id", "subject_id", "effective_at"),
        ForeignKeyConstraint(
            ["tenant_id", "level_code"], ["tq_levels.tenant_id", "tq_levels.level_code"]
        ),
    )


class Usage(Base):
    __tablename__ = "tq_usage"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    quota_code: Mapped[str] = mapped_column(String(64), nullable=False)
    period_start: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    period_end: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    used_units: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "subject_id", "quota_code", "period_start", name="uq_tq_usage_period"
        ),
    )


class SubjectPackages(Base):
    __tablename__ = "tq_subject_packages"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "subject_id", name="uq_tq_subject_packages"),)


class LevelPackageUsage(Base):
    __tablename__ = "tq_level_package_usage"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    assignment_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    quota_code: Mapped[str] = mapped_column(String(64), nullable=False)
    period_start: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    period_end: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    used_units: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    __table_args__ = (
        UniqueConstraint("assignment_id", "quota_code", "period_start", name="uq_tq_level_usage"),
        ForeignKeyConstraint(["assignment_id"], ["tq_assignments.id"]),
    )


class LevelPackageCharge(Base):
    __tablename__ = "tq_level_package_charges"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    assignment_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    legacy_usage_id: Mapped[int | None] = mapped_column(ID_TYPE)
    package_usage_id: Mapped[int | None] = mapped_column(ID_TYPE)
    units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["token_id"], ["tq_tokens.id"]),
        ForeignKeyConstraint(["assignment_id"], ["tq_assignments.id"]),
        ForeignKeyConstraint(["legacy_usage_id"], ["tq_usage.id"]),
        ForeignKeyConstraint(["package_usage_id"], ["tq_level_package_usage.id"]),
        Index("ix_tq_level_charge_token", "token_id"),
    )


class LevelPackageAdmission(Base):
    """Funding anchor for metered work, even if its package expires before settlement."""

    __tablename__ = "tq_level_package_admissions"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    assignment_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    period_start: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    period_end: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    limit_value: Mapped[int | None] = mapped_column(BigInteger)
    __table_args__ = (
        UniqueConstraint("token_id", "assignment_id", name="uq_tq_level_admission"),
        ForeignKeyConstraint(["token_id"], ["tq_tokens.id"]),
        ForeignKeyConstraint(["assignment_id"], ["tq_assignments.id"]),
    )


class Token(Base):
    __tablename__ = "tq_tokens"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    quota_code: Mapped[str] = mapped_column(String(64), nullable=False)
    usage_key: Mapped[str] = mapped_column(String(64), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    issuer_client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_client_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    admitted_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    period_start: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    period_end: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    unit_code: Mapped[str | None] = mapped_column(String(32))
    metering_mode: Mapped[str | None] = mapped_column(String(16))
    limit_value: Mapped[int | None] = mapped_column(BigInteger)
    consumed_units: Mapped[int | None] = mapped_column(BigInteger)
    session_status: Mapped[str | None] = mapped_column(String(16))
    session_expires_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    closed_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "issuer_client_id",
            "subject_id",
            "service_code",
            "request_key",
            name="uq_tq_token_request",
        ),
        Index("ix_tq_unsettled", "status", "admitted_at"),
    )


class TokenItem(Base):
    __tablename__ = "tq_token_items"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    child_service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    slot_no: Mapped[int] = mapped_column(Integer, nullable=False)
    max_uses: Mapped[int | None] = mapped_column(Integer)
    request_key: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="available")
    used_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    __table_args__ = (
        ForeignKeyConstraint(["token_id"], ["tq_tokens.id"]),
        UniqueConstraint("token_id", "child_service_code", "slot_no", name="uq_tq_token_item_slot"),
        UniqueConstraint("token_id", "request_key", name="uq_tq_token_item_request"),
    )


class Ledger(Base):
    __tablename__ = "tq_ledger"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    quota_code: Mapped[str] = mapped_column(String(64), nullable=False)
    usage_key: Mapped[str] = mapped_column(String(64), nullable=False)
    unit_code: Mapped[str] = mapped_column(String(32), nullable=False)
    period_start: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    delta_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    __table_args__ = (
        UniqueConstraint("token_hash", "event_type", name="uq_tq_ledger_token_event"),
        Index("ix_tq_ledger_subject", "tenant_id", "subject_id", "quota_code", "period_start"),
    )


class AdminUser(Base):
    """Operator account for the web administration console. Not tenant scoped."""

    __tablename__ = "tq_admin_users"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    role: Mapped[str | None] = mapped_column(String(32))
    password_changed_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    password_hash: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)


class AdminSession(Base):
    __tablename__ = "tq_admin_sessions"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    admin_user_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    __table_args__ = (
        ForeignKeyConstraint(["admin_user_id"], ["tq_admin_users.id"]),
        Index("ix_tq_admin_session_user", "admin_user_id"),
    )


class AdminOperation(Base):
    __tablename__ = "tq_admin_operations"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(100))
    operation: Mapped[str] = mapped_column(String(256))
    target: Mapped[str] = mapped_column(String(512))
    status: Mapped[int] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = mapped_column(UTC_DATETIME)


class AdminLoginAttempt(Base):
    __tablename__ = "tq_admin_login_attempts"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(100), nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    __table_args__ = (Index("ix_tq_admin_login_attempt", "username", "attempted_at"),)


class Package(Base):
    """Reusable service-specific top-up template; grants snapshot its contents."""

    __tablename__ = "tq_packages"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    package_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    __table_args__ = (
        UniqueConstraint("tenant_id", "package_code", name="uq_tq_package"),
        ForeignKeyConstraint(
            ["tenant_id", "service_code"], ["tq_services.tenant_id", "tq_services.service_code"]
        ),
    )


class PackageGrant(Base):
    """One independently identifiable user package, retained after revocation."""

    __tablename__ = "tq_package_grants"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    grant_code: Mapped[str] = mapped_column(String(64), nullable=False)
    package_code: Mapped[str] = mapped_column(String(64), nullable=False)
    service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    quota_code: Mapped[str] = mapped_column(String(64), nullable=False)
    total_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    used_units: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    effective_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    revoked_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    __table_args__ = (
        UniqueConstraint("tenant_id", "subject_id", "grant_code", name="uq_tq_package_grant"),
        Index("ix_tq_package_subject", "tenant_id", "subject_id", "service_code"),
    )


class PackageCharge(Base):
    """Immutable allocation of a token's charge to an auxiliary grant."""

    __tablename__ = "tq_package_charges"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    grant_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    __table_args__ = (
        UniqueConstraint("token_id", "grant_id", name="uq_tq_package_charge"),
        ForeignKeyConstraint(["token_id"], ["tq_tokens.id"]),
        ForeignKeyConstraint(["grant_id"], ["tq_package_grants.id"]),
    )


class MembershipPurchase(Base):
    """Idempotency receipt for a business-verified membership order, not a payment record."""

    __tablename__ = "tq_membership_purchases"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    order_code: Mapped[str] = mapped_column(String(64), nullable=False)
    level_code: Mapped[str] = mapped_column(String(64), nullable=False)
    expected_level: Mapped[str] = mapped_column(String(64), nullable=False)
    period_days: Mapped[int] = mapped_column(Integer, nullable=False)
    assignment_id: Mapped[int | None] = mapped_column(ID_TYPE)
    created_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    __table_args__ = (
        UniqueConstraint("tenant_id", "order_code", name="uq_tq_membership_purchase"),
        ForeignKeyConstraint(["assignment_id"], ["tq_assignments.id"]),
    )


class DefaultPlan(Base):
    __tablename__ = "tq_default_plans"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    plan_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    __table_args__ = (UniqueConstraint("tenant_id", "plan_id", name="uq_tq_default_plan"),)


class DefaultPlanRevision(Base):
    __tablename__ = "tq_default_plan_revisions"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    packages: Mapped[list] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    __table_args__ = (
        UniqueConstraint("plan_id", "revision", name="uq_tq_default_plan_revision"),
        ForeignKeyConstraint(["plan_id"], ["tq_default_plans.id"]),
    )


class DefaultInitialization(Base):
    __tablename__ = "tq_default_initializations"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    initialization_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False, unique=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    plan_revision_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    default_plan_id: Mapped[str] = mapped_column(SUBJECT_ID_TYPE, nullable=False)
    plan_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[dict] = mapped_column(JSON, nullable=False)
    applied_at: Mapped[datetime] = mapped_column(UTC_DATETIME, nullable=False)
    __table_args__ = (
        UniqueConstraint("tenant_id", "subject_id", name="uq_tq_default_initialization"),
        ForeignKeyConstraint(["plan_revision_id"], ["tq_default_plan_revisions.id"]),
    )


class DefaultInitializationPackage(Base):
    """Immutable issued Level rules; the usual engine still owns counters and charges."""

    __tablename__ = "tq_default_initialization_packages"
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    initialization_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    assignment_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False, unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    limits: Mapped[list] = mapped_column(JSON, nullable=False)
    __table_args__ = (
        UniqueConstraint("initialization_id", "sort_order", name="uq_tq_default_package_order"),
        ForeignKeyConstraint(["initialization_id"], ["tq_default_initializations.id"]),
        ForeignKeyConstraint(["assignment_id"], ["tq_assignments.id"]),
    )


class AdminOidcBinding(Base):
    __tablename__ = "tq_admin_oidc_bindings"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    admin_user_id: Mapped[int] = mapped_column(ID_TYPE, unique=True)
    # Fixed-width lookup preserves case-sensitive issuer/subject identity on all databases.
    identity_key: Mapped[str] = mapped_column(String(64), unique=True)
    issuer: Mapped[str] = mapped_column(String(512))
    subject: Mapped[str] = mapped_column(String(255))
    activated: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (ForeignKeyConstraint(["admin_user_id"], ["tq_admin_users.id"]),)


class AdminOidcGrant(Base):
    __tablename__ = "tq_admin_oidc_grants"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    binding_id: Mapped[int] = mapped_column(ID_TYPE, unique=True)
    policy: Mapped[str] = mapped_column(String(64))
    role: Mapped[str | None] = mapped_column(String(32))
    __table_args__ = (
        ForeignKeyConstraint(["binding_id"], ["tq_admin_oidc_bindings.id"], ondelete="CASCADE"),
    )


class AdminOidcSession(Base):
    __tablename__ = "tq_admin_oidc_sessions"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ID_TYPE, unique=True)
    sid_key: Mapped[str | None] = mapped_column(String(64), index=True)
    __table_args__ = (ForeignKeyConstraint(["session_id"], ["tq_admin_sessions.id"]),)


class AdminOidcFlow(Base):
    __tablename__ = "tq_admin_oidc_flows"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True)
    browser_hash: Mapped[str] = mapped_column(String(64))
    verifier: Mapped[str] = mapped_column(String(96))
    nonce: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(UTC_DATETIME, index=True)


class AdminOidcLogoutEvent(Base):
    __tablename__ = "tq_admin_oidc_logout_events"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    event_key: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTC_DATETIME, index=True)
