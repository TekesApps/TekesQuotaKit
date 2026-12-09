# Deploying TekesQuotaKit

This guide covers running TekesQuotaKit 0.14.0 in production: requirements, configuration, schema setup, process management, scheduled maintenance, operations, and a security checklist. For the HTTP interface see [api.md](api.md).

## Requirements

| Component | Version / notes |
| --- | --- |
| Python | 3.12 or newer (`requires-python = ">=3.12"`) |
| uv | Used to install dependencies from `uv.lock` and run the CLI |
| MySQL | 8.x, accessed through PyMySQL (`mysql+pymysql://` URLs). Use the InnoDB engine and `utf8mb4`. |
| PyMySQL | Pinned to `pymysql[rsa]>=1.1,<1.2.1`. The `rsa` extra installs `cryptography`, which MySQL 8's default `caching_sha2_password` needs on connections without TLS. PyMySQL 1.2.1 to 1.2.3 crash on the first full authentication of that kind. If you install outside `uv.lock`, keep this pin. |
| SQLite | Supported by the code only for tests and local experiments. Do not use it in production. |

The reviewed DDL in `migrations/create_tables_mysql.sql` does not specify `ENGINE` or `CHARSET`; tables inherit the defaults of the schema they are created in. On a stock MySQL 8 server that is InnoDB with `utf8mb4`. Check your schema defaults before applying it. InnoDB is required: correctness depends on row locks (`SELECT ... FOR UPDATE`), unique constraints, and foreign keys. Timestamps are stored as `DATETIME(6)` in UTC.

## Install

```sh
git clone https://github.com/TekesApps/TekesQuotaKit.git /opt/TekesQuotaKit
cd /opt/TekesQuotaKit
```

Configure the environment below before running the installation command under **Fresh install**.

## Configuration

The CLI reads configuration from environment variables only. It does not load `.env` files on its own; export the variables, use systemd `EnvironmentFile=`, or run `uv run --env-file .env ...`. `.env.example` lists all of them.

| Variable | Required by | Default | Meaning |
| --- | --- | --- | --- |
| `TEKES_QUOTA_DATABASE_URL` | `serve`, `init-schema`, `expire-sessions` | none | SQLAlchemy URL. Must start with `mysql+pymysql://` (or `sqlite:///` for tests). Example: `mysql+pymysql://user:password@127.0.0.1:3306/your_app?charset=utf8mb4`. |
| `TEKES_QUOTA_TOKEN_SECRET` | `serve`, `init-schema`, `expire-sessions` | none | HMAC secret used to derive tokens. At least 32 characters, otherwise startup fails with `weak_secret`. Must stay stable (see below). |
| `TEKES_QUOTA_HOST` | `serve` | `127.0.0.1` | Bind address. |
| `TEKES_QUOTA_PORT` | `serve` | `9460` | Bind port. |

Generate the token secret once:

```sh
uv run tekes-quota-kit generate-secrets
```

This prints `TEKES_QUOTA_TOKEN_SECRET=...` with 64 URL-safe characters. It needs no other configuration and does not touch the database.

Client keys (created through the admin API) must also be at least 32 characters; provisioned keys are generated with the same length as above.

### Why the token secret must stay stable

A token is `tq_` plus HMAC-SHA256(token secret, tenant, client_id, subject_id, service_code, request_key). This is how a retry with the same `request_key` finds the original token instead of charging again. Only a hash of the token is stored.

If the secret changes, tokens already handed out still work by value (they are looked up by hash), but any retry of a `request_key` created before the change derives a different token. The server can no longer match it to the original record, and the request fails with a server error because the unique constraint on `(tenant_id, issuer_client_id, subject_id, service_code, request_key)` rejects the new row. Treat the token secret as permanent for the life of the database. There is no supported rotation procedure.

## Schema setup

TekesQuotaKit creates and uses only tables prefixed `tq_`, including configuration, usage,
package grants/allocations, and admin account/session tables. The authoritative complete list
is `migrations/create_tables_mysql.sql`. It never creates a database or switches schemas, so
it can live inside an existing application schema or in a dedicated one. The database user
needs DML on these tables and DDL rights while creating them.

### Fresh install

Pick exactly one of these. Never run both against the same schema.

