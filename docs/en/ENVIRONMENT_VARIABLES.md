# Environment Variables Reference

This document provides a comprehensive reference for all environment variables used in the Crati.Co platform.

## Quick Reference

### Required Variables
- `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` (`DATABASE_URL` is also accepted by the app)
- `DJANGO_SECRET_KEY`, `FRONTEND_DOMAINS`
- `RABBITMQ_USER`, `RABBITMQ_PASSWORD`
- `REDIS_PASSWORD` (required by the production Compose files)
- `FLOWER_BASIC_AUTH`
- `DB_HOST`, `DB_PORT` (required by `docker-compose.prod-no-db.yml`)

Profile-gated services keep their secrets optional for stacks that do not use
them:

- `GRAFANA_ADMIN_PASSWORD` is required when the `observability` profile is
  enabled. The Grafana entrypoint fails closed if it is unset or a weak default.
- `OPENSEARCH_PASSWORD` (and `OPENSEARCH_URL` for `prod-no-db`) is required when
  the `search` profile is enabled.

The production Compose files use `${VAR:?required}` interpolation for the
unconditional secrets and fail to render when any value above is unset or
empty. Run
`python3 scripts/ci/check_required_env.py --list` to print the exact list, or
`python3 scripts/ci/check_required_env.py .env_files/.env.production.secrets`
to check a file for missing or weak values.

### Recommended for Production
- `ALLOWED_HOSTS`
- `DEBUG=false`
- `CLERK_JWT_PUBLIC_KEY`, `CLERK_SECRET_KEY`

---

## Database Configuration

### PostgreSQL Connection

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DATABASE_URL` | Yes* | - | Full PostgreSQL connection string. Format: `postgresql://user:pass@host:port/dbname` |
| `POSTGRES_USER` | Yes* | - | PostgreSQL username |
| `POSTGRES_PASSWORD` | Yes* | - | PostgreSQL password |
| `POSTGRES_DB` | Yes* | - | PostgreSQL database name |
| `DB_HOST` | Yes* | `db` | PostgreSQL host (service name in Docker) |
| `DB_PORT` | No | `5432` | PostgreSQL port |
| `DB_LOG_LEVEL` | No | `WARNING` | Database query logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |

**Note**: Either provide `DATABASE_URL` OR the individual variables (`POSTGRES_*`). `DATABASE_URL` takes precedence.

### Test Database

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `TEST_DB_NAME` | No | `test_` + main DB | Test database name for running tests |
| `PG_TEST` | No | - | Flag to enable test database creation |

---

## Django Configuration

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DJANGO_SECRET_KEY` | Yes (when `DEBUG=false`) | dev-only fallback in `DEBUG=true` | Django secret key for cryptographic signing. Startup fails with `ImproperlyConfigured` when unset or equal to the committed fallback in non-debug mode. Generate with `openssl rand -hex 50`. |
| `DEBUG` | No | `false` | Enable Django debug mode (`true`/`false`) |
| `ALLOWED_HOSTS` | Production | `localhost,127.0.0.1` | Comma-separated list of allowed hostnames |
| `TRUSTED_PROXY_CIDRS` | No | loopback + private ranges (`127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,::1/128,fc00::/7,fe80::/10`) | Comma-separated CIDRs of reverse proxies whose forwarding headers (`X-Forwarded-For`, `X-Real-IP`) are trusted. Headers from any other peer are ignored. Cloudflare edge ranges are always trusted for `CF-Connecting-IP` / `True-Client-IP`. |
| `FRONTEND_DOMAINS` | Yes (production) | `http://localhost:3000` | Comma-separated list of frontend domains for CORS/CSRF/CSP and canonical URLs |
| `ENABLE_SSL` | Production | `false` in settings; `true` in prod compose | Enable HTTPS redirect, secure session/CSRF cookies, and HSTS behind an SSL-terminating proxy |
| `SECURE_HSTS_SECONDS` | No | `31536000` | HSTS max-age used when `ENABLE_SSL=true` |
| `ENABLE_SILK` | No | `false` | Enable Django Silk profiling UI/middleware. Keep off in production |
| `USE_JSON_LOGGING` | No | `false` | Emit structured JSON logs |
| `BACKEND_LOG_LEVEL` | No | `INFO` | Maps to `DJANGO_LOG_LEVEL` for backend and beat (worker uses `WORKER_LOG_LEVEL`) |

