# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Before 1.0, minor versions may contain breaking changes.

## [Unreleased]

## [0.23.0] - 2026-12-28

### Added

- Add an interactive operations manual (`操作手册`) to the admin sidebar with a directed concept relationship graph, perspective filters, concise concept comparisons, and one-click offline HTML download.
- Serve the standalone manual at `/admin/manual` with a dedicated SHA-256 script CSP while keeping `/admin` on `script-src 'self'` with `frame-src 'self'`.

## [0.22.0] - 2026-12-24

### Added

- Pick a custom console color alongside the nine presets. Light colors are darkened where needed for white text.

## [0.21.0] - 2026-12-24

### Added

- System administrators can preview and save a shared low-saturation theme for the quota console and its employee login page.

## [0.20.3] - 2026-12-23

### Changed

- Soften the blue console palette while retaining a distinct active navigation marker.

## [0.20.2] - 2026-12-23

### Changed

- Use a blue sidebar, active navigation, buttons and focus indicators to distinguish the quota console from other staff tools.

## [0.20.1] - 2026-12-10

### Added

- Support an OIDC-only operator sign-in policy with automatic anonymous entry and explicit sign-in after console logout.

## [0.20.0] - 2026-12-10

### Added
- Individual operators can sign in with an optional OpenID Connect provider. A bound operator can receive console access based on signed organization, role and site grants.
- Existing deployments should apply both [operator OIDC migrations](docs/operator-security.md#optional-openid-connect) before upgrading. Local operator sign-in remains the default.

## [0.19.0] - 2026-11-27

### Added
- Provision the three operator roles with independent temporary passwords written to private handoff files. Each password can only be used to set the first personal password.

### Changed
- The administration console and API use named system administrators, security administrators and read-only auditors. Scripts authenticate with an individual session. The shared deployment admin key is retired.
- Operator passwords require 12–128 characters, all four character classes and rotation within 90 days. Existing deployments must migrate their admin tables and enroll their operators. See [deployment instructions](docs/deployment.md#web-admin-accounts).

## [0.18.5] - 2026-11-10

### Changed
- Use a toggle switch for the entitlement plan editor's enabled state.

## [0.18.4] - 2026-11-01

### Changed
- Place the day-count input immediately after the day-based radio option on the same line, including narrow screens.

## [0.18.3] - 2026-11-01

### Changed
- Show native radio buttons for day-based or permanent validity; only day-based validity displays the required numeric input.

## [0.18.2] - 2026-11-01

### Changed
- Choose permanent or day-based validity explicitly in entitlement plans. Day-based validity requires a positive integer; an empty field no longer implicitly selects permanent validity.

## [0.18.1] - 2026-11-01

### Changed
- Select existing membership tiers when composing entitlement plans; internal package codes and names are maintained automatically, preserving existing identities.
- Use a full-screen, responsive plan editor with visible save/cancel actions instead of a clipped side-panel table.
- Standardize administrator terminology for membership tiers, entitlement plans, and member entitlements. API fields and grant behavior are unchanged.

## [0.18.0] - 2026-10-31

### Added

- Existing default initialization accepts optional package codes to atomically issue
  a selected subset of the plan in its original order; omitted selection remains full-plan.

### Fixed

- A finite zero term rule no longer forces a permanent package to expire or blocks
  another funded package. Zero-only periodless balances are zero, with no counters or
  fictional dates; actual consumption is denied before creating accounting records.

## [0.17.1] - 2026-10-31

### Fixed

- Private default plans may explicitly use a tenant's test Level without publishing
  it in the membership catalog. Operators can grant a seven-day snapshot of VIP while
  keeping the original VIP publication state and public catalog unchanged.

## [0.17.0] - 2026-10-31

### Added

- Tenant default plans with ordered formal Level packages, immutable revision/issued
  limit snapshots, admin editing and independent catalog/initializer Client roles.
- Once-per-tenant/subject default initialization with atomic additive grants and durable
  replay facts. Per-user validity starts at actual grant time; seven days is 604800 seconds.
- MySQL/SQLite additive migrations, API contract, and a synthetic localhost HTTP fixture.

### Fixed

- Default plan status changes preserve the published package snapshot, so a plan can
  still be disabled after its original Level is returned to test publication.

## [0.13.3] - 2026-10-16

### Added

- Usage defaults to consumption percentage descending, with an ascending/descending
  selector. SQL orders the full filtered result before pagination using the unrounded
  ratio; equal ratios use newest ID first. Unknown, historical, unlimited and zero-cap
  percentages stay last in either direction. Changing order resets to the first page.
- Calendar timezone and membership-term eligibility match the displayed cap context;
  sorting neither reads all usage counters into memory nor changes accounting data.


## [0.13.2] - 2026-10-16

### Added

- Admin Usage table shows the membership counter's current-period cap and consumption
  percentage (one decimal place). Batch-read limit context is tenant-scoped and never writes usage.
- Usage and subject-summary numbers use thousands separators. Unlimited and zero caps
  have no percentage; over-limit usage remains visible above 100%. Historical periods
  without a matching current policy show an unavailable cap instead of inventing one.


## [0.13.1] - 2026-10-16

### Fixed

- Service availability switches update only their own row after a successful save,
  preserving table contents, scroll position and editor state without refetching the
  page, overview, tenant list or unrelated configuration.
- Align switch labels and handles vertically by using the same 22px height for the
  component's track and inner layout, including the disabled label.


## [0.13.0] - 2026-10-16

### Added

- Service availability switch in the admin console, plus strict boolean `enabled`
  configuration and a status-only PATCH endpoint. Omitted/null values in existing
  PUT integrations preserve the status; new and migrated Services default to enabled.
- Disabled Services reject admission, redemption, balance queries and child use with
  HTTP 403 `service_disabled`, distinct from HTTP 404 `unknown_service`. Settlement,
  refunds, closing and token audit remain available under their existing rules.
- Membership clients can query `/v1/members/{subject_id}/usage` for user entitlements.
  Quota `service_details` includes disabled status; `services` and `service_balances`
  contain enabled Services only, preserving independent siblings sharing a Quota.
- Additive MySQL migration `add_service_enabled_mysql.sql`, required before upgrade.


## [0.12.3] - 2026-10-16

### Added

- Editable descriptions (up to 2000 characters, including Chinese and newlines) on Services,
  Levels, Quotas and Level Limits in the configuration API and admin console.
- Additive MySQL migration `add_config_descriptions_mysql.sql`. Existing clients preserve
  descriptions when omitting the field or sending null; an empty string clears it.
- Level Limits show all Services using each Quota, with mouse-hover and keyboard-focus
  help for Service descriptions. Limit notes are labeled 额度说明 to distinguish them.

### Changed

- Levels and Quotas can be edited in the console while immutable codes, Quota units and
  metering modes stay locked.
- Display limits with thousands separators; numeric editor values and stored limits stay
  unchanged. Keep Service relationships in the Limit table without a duplicate overview.

### Upgrade

- Existing 0.11.x databases must apply the description migration before starting this
  version. The columns are nullable metadata and do not change quota accounting.

## [0.11.1] - 2026-10-15

### Fixed

- The admin console's 设置用户额度包 (add user packages) dialog no longer refuses a user who has
  an empty package record (`revision` 1 or higher, no packages). It saves with the revision the
  server returns, so such users, who do not appear in the user list, can be given packages again.
- The add dialog now requires at least one package, so it no longer creates empty records that
  bump the revision without adding the user to the user list.

## [0.11.0] - 2026-10-11

### Changed

- **Breaking:** user IDs (`subject_id`) are case-sensitive strings of 1 to 128 characters from
  `A-Z a-z 0-9 . _ : @ -`, so a business system can use IDs such as a WeChat union_id directly.
  Every response returns `subject_id` as a JSON string; clients that decode it as an integer
  must change. `subject_key` in user package payloads is deprecated and equals `subject_id`.
- A positive JSON integer `subject_id` is still accepted and read as its decimal string, so
  existing clients sending `42` keep reaching the same user, usage and tokens. Strings are kept
  exactly: `"042"` and `"42"`, or `"AbC"` and `"abc"`, are different users.
- Tokens for numeric IDs are derived exactly as before, so a retried request with the same
  `request_key` keeps the token it was issued before the upgrade.
- The admin user list is ordered by most recent assignment instead of by numeric ID.

### Migration

- Apply `migrations/alter_subject_id_string_mysql.sql` to a 0.10.x installation before starting
  0.11.0. It rebuilds six tables (`tq_assignments`, `tq_usage`, `tq_subject_packages`,
  `tq_tokens`, `tq_ledger`, `tq_package_grants`); run it in a low-traffic window. Rolling back
  to 0.10.x is possible only until the first non-numeric `subject_id` is written.

## [0.10.1] - 2026-10-09

### Fixed

- Use white text on red admin danger buttons, including the remove-package button.
- Show issued package effective/expiry dates as readable, read-only fields. The ordered
  package editor/API retains the original dates and rejects expiry changes; issuance and
  membership synchronization retain their existing date rules. No schema migration needed.

## [0.10.0] - 2026-10-09

### Changed

- Scale admin and login typography to 80% of its former size at normal browser zoom, including
  native fields and antd controls/menus. Control heights and layout dimensions remain stable.
- Show 10 records per console page, with one row per user and direct editing of all their packs.
- Define every user package through existing Level/Quota limits on the Level limits page;
  issue several independent copies of a Level and order them explicitly in each user editor.
- Charge in user order, skipping unsupported, future, expired and exhausted packs; an extra
  Level can independently authorize a Service. Priority changes retain package usage and
  refunds restore original source periods even after reordering or removal.
- Keep existing membership sync and legacy usage counters, with independent accounting for
  extra Level packages, serialized charging and revision checks against stale editor saves.
- Snapshot ordered Level funding periods and limits for metered admission; completed work
  remains settleable after expiry/removal. Existing overage accounting is retained.

### Migration

- Apply `migrations/add_ordered_level_packages_mysql.sql` before upgrading an existing v0.9.x
  installation. It adds assignment identity/order/revocation fields and four accounting tables.
  Legacy v0.9 service top-up APIs and history are retained for compatibility; their separate
  template/grant screens are replaced by Level package management.

## [0.9.0] - 2026-10-09

### Added

- Stack multiple service-specific auxiliary quota packages on one user without changing their
  Level. Main quota is charged first, followed by eligible packages in expiry order; a durable
  charge can split across sources atomically. Refunds restore the original sources.
- Package template CRUD and user-package grant/update/revoke management in the user Level page,
  with validity windows, issuance identifiers, template snapshots, and retained usage history.
- Main/auxiliary service balances and token allocation details; additive MySQL migration
  `migrations/add_packages_mysql.sql` (three new tables, no changes to existing tables).

## [0.8.0] - 2026-10-08

### Added

- Search on every console page by its key columns (for example user ID, Service, 配额, Level,
  Client ID, request key), backed by exact-match filters on `GET /v1/admin/tables/{name}`: any
  visible column can be passed as a query parameter.
- Per-user usage: `GET /v1/admin/tenants/{tenant}/subjects/{subject_id}/usage` returns the user's
  Level and, for every 配额 it grants, the 额度, this period's usage, what remains, and when it
  resets, computed as admission does. Searching 用量 by user ID shows it as a card.
- `GET /v1/admin/tenants/{tenant}/overview`; the header card 当前会员 counts people with an active
  Level instead of assignment rows, which grow with every renewal.
- The Level page shows how many 等级额度 each Level has; clicking opens 等级额度 filtered to it.

### Changed

- Terminology: Quota is 配额 (what is counted) and the Limit page is 等级额度 (how much each Level
  may use per period); 额度 now names only amounts. Console and Chinese design notes follow.

## [0.7.3] - 2026-10-08

### Changed

- When a contract's `api_base_url` is a loopback address, it now explains that this is the
  business system's production server, not a developer's workstation, and how to develop locally.
  The console's API address hint says the same.

- The sidebar caption reads 配额管理平台 without the wide letter-spacing, and shows the version
  of the server that is actually running, read from the session. A browser test checks both.
- `pyproject.toml` is the only place the version is written. The server reads it from the
  installed package metadata (`tekes_quota_kit.__version__`, the OpenAPI version, and the
  `version` field of the admin session); nothing else hard-codes it, and the console no longer
  embeds a version at build time.

## [0.7.2] - 2026-10-08

### Changed

- Rotating a credential no longer opens a form, since nothing in it can change. 轮换密钥 asks for
  confirmation and downloads the new contract directly, using the default API address
  `http://127.0.0.1:9460`. The issue forms lose their rotate checkbox.

### Fixed

- Disabled text inputs, such as a locked user ID definition, looked editable: the copied
  stylesheet forced a white background and normal text on every input. They now use antd's
  disabled colours and cursor, and a browser test checks they match a disabled antd Select.

## [0.7.1] - 2026-10-08

### Changed

- Once a business system has a user ID definition, issuing a credential can no longer change it.
  The console shows it read-only in the issue form and points to the 业务系统 page; the API returns
  409 for a different definition. The 业务系统 page (`PUT /v1/admin/tenants/{tenant}`) is the one
  place to change it.
- The issue form is split by credential type. "签发会员同步凭据" has a fixed role and no Service
  field; "签发服务凭据" offers only the Service roles. Hints for the other type no longer show.

## [0.7.0] - 2026-10-08

### Added

- A "业务系统" page in the console to edit the business system's name and user ID definition
  directly, without issuing a credential.
- Deleting a client credential: `DELETE /v1/admin/tenants/{tenant}/clients/{client_id}` and a
  "删除" action in the console that asks for the Client ID. The key stops working at once.
- A "签发会员同步凭据" button that opens the issue form with the member-sync role selected.

## [0.6.0] - 2026-10-08

### Fixed

- The backup example in `docs/deployment.md` listed only the 11 tables from 0.2 and missed
  `tq_admin_users`, `tq_admin_sessions`, `tq_admin_login_attempts` (0.3.0) and `tq_tenants`
  (0.4.0). It now dumps the whole Kit database, or selects `tq_` tables at backup time. Tests now
  fail if the backup commands hard-code table names or if the fresh-install DDL and the models
  disagree on the set of tables.

### Added

- Member sync: a `membership` client role and `/v1/members` endpoints to set or renew, read, end,
  and batch-import members (up to 500 per call). A business system keeps Kit's member list with its
  own credential instead of the admin key. Provisioning such a client downloads a
  `tekes-quotakit-membership/v1` contract listing the assignable Levels and their Limits. The
  console offers the role as "会员同步".
- Service client contracts now state that only users with an active Level are admitted and that
  others get 409 `no_level`.
- Operators write a user ID definition, such as `user_table.id`, when issuing a credential. It is
  stored on the business system (`tq_tenants.subject_id_definition`), quoted in every contract the
  business system issues and in their JSON as `subject_id_definition`, and prefilled for the next
  credential. Issuing is refused until one is stored. Upgrades apply
  `migrations/add_subject_id_definition_mysql.sql` before starting 0.6.0.
- Both kinds of client contract open with the same user ID rule, also carried as
  `subject_id_rule` in their JSON: the business system picks one stable positive integer per
  person and sends it in member sync and in every Service request, with a go-live self-check.

## [0.5.0] - 2026-10-08

### Added

- `week` Limit period: a natural week from Monday 00:00 to the next Monday 00:00 in the Limit's
  timezone. Available in the API and the console.

## [0.4.0] - 2026-10-08

### Added

- Business system registry (`tq_tenants`) and `PUT /v1/admin/tenants/{tenant}` to register a
  business system with a display name. `GET /v1/admin/tenants` also returns `items` with each
  tenant's name and whether it is registered. Upgrades run `init-schema` or
  `migrations/add_tenants_mysql.sql`.

### Changed

- The console asks for the business system (name and code) on first sign-in, then works in it and
  shows its name in the header. The free-text tenant box is gone, so a typo can no longer start an
  empty tenant. A switcher appears only when several business systems are registered.

### Fixed

- Dropdown text in the console was pushed down and clipped, and editor controls ranged from 38 to
  50px tall. The Shukang admin stylesheet sizes every bare `input`, including antd's internal ones.
  `antd-overrides.css` hands those back to antd and fixes all field controls at 38px.
- CI runs a Playwright layout test that opens every editor and fails if any control is not 38px,
  clips its text, or is off-center by more than 1px.

## [0.3.0] - 2026-10-08

### Added

- Web admin accounts: `tekes-quota-kit admin-user add|passwd|disable|enable|list`, stored in three new
  tables. Upgrades run `init-schema` or `migrations/add_admin_accounts_mysql.sql`.
- Sign-in for the web admin: `POST /v1/admin/session/login`, `GET /v1/admin/session`,
  `POST /v1/admin/session/logout`. PBKDF2-SHA256 passwords, a 12-hour HttpOnly `SameSite=Strict`
  cookie scoped to the admin API path, a 15-minute lock after 5 failed sign-ins, and an
  `X-Admin-Request` header required on cookie-authenticated writes.
- `GET /v1/admin/tenants` lists known tenants for the console's tenant picker.
- CI builds the console and fails if the committed build is stale.

### Changed

- The web admin is rebuilt in React, TypeScript, and antd (source in `admin-web/`), following the
  layout of the Shukang admin: a sign-in page first, then a collapsible sidebar with collapsible
  sections, per-entity pages with editors in a side drawer, and paginated read-only data pages.
  The build is committed under `src/tekes_quota_kit/admin_assets/`, so installs need no Node.
- `/v1/admin/...` accepts a console session as well as the admin key. Scripts using the admin key
  are unaffected.

## [0.2.2] - 2026-10-08

### Fixed

- The admin page works behind a reverse proxy path prefix such as `/user-quota/admin`. Its
  stylesheet and script URLs are relative, and admin API calls use the prefix derived from the
  page path. Serving at `/admin` is unchanged.
- Require `pymysql[rsa]` so MySQL 8 `caching_sha2_password` accounts can connect without TLS.
  Pin PyMySQL below 1.2.1, because 1.2.1 to 1.2.3 crash with `'NoneType' object has no attribute
  'is_auth_switch_request'` on a cold full authentication.

## [0.2.1] - 2026-10-08

### Added

- MIT license.
- Public documentation: rewritten README, HTTP API reference (`docs/api.md`), deployment guide
  (`docs/deployment.md`), CONTRIBUTING.md, SECURITY.md, and this changelog.
- GitHub Actions CI running pytest and ruff.
- Private vulnerability reporting enabled on the repository.

### Changed

- Examples and tests use a generic `demo-tenant` instead of a specific customer.
- Chinese design documents moved to `docs/zh/`.
- Version bumped to 0.2.1 in `pyproject.toml` and the FastAPI app metadata.

### Fixed

- Documentation now describes the real effect of changing `TEKES_QUOTA_TOKEN_SECRET`: issued
  tokens keep working, but idempotent retries of earlier `request_key` values fail.

## [0.2.0] - 2026-09-29

### Added

- Durable redemption: `redeem` charges a per-use Quota once (`charge_units`) and opens a session;
  `POST /v1/use` validates each attempt; `POST /v1/stop` closes the session.
- Composite Services with parent-child membership in `tq_service_members` (optional per-child
  `max_uses`) and per-session child snapshots in `tq_token_items`.
- Session expiry via `duration_seconds` on `redeem` or the Service's `session_ttl_seconds`, and the
  `expire-sessions` CLI command (`--limit`) for cron.
- Level term tracking for `level_term` Limits: assignments store term start and end, accept
  `effective_at` and `renew_term`, and carry usage across a mid-term Level change.
- Web administration at `/admin`: browse all `tq_` tables (hashes hidden) and edit configuration.
- Client provisioning (`POST /v1/admin/clients/{client_id}/provision`) that generates a client key
  and downloads a Markdown integration contract; explicit `rotate` option.
- `generate-secrets` CLI command.
- `migrations/add_composite_services_mysql.sql` for upgrading existing 0.1.0 schemas.

### Changed

- `/v1/begin` and `/v1/close` kept as legacy aliases for the durable flow.

## [0.1.0] - 2026-09-25

### Added

- Initial shared quota guard: Services, Quotas, Levels, Limits (`day`, `month`, `level_term`),
  and subject assignments per tenant.
- Instant per-use redemption with `POST /v1/redeem`.
- Reported-usage admission with `POST /v1/token` and settlement with `POST /v1/token/settle`.
- Refund and token status endpoints, unsettled token listing, and display-only quota balance.
- Idempotent retries through `request_key`.
- Immutable usage ledger and issuer, provider, and consumer client roles.
- `serve` and `init-schema` CLI commands and explicit MySQL DDL.

[Unreleased]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.23.0...HEAD
[0.23.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.20.3...v0.21.0
[0.20.3]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.20.2...v0.20.3
[0.20.2]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.20.1...v0.20.2
[0.20.1]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.20.0...v0.20.1
[0.20.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.18.5...v0.19.0
[0.18.5]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.18.4...v0.18.5
[0.18.4]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.18.3...v0.18.4
[0.18.3]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.18.2...v0.18.3
[0.18.2]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.18.1...v0.18.2
[0.18.1]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.18.0...v0.18.1
[0.18.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.17.1...v0.18.0
[0.17.1]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.17.0...v0.17.1
[0.17.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.16.2...v0.17.0
[0.8.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.7.3...v0.8.0
[0.7.3]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.7.2...v0.7.3
[0.7.2]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.2.2...v0.3.0
[0.2.2]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/TekesApps/TekesQuotaKit/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/TekesApps/TekesQuotaKit/compare/f6296dc...v0.2.0
[0.1.0]: https://github.com/TekesApps/TekesQuotaKit/tree/f6296dc