- **Run the deployment installer** with the environment exported and a private credential directory under a trusted parent:

  ```sh
  ./scripts/install.sh /var/lib/tekes-quota-credentials
  ```

  The installer installs locked dependencies, creates missing tables and provisions missing role-named operators. The account handoffs are described below.

- **Apply the reviewed DDL** if your process requires DBA review of schema changes:

  ```sh
  mysql --default-character-set=utf8mb4 your_app < migrations/create_tables_mysql.sql
  uv sync --frozen --no-dev
  uv run --frozen --no-dev tekes-quota-kit admin-user bootstrap --credentials-dir /var/lib/tekes-quota-credentials
  ```

### Upgrading a 0.1.x install

0.2.0 adds composite and durable Services. Existing tables need new columns and two new tables.

1. Back up the schema (at least all `tq_` tables).
2. Apply `migrations/add_composite_services_mysql.sql` once. It alters `tq_services`, `tq_assignments`, and `tq_tokens`, backfills assignment terms, and creates `tq_service_members` and `tq_token_items`. Existing atomic Services and tokens keep their behavior. Do not rerun it after it succeeds.
3. Deploy the new code and restart.

Do not rely on `init-schema` for upgrades. It creates missing tables but does not alter existing ones, so it would create the two new tables while leaving the old tables without the new columns.

### Upgrading a 0.2.x install

The web admin sign-in adds three tables (`tq_admin_users`, `tq_admin_sessions`, `tq_admin_login_attempts`) and changes no existing table. Run `tekes-quota-kit init-schema`, or apply `migrations/add_admin_accounts_mysql.sql` once. Then create the first account, as below.

### Upgrading a 0.3.x install

0.4.0 adds one table, `tq_tenants`, for the business system the console asks for on first sign-in. Run `tekes-quota-kit init-schema`, or apply `migrations/add_tenants_mysql.sql` once. No existing table changes.

### Upgrading a 0.4.x or 0.5.x install

0.6.0 adds one nullable column, `tq_tenants.subject_id_definition`. `init-schema` cannot add columns, so apply `migrations/add_subject_id_definition_mysql.sql` once **before** starting 0.6.0; 0.6.0 fails to read business systems without it. The column is nullable, so the running 0.4.x or 0.5.x keeps working after it is added. The next credential issued for each business system asks for the user ID definition.

### Upgrading to 0.13.0

Before starting the new code, apply `migrations/add_service_enabled_mysql.sql` once.
It adds `tq_services.enabled` (non-null boolean, default true), preserving existing
Service behavior. `init-schema` does not add columns to existing tables. The old
application remains compatible with the additional column during rollback.

Use the Service page's switch to disable functions that are not ready. This changes
availability for every Level, including VIP, without changing quotas, clients or
memberships. Existing service accounting may still be settled/refunded/closed.

### Web admin accounts

For an existing admin schema, back up the database, stop all old service instances and run the matching migrations/add_operator_security_mysql.sql or migrations/add_operator_security_sqlite.sql once before starting the new code. MySQL DDL commits each statement. If interrupted, inspect which columns and table exist and complete the remaining statements. Remove the old shared deployment key from service and script environments. Existing sessions are revoked. Historical account ages and roles are unknown, so those accounts require explicit enrollment.

The installer creates `system_admin`, `security_admin` and `auditor` in one transaction. For upgrades, complete the required schema migrations first. Run the same bootstrap step for an existing deployment or after applying DBA-reviewed DDL:

```sh
uv run --frozen --no-dev tekes-quota-kit admin-user bootstrap --credentials-dir /var/lib/tekes-quota-credentials
```

Use a separate directory per deployment, outside repositories, document roots and proxy aliases. Its parent must exist and be controlled by the deploying user. The CLI creates the directory as 0700 and each `<username>.txt` as 0600. Each file contains one random password. Deliver each file privately to a different named holder, then remove the delivered copy. Never share the three files as a bundle. Repeating the installer preserves all existing role-matched accounts, disabled status and changed passwords. It skips previously delivered files. A conflicting account or existing output file for a missing account stops provisioning. After a lost commit acknowledgement, preserve the private handoffs and inspect the roster on the authoritative database. If the new accounts exist, use the saved handoffs. If they are absent, remove their stale files before retrying.