### Django Admin Superuser

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DJANGO_SUPERUSER_USERNAME` | No | `admin` | Initial superuser username (used only when a password is set) |
| `DJANGO_SUPERUSER_EMAIL` | No | `admin@example.com` | Initial superuser email (used only when a password is set) |
| `DJANGO_SUPERUSER_PASSWORD` | Required to create | - | Explicit initial superuser password. The command fails if it is unset or equals `password` outside `DEBUG`. When unset, the entrypoint skips superuser creation. |
| `DJANGO_SUPERUSER_AUTO_UPDATE` | No | `false` | Auto-update superuser credentials on restart (requires an explicit password) |

---

## Celery & Task Queue

### RabbitMQ

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `RABBITMQ_USER` | Yes (prod compose) | - | RabbitMQ username (no `guest` default in production) |
| `RABBITMQ_PASSWORD` | Yes (prod compose) | - | RabbitMQ password (no `guest` default in production) |
| `RABBITMQ_NODENAME` | No (pinned in compose) | `rabbit@rabbitmq` | Fixed RabbitMQ node name. Must stay constant across container recreates or queued messages are lost. Pair with `hostname: rabbitmq`. |
| `CELERY_BROKER_URL` | No | Auto-generated | Full AMQP broker URL. Format: `amqp://user:pass@host:5672//` |

### Celery Worker Configuration

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `CELERY_CONCURRENCY` | No | CPU count | Number of concurrent worker processes (single-worker dev setup) |
| `CELERY_QUEUES` | No | `celery,counterpart_recovery,import_chunks,pipeline` | Comma-separated queues consumed by the worker (`import_chunks`, `pipeline`, `counterpart_recovery`, `celery`). |
| `CELERY_WORKER_MAX_MEMORY_PER_CHILD` | No | `2000000` KB | Max memory per child process (KB) |
| `CELERY_WORKER_MAX_TASKS_PER_CHILD` | No | `200` | Max tasks per child before restart |

#### Split production workers

`docker-compose.prod.yml` and `docker-compose.prod-no-db.yml` run four workers.
`pipeline` and `counterpart_recovery` must stay on separate workers: an import
flood on one shared worker leaves prefetched recovery messages unacked until
RabbitMQ closes the channel (`consumer_timeout`, 406).

| Variable | Default | Description |
|----------|---------|-------------|
| `CELERY_CONTROL_CONCURRENCY` | `2` | `worker-control` concurrency (queue `celery`) |
| `CELERY_IMPORT_CONCURRENCY` | `8` | `worker-import` concurrency (queue `import_chunks`) |
| `CELERY_HEAVY_CONCURRENCY` | `12` | `worker-heavy` concurrency (queue `pipeline`) |
| `CELERY_RECOVERY_CONCURRENCY` | `4` | `worker-recovery` concurrency (queue `counterpart_recovery`) |
| `WORKER_CONTROL_CPUS` / `WORKER_IMPORT_CPUS` / `WORKER_HEAVY_CPUS` / `WORKER_RECOVERY_CPUS` | `0.5` / `1.0` / `3.0` / `1.0` | Per-worker CPU limits |
| `WORKER_CONTROL_MEM_LIMIT` / `WORKER_IMPORT_MEM_LIMIT` / `WORKER_HEAVY_MEM_LIMIT` / `WORKER_RECOVERY_MEM_LIMIT` | `768m` / `2560m` / `4g` / `2g` | Per-worker memory limits |
| `WORKER_CONTROL_MAX_MEMORY_PER_CHILD` / `WORKER_IMPORT_MAX_MEMORY_PER_CHILD` / `WORKER_HEAVY_MAX_MEMORY_PER_CHILD` / `WORKER_RECOVERY_MAX_MEMORY_PER_CHILD` | `250000` / `280000` / `300000` / `450000` KB | Per-child recycle threshold. Keep `concurrency × threshold` below the container memory limit (the worker entrypoint warns otherwise). |

#### Counterpart recovery

These variables are passed to the workers and the backend by
`docker-compose.prod*.yml`. The code default for `min_amount` is 100 EUR; the
prod compose fallback is 1000 EUR.

| Variable | Default | Description |
|----------|---------|-------------|
| `COUNTERPART_RECOVERY_MIN_AMOUNT` | `100` (code), `1000` (prod compose) | Minimum effective amount (EUR) for a recovery candidate. Set `0` to disable. |
| `COUNTERPART_RECOVERY_TASK_RATE_LIMIT` | `6/m` | Celery rate limit for `recover_counterpart_decision`. Read at worker start. Set to `120/m` or empty to disable. |
| `COUNTERPART_RECOVERY_OCR_CONCURRENCY` | `1` | Default `max_inflight` for new `apply --ocr` jobs. Should not exceed `OCR_MAX_CONCURRENT`. |
| `COUNTERPART_RECOVERY_FETCH_CONCURRENCY` | `4` | Default `max_inflight` for new `apply --no-ocr` jobs. |
| `COUNTERPART_RECOVERY_OCR_COOLDOWN_SECONDS` | `30` | Delay between dispatches for new `apply --ocr` jobs. |
| `COUNTERPART_RECOVERY_PAUSE_DURING_IMPORT` | `true` | Pause recovery while an import job is active (`fetching`/`splitting`/`processing`/`running`). |
| `COUNTERPART_RECOVERY_IMPORT_PAUSE_SECONDS` | `300` | Re-check delay while paused for an import. |
| `COUNTERPART_RECOVERY_INFLIGHT_TIMEOUT_SECONDS` | `1800` | Mark a dispatched result as errored when it stays in flight longer than this. |
| `LIGHT_WORKER` | No | `false` | Use lightweight worker without PDF processing dependencies |
| `WORKER_LOG_LEVEL` | No | `INFO` | Worker logging level |
| `CELERY_DEBUG_PORT` | No | `8004` | Port for remote debugging Celery workers |

### Flower (Celery Monitoring)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `FLOWER_BASIC_AUTH` | Yes (prod compose) | - | Basic auth for Flower UI. Format: `username:password` |

---

## Redis Configuration

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `REDIS_HOST` | No | `redis` | Redis host (service name in Docker) |
| `REDIS_PORT` | No | `6379` | Redis port |
| `REDIS_DB` | No | `1` | Redis database number (0-15) |
| `REDIS_PASSWORD` | Yes (prod compose) | - | Redis password. Redis runs with `--requirepass` in production, and every client receives this value. Local dev compose may omit it. |

---

## OpenSearch Configuration

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `OPENSEARCH_URL` | Only with OpenSearch | `http://opensearch:9200` | OpenSearch endpoint URL |
| `OPENSEARCH_USERNAME` | No | `admin` | OpenSearch username used by the backend and Dashboards |
| `OPENSEARCH_PASSWORD` | Only with search profile | - | OpenSearch admin password. The bundled cluster runs with the security plugin enabled and Basic auth. Use upper, lower, digit, and special characters (for example `openssl rand -base64 24`). Optional so stacks without OpenSearch still render. |
| `INDEX_THE_OPENSEARCH` | No | `true` | Enable/disable document indexing to OpenSearch |
| `OPENSEARCH_JAVA_OPTS` | No | `-Xms512m -Xmx512m` | JVM options for OpenSearch |