First sign-in requires **更改密码** with the initial password and a new private password. Run `tekes-quota-kit admin-user check` after all three operators complete first use. It reports roles awaiting initial rotation separately from roles lacking a usable credential. Existing personal accounts can still be added with **admin-user add** or enrolled using **admin-user enroll**.

System administrators manage quota and integration configuration. Security administrators manage operator status and revoke sessions. Auditors read the latest 200 sign-in and management records. Management events omit request bodies, credentials and responses. CLI identity recovery is trusted host maintenance. Restrict database credentials and host access accordingly.

Passwords require 12–128 characters, uppercase/lowercase ASCII letters, a digit and punctuation. They must exclude the username ignoring case and differ from the current password. Password changes revoke all old sessions. Each operator can rotate through **更改密码** at login, including on day 90 when the current password expires. Host recovery uses **admin-user passwd --username NAME**. For automated provisioning, supply the secret over **--password-stdin**. Run **admin-user check** after provisioning and role turnover. If one role becomes vacant, other operators retain access while the host administrator restores coverage.

## Running in production

`tekes-quota-kit serve` starts a single uvicorn process bound to `127.0.0.1:9460` by default. Keep it on localhost and terminate TLS in a reverse proxy (nginx, Caddy, or similar) in front of it.

### systemd service

`/etc/tekes-quota-kit.env` (mode 0600, owned by root or the service user):

```ini
TEKES_QUOTA_DATABASE_URL=mysql+pymysql://tq:change-me@127.0.0.1:3306/your_app?charset=utf8mb4
TEKES_QUOTA_TOKEN_SECRET=...
TEKES_QUOTA_HOST=127.0.0.1
TEKES_QUOTA_PORT=9460
```

`/etc/systemd/system/tekes-quota-kit.service`:

```ini
[Unit]
Description=TekesQuotaKit
After=network-online.target
Wants=network-online.target

[Service]
User=tekes-quota
WorkingDirectory=/opt/TekesQuotaKit
EnvironmentFile=/etc/tekes-quota-kit.env
ExecStart=/usr/local/bin/uv run --frozen --no-dev tekes-quota-kit serve
Restart=on-failure
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

Adjust the `uv` path to where it is installed (`command -v uv`). Before restarting the service on each deployment, apply the required version-specific migrations, then run the installer with the same deployment environment and private credential directory as before. The service process only serves HTTP.

### Reverse proxy (nginx)

```nginx
server {
    listen 443 ssl;
    server_name quota.example.com;
    ssl_certificate     /etc/ssl/quota.example.com.pem;
    ssl_certificate_key /etc/ssl/quota.example.com.key;

    # Admin UI and admin API: internal networks only.
    location ~ ^/(admin|v1/admin)(/|$) {
        allow 10.0.0.0/8;
        deny all;
        proxy_pass http://127.0.0.1:9460;
    }

    location / {
        proxy_pass http://127.0.0.1:9460;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

`/docs` and `/openapi.json` are also served without authentication. Restrict them the same way if you do not want the API surface published.

### Admin page under a path prefix

The admin page can share a host with another application, for example at `https://api.example.com/user-quota/admin`. Its assets use relative URLs, and the console derives the prefix from the page path, so the proxy only has to strip the prefix. The console also sends that prefix as `X-Admin-Base`, which scopes the session cookie to `/user-quota/v1/admin` so other applications on the host never receive it. The page must be opened without a trailing slash; the first block below redirects `/user-quota/admin/` for that reason.

```nginx
# Inside the existing server block, before "location /".
location = /user-quota/admin/ { return 301 /user-quota/admin; }
location = /user-quota/admin { proxy_pass http://127.0.0.1:9460/admin; include /etc/nginx/user-quota-proxy.conf; }
location ^~ /user-quota/admin/ { proxy_pass http://127.0.0.1:9460/admin/; include /etc/nginx/user-quota-proxy.conf; }
location ^~ /user-quota/v1/admin/ { proxy_pass http://127.0.0.1:9460/v1/admin/; include /etc/nginx/user-quota-proxy.conf; }
# Consumer endpoints are not published here; trusted backends call 127.0.0.1:9460 directly.
location ^~ /user-quota/ { return 404; }
```

`/etc/nginx/user-quota-proxy.conf`:

```nginx
allow 203.0.113.10;   # operator network or VPN egress
deny all;
proxy_http_version 1.1;
proxy_set_header Host $host;
proxy_set_header X-Forwarded-Proto https;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Real-IP $remote_addr;
```

The `allow`/`deny` lines are optional. The console requires a signed-in account and locks a username for 15 minutes after 5 failed sign-ins. If you publish the admin API without an allowlist, add a per-IP `limit_req` on `/user-quota/v1/admin/`. Size it for the console: one page change makes about ten admin API calls, so allow at least 120 requests per minute with a burst of 60.

### Container

A minimal image:

```dockerfile
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN uv sync --frozen --no-dev
ENV TEKES_QUOTA_HOST=0.0.0.0 TEKES_QUOTA_PORT=9460
EXPOSE 9460
CMD ["uv", "run", "--frozen", "--no-dev", "tekes-quota-kit", "serve"]
```

`README.md` and `LICENSE` are copied because the package build reads them. Pin the uv image to a specific version instead of `latest` in your own builds. Pass the database URL and secrets at runtime (for example `docker run --env-file`), never with `ENV` in the image.

`TEKES_QUOTA_HOST=0.0.0.0` is only appropriate inside a container, where the port is reachable only on the container network or through an explicit port mapping to the proxy. Do not publish port 9460 to the internet; keep the TLS proxy in front.

## Scheduled job: expiring durable sessions

Durable sessions with a TTL get an `expires_at`. Run this every few minutes:

```sh
uv run tekes-quota-kit expire-sessions --limit 500
```

It marks up to `--limit` sessions (1 to 5000, default 500) that are still `open` but past `expires_at` as `expired`, and marks their unused child grants expired. It prints `Expired N composite sessions`. If more than `--limit` sessions are due, the next run picks up the rest.

What happens if it never runs: expiry is still enforced. `/v1/use` compares `expires_at` with the current time on every call and rejects expired sessions with `session_not_open`, and `/v1/stop` or `/v1/close` on an expired session records `expired`. What does not happen is the state change in the database: `tq_tokens.session_status` stays `open` and `tq_token_items` stay `available` until the job runs or the session is stopped. Reporting, the admin table browser, and any query you run against the tables will show those sessions as open. Expiry never refunds Quota in either case.

systemd timer:

```ini
# /etc/systemd/system/tekes-quota-expire.service
[Unit]
Description=Expire TekesQuotaKit durable sessions

[Service]
Type=oneshot
User=tekes-quota
WorkingDirectory=/opt/TekesQuotaKit
EnvironmentFile=/etc/tekes-quota-kit.env
ExecStart=/usr/local/bin/uv run --frozen --no-dev tekes-quota-kit expire-sessions --limit 500
```

```ini
# /etc/systemd/system/tekes-quota-expire.timer
[Unit]
Description=Run TekesQuotaKit session expiry every 5 minutes

[Timer]
OnCalendar=*:0/5
Persistent=true

[Install]
WantedBy=timers.target
```

Enable with `systemctl enable --now tekes-quota-expire.timer`.

Or cron (as the service user):

```cron
*/5 * * * * cd /opt/TekesQuotaKit && set -a && . /etc/tekes-quota-kit.env && set +a && /usr/local/bin/uv run --frozen --no-dev tekes-quota-kit expire-sessions --limit 500
```

## Operations

### Health check

`GET /health` returns `{"status": "ok"}` with status 200. It confirms the process is serving HTTP; it does not query the database. To check database connectivity, call an authenticated endpoint such as `GET /v1/admin/tables/tq_levels?tenant=<tenant>&limit=1` from an internal host.

### Reconciliation of reported usage

For `reported_usage` Quotas, `POST /v1/token` only admits an operation; usage is counted when a provider settles it. Providers should periodically call `GET /v1/tokens/unsettled` with their client key. It lists `admitted` tokens for that client's tenant and Service as `token_hash`, `subject_id`, and `admitted_at`. Match `token_hash` against the SHA-256 of tokens your backend recorded and settle or investigate any stragglers. Unsettled tokens never count against the Limit.

### Upgrading for auxiliary packages

Before starting code with package support, run `tekes-quota-kit init-schema` or apply
`migrations/add_packages_mysql.sql` once. It adds `tq_packages`, `tq_package_grants`, and
`tq_package_charges`; no existing columns or counters change. Back up first. All service and
admin instances must run the new code before issuing grants: older service processes do not
see auxiliary balances and will reject users whose main balance is exhausted.

### Upgrading for ordered Level packages (0.10.0)

Back up all `tq_` tables and stop service/maintenance writers. From v0.9.x, apply
`migrations/add_ordered_level_packages_mysql.sql` once **before** starting v0.10.0. It extends
`tq_assignments` with package identity, priority and revocation, and creates four accounting
and editor-revision tables. Existing assignments, usage, tokens and Ledger records remain
intact; the original membership counter is retained. `init-schema` alone does not add columns
to an existing table, so it cannot replace this migration. Fresh installs use the complete DDL.

Do not mix old/new service processes while issuing ordered packages; old versions cannot see
those balances. Keep legacy v0.9 top-up history/tables intact. Rollback to v0.9.x is safe before
new Level packages are issued; after issuance, stop writers and assess accounting first.

### Upgrading to string user IDs (0.11.0)

0.11.0 changes `subject_id` from `BIGINT` to `VARCHAR(128)` (`ascii_bin` collation). Back up all `tq_` tables, stop service and maintenance writers, and apply `migrations/alter_subject_id_string_mysql.sql` to a 0.10.x schema **before** starting 0.11.0. It rebuilds six tables (`tq_assignments`, `tq_usage`, `tq_subject_packages`, `tq_tokens`, `tq_ledger`, `tq_package_grants`), so plan a low-traffic window. `init-schema` cannot alter columns and does not replace this migration. Fresh installs use the complete DDL.

Existing numeric IDs keep working: old clients sending `42` reach the same user and quota, and tokens issued for numeric IDs are identical across the upgrade, so retries with the same `request_key` still return the same token. Responses now return `subject_id` as a JSON string; update clients that decode it as an integer.

Rollback to 0.10.x is possible only until the first non-numeric `subject_id` is written. Keep the same ID for the same person: switching ID scheme (for example from user table `id` to OpenID) creates a different user whose quota is not merged.

For federated operator setup, migration and recovery, follow [Optional OpenID Connect](operator-security.md#optional-openid-connect).

### Backups

All state is in the `tq_` tables (15 as of 0.4.0, including the console accounts and the business system registry). Do not hard-code the table list: new versions add tables, and a stale list silently drops them from the backup.

If the Kit has its own database, dump the whole database:

```sh
mysqldump --single-transaction --default-character-set=utf8mb4 user_quota > tq-backup.sql
```

If it shares your application's schema, select the tables by prefix at backup time:

```sh
tables=$(mysql -N -e "SHOW TABLES LIKE 'tq\_%'" your_app)
mysqldump --single-transaction --default-character-set=utf8mb4 your_app $tables > tq-backup.sql
```

After a restore, check that every table is back: `SHOW TABLES LIKE 'tq\_%'` should list the same tables as `migrations/create_tables_mysql.sql`. Console sessions and login attempts may be dropped from a restore without harm; operators simply sign in again.

`tq_ledger` records every `consume` and `refund` with its total unit delta. `tq_package_charges` records auxiliary allocations, so main usage is the total minus auxiliary allocations; preserve both when backing up. Always take a backup before applying a migration. Back up the token secret separately in your secret manager; a restored database is only fully usable with the same secret.

### Key rotation

| Secret | How to rotate | Effect |
| --- | --- | --- |
| Console password | `tekes-quota-kit admin-user passwd --username NAME`. | The account's sessions end immediately. |
| Client key | `POST /v1/admin/clients/{client_id}/provision` with `"rotate": true` (or `PUT /v1/admin/clients/{client_id}` with a new key). | The new key replaces the stored hash in one transaction; the old key is rejected immediately. The client backend gets 401 until it is updated with the new key. Tokens already issued stay valid because they are bound to `client_id`, not to the key. |
| Token secret | Not rotatable. | See "Why the token secret must stay stable". |

## Security checklist

- Keep `serve` bound to `127.0.0.1` (or a private container network) and expose it only through a TLS proxy.
- Prefer restricting `/admin` and `/v1/admin/...` to a VPN or internal network at the proxy. If the console must be public, keep it on HTTPS so the session cookie is `Secure`, give each operator their own account, and rate limit the admin API per IP as described above.
- Store `TEKES_QUOTA_TOKEN_SECRET` and the database password in a secret store or a root-readable environment file, never in the repository or image.
- Client keys belong to trusted backends only. Never ship a client key to a browser, mobile app, or miniapp.
- Only trusted backends set `subject_id` and `X-Subject-ID`, taken from their own authenticated session. Never forward a subject ID supplied by an end user.
- The provision endpoint returns a Markdown contract containing the plaintext client key. Move the key into the backend's secret store, then delete the file or keep it outside version control. Do not commit it.
- Give each backend its own client with the narrowest role it needs (`issuer` or `provider` rather than `consumer` when one side suffices).
- Use a database account limited to the schema that holds the `tq_` tables.

### Adding configuration descriptions

Before deploying description support to an existing 0.11.x database, back up all `tq_`
tables, stop service and maintenance writers, and apply
`migrations/add_config_descriptions_mysql.sql` once. It adds a nullable `VARCHAR(2000)`
column to Services, Levels, Quotas and Limits. `init-schema` does not alter existing tables.
Check all four columns before restarting; MySQL DDL commits per statement, so a partial
migration must be resumed from the missing columns rather than rerun blindly. Existing
codes, assignments, policies and accounting are unchanged. Rollback code can leave the
nullable columns in place. Fresh installs use `create_tables_mysql.sql`.


### Upgrading to 0.14.0: business-verified membership purchases

Back up the database and apply `migrations/add_membership_purchases_mysql.sql` once
before starting 0.14.0. This adds the idempotency receipt table only; existing tables
and assignments are not altered. Keep this additive table on code rollback. Main
`membership` assignments shadow predecessors, so paid upgrades do not add the old
Level's quota. Refund or expiry restores the predecessor's still-valid term. Explicit
auxiliary Level packages retain their original stacking behavior. Production
business traffic and verification must go through the business backend.

### 0.15.0 service state migration

Back up the full database, then apply `migrations/add_service_status_mysql.sql`
once before deploying 0.15.0. It adds `tq_services.status` and backfills enabled=true
as enabled, false as disabled; it does not enable services or introduce incoming
previews. Keep the boolean synchronized through the admin APIs. Before rolling
back, drain/block writes and reconcile status and boolean; older versions do not
understand incoming. Business verification for SKZY continues through Backend only.

### 0.16.0 Level publication

Back up the database before applying `migrations/add_level_publication_mysql.sql`.
The migration preserves existing visibility as formal; newly created Levels default
to test. Explicitly classify known internal test Levels in the business deployment
plan before switching the service. SKZY classifies its existing VIP as test while
星/银/金/铂金 remain formal. This classification belongs to the business deployment,
not a name-based rule in QuotaKit or Backend. Auxiliary grants remain private.

### Default plans (0.17.0)

The 0.17.0 migration adds four tables only;
old assignments, paid packages and usage are not rewritten. Before starting candidate
code against an existing v0.16.2 schema, take a backup, stop writers, review and apply
`migrations/add_default_plans_mysql.sql` with an explicit database selected. MySQL DDL
is not transactionally rolled back: preserve failures and inspect tables before retrying
an interrupted script. New installations use `migrations/create_tables_mysql.sql`.
Verify InnoDB/utf8mb4 defaults, subject/opaque ID ascii_bin columns, foreign keys,
JSON columns and DATETIME(6), then run synthetic initialization/replay/paid preservation.
The incremental SQL is one-time, not an idempotent migration runner. Migrate a cloned
old database first; do not use `init-schema` as an existing-schema upgrade policy.

SQLite is for non-production checks. With writers stopped and a file backup preserved,
apply `migrations/add_default_plans_sqlite.sql` to the selected file via sqlite3
`executescript` (or `.read` in the sqlite3 CLI); it creates only missing new tables.
The SQLite migration test preserves an old assignment and checks repeat application.

Do not remove initialization facts on package expiry/revocation or estate changes.
Snapshots are authoritative inputs to existing Level accounting for default packages;
back up all `tq_*` tables together. Rolling application code back leaves additive tables
intact, but older code does not understand frozen default package rules. Quiesce grant
traffic and resolve that compatibility before rollback; never delete facts to recover.
See [the non-production fixture](default-plans-integration.md) for reproducible HTTP checks.