The bundled OpenSearch and OpenSearch Dashboards services use `expose` only
and are reachable only on the internal Compose network. Basic auth is enforced
by the security plugin; transport TLS and demo certificates are generated on
startup. The backend injects `OPENSEARCH_USERNAME`/`OPENSEARCH_PASSWORD` into
its OpenSearch requests. Dashboards uses the same credentials.

---

## Observability & Monitoring

### Jaeger (Distributed Tracing)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `JAEGER_HOST` | No | `jaeger` | Jaeger host (service name) |
| `JAEGER_PORT` | No | `4317` | OTLP gRPC port |
| `TRANSMIT_TO_JAEGER` | No | `true` | Enable/disable sending traces to Jaeger |

### Grafana

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `GRAFANA_ADMIN_PASSWORD` | Only with observability profile | - | Grafana admin password. Grafana refuses to start if it is unset or a weak default such as `admin`. |
| `GRAFANA_SMTP_ENABLED` | No | `true` | Enable SMTP for Grafana alert email delivery. |
| `GRAFANA_SMTP_HOST` | No | `email-smtp.eu-north-1.amazonaws.com:587` | Amazon SES SMTP host and port. Use the region of your SES identity. |
| `GRAFANA_SMTP_USER` | With Grafana email alerts | - | Amazon SES SMTP username. Create SES SMTP credentials (separate from the SES API keys used by Django). |
| `GRAFANA_SMTP_PASSWORD` | With Grafana email alerts | - | Amazon SES SMTP password. |
| `GRAFANA_SMTP_FROM_ADDRESS` | No | `noreply@crati.co` | Sender address. Must be verified in SES. |
| `GRAFANA_SMTP_FROM_NAME` | No | `Cratico Security` | Sender display name. |
| `GRAFANA_SMTP_STARTTLS_POLICY` | No | `MandatoryStartTLS` | Grafana SMTP STARTTLS policy. SES on port 587 requires STARTTLS. |
| `SECURITY_ALERT_EMAIL` | With Grafana email alerts | - | Recipient address for the provisioned `security-email` contact point. |

### Loki & Promtail

Loki runs with `auth_enabled: true` (multi-tenancy). Promtail pushes with
`tenant_id: cratico`; Grafana provisions the `X-Scope-OrgID: cratico` header.
The backend readiness probe sends the same header and reads `LOKI_TENANT_ID`
(default `cratico`) when overriding it. Configuration is file-based in
`docker/loki-config/` and `docker/promtail-config/`. Loki is exposed only on
the internal Compose network.

Jaeger and Prometheus are also internal-only in the production Compose files;
no host port is published for either service.

---

## Authentication & Security

### Clerk (Authentication Provider)

Clerk is controlled **server-side**. The backend exposes the active auth
methods and the publishable key at runtime via `GET /api/system/config/auth/`
— the frontend needs no Clerk build-time variable.

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `USE_CLERK_AUTH` | No | `false` | Feature flag enabling Clerk authentication |
| `CLERK_JWT_PUBLIC_KEY` | When Clerk enabled | - | Public key for JWT verification (PEM format) |
| `CLERK_SECRET_KEY` | When Clerk enabled | - | Clerk **secret** key, `sk_test_...` or `sk_live_...` (never `pk_...`) |
| `CLERK_PUBLISHABLE_KEY` | When Clerk enabled | - | Clerk publishable key (`pk_test_...` / `pk_live_...`; backend-owned, delivered to the frontend at runtime) |
| `CLERK_JWT_AUDIENCE` | When Clerk enabled | - | Clerk Frontend API URL for this instance (e.g. `https://your-app.clerk.accounts.dev`); verified against the JWT `iss` claim. Token `aud`/`azp` must match a `FRONTEND_DOMAINS` origin. |

Clerk is only advertised to the frontend when `USE_CLERK_AUTH=true` **and** the
public key, secret key, publishable key, and `CLERK_JWT_AUDIENCE` are set;
otherwise the app runs Django-only with a single backend warning. All three values must come from the same Clerk instance. A
publishable `pk_...` key pasted into `CLERK_SECRET_KEY` is a misconfiguration —
put it in `CLERK_PUBLISHABLE_KEY` and copy the instance's `sk_...` key into
`CLERK_SECRET_KEY` (or set `USE_CLERK_AUTH=false`).

### Django Email Verification

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DJANGO_EMAIL_VERIFICATION_REQUIRED` | No | `true` outside `DEBUG` | Require Django-registered users to verify their email before login and API/AI access. Set `false` only for local/e2e use. |

Verification and password-reset tokens are stored as SHA-256 hashes, expire
mandatorily, are single-use, and are sent in URL fragments (`#token=...`) and
submitted via POST body/header rather than GET query strings.

### Auth Rate Limits

Dedicated per-IP and per-account (or token) throttles for `/api/auth/*`.
Format is `<max requests>/<window>` where the window unit is `s`, `m`, `h`, or
`d`; a missing number before the unit means `1` (for example `5/h`).

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `AUTH_THROTTLE_LOGIN` | No | `10/15m` | Login attempts per IP and per normalized email |
| `AUTH_THROTTLE_REGISTER` | No | `5/h` | Registrations per IP and per normalized email |
| `AUTH_THROTTLE_PASSWORD_RESET` | No | `5/h` | Password-reset requests per IP and per normalized email |
| `AUTH_THROTTLE_RESET_PASSWORD` | No | `10/15m` | Password-reset submissions per IP and per token |
| `AUTH_THROTTLE_VERIFY_EMAIL` | No | `20/15m` | Email verification attempts per IP and per token |
| `AUTH_THROTTLE_VERIFY_RESET_TOKEN` | No | `20/15m` | Reset-token checks per IP and per token |

### Auth Token Lifetime

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `AUTH_TOKEN_TTL_SECONDS` | No | `2592000` (30 days) | Absolute lifetime of a DRF auth token. Expired tokens return 401 and are rotated on the next login. Set `0` to disable expiry. |

### Basic Authentication

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `BASIC_AUTH_USER` | No | `admin` | Username for auxiliary services basic auth |
| `BASIC_AUTH_PASSWORD` | No | - | Password for auxiliary services basic auth |
| `BASIC_AUTH_HASH` | No | Auto-generated | Apache-style password hash for nginx |

### Stealth Mode

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `STEALTH_MODE` | No | `false` | Enable authentication requirements |
| `STEALTH_ALLOWLIST` | No | `false` | Enable allowlist-based access control |
| `REACT_APP_STEALTH_MODE` | Frontend | `false` | Frontend stealth mode flag |
| `REACT_APP_STEALTH_ALLOWLIST` | Frontend | `false` | Frontend allowlist flag |

---

## External Services

### AWS S3

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `AWS_ACCESS_KEY_ID` | Optional* | - | AWS access key for S3 backups |
| `AWS_SECRET_ACCESS_KEY` | Optional* | - | AWS secret key |
| `AWS_STORAGE_BUCKET_NAME` | No | `cratico-backups` | S3 bucket name for backups |
| `AWS_S3_REGION_NAME` | No | `eu-north-1` | AWS region |
| `AWS_DEFAULT_REGION` | No | `eu-north-1` | AWS default region (for OpenSearch snapshot) |
| `AWS_BEARER_TOKEN_BEDROCK` | No | - | Bearer token for AWS Bedrock (ML features) |

**Note**: Only required if you want to use S3 for backups or OpenSearch snapshots.

### GEMI API (Greek Company Registry)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `GEMI_API_KEY` | Optional* | - | API key for GEMI service |
| `HAVE_AFM_FETCH_JOB` | No | `true` | Enable/disable automatic company data fetching |

**Note**: Only required if you want to fetch company data from GEMI.

### AWS SES (Email)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `AWS_SES_ACCESS_KEY_ID` | Yes (email) | placeholder | IAM access key for SES |
| `AWS_SES_SECRET_ACCESS_KEY` | Yes (email) | placeholder | IAM secret key for SES |
| `AWS_SES_REGION_NAME` | No | `eu-north-1` | SES region |
| `DEFAULT_FROM_EMAIL` | No | `noreply@crati.co` | From address for notification emails |

### AI / OpenRouter

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `OPENROUTER_API_KEY` | Optional | - | System OpenRouter key used when no user key is stored |
| `OPENROUTER_API_BASE` | No | `https://openrouter.ai/api/v1` | OpenRouter API base URL |
| `AI_SECRETS_KEY` | When AI keys stored | - | Fernet key encrypting user AI keys at rest. Generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `AI_DEFAULT_MODEL` | No | `deepseek/deepseek-v4-flash` | Default OpenRouter model |
| `SYSTEM_AI_MONTHLY_CAP` | No | `0` | Monthly USD cap on system-billed AI spend (`0` = uncapped) |

---

## Feature Flags

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `INDEX_THE_OPENSEARCH` | No | `true` | Enable document indexing to OpenSearch |
| `TRANSMIT_TO_JAEGER` | No | `true` | Enable distributed tracing |
| `EXTRACT_THE_DOCS_FROM_PDFS` | No | `true` | Enable PDF text extraction |
| `HAVE_AFM_FETCH_JOB` | No | `true` | Enable company data fetching jobs |
| `LIGHT_WORKER` | No | `false` | Use lightweight worker (no PDF dependencies) |

---

## Frontend Configuration

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `REACT_APP_API_URL` | Yes | - | Backend API base URL |
| `REACT_APP_STEALTH_MODE` | No | `false` | Enable frontend authentication |
| `REACT_APP_STEALTH_ALLOWLIST` | No | `false` | Enable allowlist checks |

Note: auth methods (Clerk/Django) are **not** frontend variables — they come
from the backend at runtime via `/api/system/config/auth/`.

---

## Logging Configuration

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `BACKEND_LOG_LEVEL` | No | `INFO` | Backend application log level |
| `WORKER_LOG_LEVEL` | No | `INFO` | Celery worker log level |
| `DB_LOG_LEVEL` | No | `WARNING` | Database query log level |

Valid levels: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`

---

## Service URLs (Coolify/Production)

These are typically auto-generated by Coolify or your orchestration platform:

| Variable | Description |
|----------|-------------|
| `SERVICE_URL_NGINX` | Public URL for the application |
| `SERVICE_FQDN_NGINX` | Fully qualified domain name |
| `SERVICE_FQDN_REDIS_COMMANDER` | FQDN for Redis Commander (optional) |

---

## Environment File Examples

### Development (`.env.local.secrets`)
```bash
# Database
POSTGRES_USER=local_user
POSTGRES_PASSWORD=local_pass
POSTGRES_DB=local_diavgia
DB_HOST=db
DB_PORT=5432

# Django
DJANGO_SECRET_KEY=your_secret_key_here
DEBUG=true
ALLOWED_HOSTS=localhost,127.0.0.1

# RabbitMQ
RABBITMQ_USER=guest
RABBITMQ_PASSWORD=guest

# Redis (no password for local)
REDIS_HOST=redis
REDIS_PORT=6379
REDIS_PASSWORD=

# Feature flags (optional services disabled)
INDEX_THE_OPENSEARCH=false
TRANSMIT_TO_JAEGER=false
EXTRACT_THE_DOCS_FROM_PDFS=false
```

### Production (`.env.production.secrets`)
```bash
# Database
POSTGRES_USER=prod_user
POSTGRES_PASSWORD=<generate-with-openssl-rand-hex-32>
POSTGRES_DB=cratico_production
DB_HOST=db
DB_PORT=5432

# Django
DJANGO_SECRET_KEY=$(openssl rand -hex 50)
DEBUG=false
ENABLE_SSL=true
ALLOWED_HOSTS=app.example.com,www.app.example.com
FRONTEND_DOMAINS=https://app.example.com

# RabbitMQ
RABBITMQ_USER=prod_rabbitmq_user
RABBITMQ_PASSWORD=<generate-with-openssl-rand-hex-32>

# Redis
REDIS_HOST=redis
REDIS_PASSWORD=<generate-with-openssl-rand-hex-32>

# OpenSearch
OPENSEARCH_URL=http://opensearch-server.com:9200
OPENSEARCH_PASSWORD=<generate-strong-password-with-upper-lower-digit-special>
INDEX_THE_OPENSEARCH=true

# Observability
TRANSMIT_TO_JAEGER=true
GRAFANA_ADMIN_PASSWORD=<generate-with-openssl-rand-hex-32>
GRAFANA_SMTP_ENABLED=true
GRAFANA_SMTP_HOST=email-smtp.eu-north-1.amazonaws.com:587
GRAFANA_SMTP_USER=<ses-smtp-username>
GRAFANA_SMTP_PASSWORD=<ses-smtp-password>
GRAFANA_SMTP_FROM_ADDRESS=noreply@crati.co
GRAFANA_SMTP_FROM_NAME=Cratico Security
SECURITY_ALERT_EMAIL=security@example.com

# Clerk Authentication
USE_CLERK_AUTH=true
CLERK_JWT_PUBLIC_KEY="-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----"
CLERK_SECRET_KEY=sk_live_...
CLERK_PUBLISHABLE_KEY=pk_live_...
CLERK_JWT_AUDIENCE=https://your-app.clerk.accounts.dev

# AWS
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
AWS_STORAGE_BUCKET_NAME=your-backup-bucket
AWS_SES_ACCESS_KEY_ID=AKIA...
AWS_SES_SECRET_ACCESS_KEY=...
AWS_SES_REGION_NAME=eu-north-1

# AI
OPENROUTER_API_KEY=sk-or-...
AI_SECRETS_KEY=your_fernet_key

# GEMI
GEMI_API_KEY=your_gemi_api_key

# Celery
CELERY_CONCURRENCY=4
CELERY_WORKER_MAX_MEMORY_PER_CHILD=3000000
LIGHT_WORKER=false

# Security
STEALTH_MODE=true
FLOWER_BASIC_AUTH=admin:<generate-with-openssl-rand-hex-32>
```

Check the file before deploying:

```bash
python3 scripts/ci/check_required_env.py .env_files/.env.production.secrets
```

---

## Variable Precedence

1. **Environment variables** from `.env` files take precedence
2. **Docker Compose** `environment:` section overrides `.env` files
3. **Defaults** in application code apply when nothing is set

The production compose files (`docker-compose.prod.yml`,
`docker-compose.prod-no-db.yml`) pass every runtime variable explicitly to
backend, worker, beat, and flower. They rely on compose interpolation from the
`--env-file` (or Coolify's generated environment file) rather than an
`env_file:` mount, so values must be present in the compose project environment.
`DJANGO_SECRET_KEY`, `FRONTEND_DOMAINS`, the Postgres/RabbitMQ/Redis
credentials, and `FLOWER_BASIC_AUTH` use `${VAR:?required}` and fail compose
startup when missing. `docker-compose.prod-no-db.yml` also requires `DB_HOST`
and `DB_PORT`. `GRAFANA_ADMIN_PASSWORD` is required only when the `observability`
profile is enabled, and `OPENSEARCH_PASSWORD` only when the `search` profile is
enabled.

## Per-Service Variables

| Service | Required variables beyond connection URLs |
|---------|-------------------------------------------|
| backend | `DJANGO_SECRET_KEY`, `FRONTEND_DOMAINS`, `ALLOWED_HOSTS`, `POSTGRES_USER/PASSWORD/DB`, `RABBITMQ_USER/PASSWORD`, `REDIS_PASSWORD`, Clerk (`USE_CLERK_AUTH` + `CLERK_*` when enabled), `OPENROUTER_API_KEY`, `AI_SECRETS_KEY`, `AWS_*` / `AWS_SES_*`, `ENABLE_SSL`, `ENABLE_SILK`, `DJANGO_SUPERUSER_*` (optional bootstrap); `OPENSEARCH_URL`/`OPENSEARCH_PASSWORD` only with OpenSearch |
| worker | `DJANGO_SECRET_KEY`, `FRONTEND_DOMAINS`, `POSTGRES_USER/PASSWORD/DB`, `RABBITMQ_USER/PASSWORD`, `REDIS_HOST/PORT/DB/PASSWORD`, Clerk/AI/AWS SES vars; `OPENSEARCH_URL`/`OPENSEARCH_PASSWORD` only with OpenSearch |
| beat | `DJANGO_SECRET_KEY`, `FRONTEND_DOMAINS`, `POSTGRES_USER/PASSWORD/DB`, `RABBITMQ_USER/PASSWORD`, `REDIS_HOST/PORT/DB/PASSWORD`, Clerk/AI/AWS SES vars; `OPENSEARCH_URL`/`OPENSEARCH_PASSWORD` only with OpenSearch |
| flower | `DJANGO_SECRET_KEY`, `FRONTEND_DOMAINS`, `REDIS_HOST/PORT/DB/PASSWORD`, `FLOWER_BASIC_AUTH`, Clerk/AI vars |

---

## Security Best Practices

1. **Never commit** `.env` files to version control
2. Use **strong random values** for secrets in production
3. **Rotate credentials** regularly
4. Use **secret management** systems (AWS Secrets Manager, Vault) for production
5. Enable **authentication** (`STEALTH_MODE=true`) in production
6. Use **TLS/SSL** for all external connections in production
7. Set **restrictive ALLOWED_HOSTS** in production

---

## Validation

Check required Compose secrets first:

```bash
python3 scripts/ci/check_required_env.py --list
python3 scripts/ci/check_required_env.py .env_files/.env.production.secrets
docker compose -f docker-compose.prod.yml --env-file=.env_files/.env.production.secrets config >/dev/null
```

To check if your environment is properly configured:

```bash
# Check Django configuration
docker-compose exec backend python manage.py check

# Test database connection
docker-compose exec backend python manage.py dbshell

# Verify Celery connectivity
docker-compose exec worker celery -A diavgeia_project inspect ping

# Check OpenSearch connection
docker-compose exec backend python opensearch_test_connection.py
```

---

## Troubleshooting

### Database Connection Issues
- Verify `DATABASE_URL` or individual `POSTGRES_*` variables are correct
- Check `DB_HOST` matches your docker-compose service name
- Ensure database service is healthy: `docker-compose ps db`

### Celery Not Processing Tasks
- Check `CELERY_BROKER_URL` or `RABBITMQ_*` variables
- Verify RabbitMQ is running: `docker-compose ps rabbitmq`
- Check worker logs: `docker-compose logs worker`

### OpenSearch Connection Errors
- If you don't need search, set `INDEX_THE_OPENSEARCH=false`
- Verify `OPENSEARCH_URL` is accessible from worker/backend containers
- Verify `OPENSEARCH_PASSWORD` is set and the request authenticates with Basic auth
- Check OpenSearch health:
  `curl -u admin:$OPENSEARCH_PASSWORD http://opensearch:9200/_cluster/health`

### Tracing Overhead
- If Jaeger causes performance issues, set `TRANSMIT_TO_JAEGER=false`
- This disables tracing without affecting core functionality
