# AI Psychologist Backend

Backend API for a self-discovery and daily reflection application built with FastAPI.

The [Olea Telegram Mini App](frontend/README.md) lives in `frontend/` and uses this API.

Refresh tokens are opaque random values; only their SHA-256 hex digests are stored
in `refresh_tokens.token_hash`. Their lifetime is configured with
`REFRESH_TOKEN_TTL_DAYS` (default: 30 days).

Successful login returns an access token and a refresh token. Send the refresh
token to `POST /auth/refresh` to rotate the token pair. Reuse of a previously
rotated refresh token revokes its entire token family and emits a security event;
security logs never include refresh-token values.

`POST /auth/logout` revokes the presented token's complete family and is
idempotent. Celery beat schedules `PurgeExpiredTokens` daily. Recently expired
and recently revoked rows remain available for replay detection during
`REVOKED_REFRESH_TOKEN_RETENTION_DAYS` (default: 30 days).

Password reset requests use `POST /auth/password-reset/request`; the API returns
the same accepted response whether or not the email exists. The worker generates
the one-time token, stores its SHA-256 digest and adds the token to the email link.
The token expires after `PASSWORD_RESET_TOKEN_TTL_MINUTES` (default: 30).
The client submits the token and a new password to
`POST /auth/password-reset/confirm`. Confirmation consumes the token, changes
the Argon2id password hash and revokes all refresh tokens in one transaction.
Existing access tokens expire normally (15 minutes by default).

Copy `.env.example` to `.env` for development. Inject a randomly generated JWT
key and SMTP/database credentials through your deployment's secret store in
production; never commit `.env`. Set `ENVIRONMENT=production` to enable startup
validation, HSTS, and secure admin cookies. Configure `PASSWORD_RESET_URL` to
the trusted HTTPS frontend, never a client-supplied host.

Start with `uv run python -m core.run`. This disables Uvicorn's `Server` header
and query-string access logs; application logs contain only method, path,
status, duration and safe security events. An equivalent external command is
`uvicorn main:app --no-server-header --no-access-log`. Apply the same header
and log policy at the reverse proxy and terminate HTTPS there.

`CORS_ALLOWED_ORIGINS` is a JSON array of explicit origins. Wildcards are
rejected, including when credentials are enabled. Allowed methods are GET,
POST, PATCH, DELETE and OPTIONS; allowed headers are Authorization, Content-Type
and Idempotency-Key. `MAX_REQUEST_BODY_BYTES` defaults to 1 MiB and is enforced before
route handling, including streamed requests without Content-Length. String
fields are bounded; `GET /questions/list` accepts `limit=1..100` (default 50)
and `offset=0..10000` (default 0).

## Journal API

Compose runs migrations during startup. For a host-run API, apply migrations
with `uv run alembic upgrade head`. In Swagger (`/docs`),
sign in and authorize with the access token. Journal routes use the account
and IANA time zone from the authenticated profile.

- `GET /questions/today` retrieves the question scheduled for the local date.
  An administrator can schedule questions with `POST /questions/create/`.
  If the local date has no scheduled question, the API returns 404.
- `POST /entries` takes `{"text": "..."}` (1–10,000 characters) and binds the
  entry to the question for today's local date. It returns 404 if that date has
  no question. `GET /entries/{id}`, `PATCH /entries/{id}` and
  `DELETE /entries/{id}` operate on the owner's entry. PATCH accepts only text.
- An optional `Idempotency-Key` on POST /entries can be 1–128 characters
  (letters, digits, periods, underscores, colons or hyphens, starting with a
  letter or digit). The same user, key and text replay the original 201
  response. Reusing the key with different text returns 422. Replay responses
  retain the original text even after an edit or entry deletion. Account
  deletion removes the replay records, journal entries and mood logs.
- `GET /entries?q=...` searches the owner's text by words or phrases
  (case insensitive, up to 200 characters). Quotes match adjacent words,
  `OR` matches either side, and a leading `-` excludes a word. Search uses
  the PostgreSQL `simple` dictionary without stemming.
- `POST /mood` takes `{"score": 4}` on a scale of 1–5. You can record multiple
  moods in one day. `GET /mood` filters by `start_date` and/or `end_date`
  (ISO dates, inclusive), using each log's local day recorded at creation.

Both collections return `{"items": [...], "next_cursor": "..."}`, newest
first. Send `next_cursor` as `cursor` on the next request with the same
filters. A null cursor marks the last page. The default limit is 20 and the
maximum is 100.

## Local Docker Compose stack

With Docker Engine and Docker Compose 2.24 or newer, run from the checkout:

```sh
docker compose up --build --wait
docker compose ps -a
curl -i http://127.0.0.1:8000/readyz
```

The defaults work without a local `.env`. To override them, copy `.env.example`
to `.env` and edit it locally. The API, Mailpit, Prometheus and Grafana ports
are bound to `127.0.0.1`. Set `APP_PORT`, `MAILPIT_WEB_PORT`,
`MAILPIT_SMTP_PORT`, `PROMETHEUS_PORT` and `GRAFANA_PORT` to avoid conflicts.
PostgreSQL, PgBouncer, Redis and the exporters are reachable on Compose networks.

- PostgreSQL must be healthy before PgBouncer, the `migrate` job and the
  PostgreSQL exporter setup job start. `migrate` runs `alembic upgrade head`
  directly on PostgreSQL and exits. API, worker and beat wait for its success
  and for healthy PgBouncer, Redis and Mailpit. Beat also waits for the API and
  worker. The PostgreSQL exporter waits for its setup job and the Celery
  exporter waits for the worker to answer `inspect ping`.
- The `backend` network carries data and task traffic. The `monitoring`
  network connects Prometheus, Grafana, the API and the exporters. The
  exporters also join `backend` to read their sources. Mailpit joins both so
  it can receive application mail and Grafana alerts.
- The `olea` project prefix scopes the networks, application image and named
  volumes. PostgreSQL, Redis, beat, worker metrics, Mailpit, Prometheus and
  Grafana have their own volumes. Redis uses AOF, a 64 MiB `maxmemory` limit
  and `noeviction`. Use `docker compose -p <project>` for a separate stack or
  to reuse the volumes of an existing Compose project.

PgBouncer authenticates the `olea` account with SCRAM and uses transaction
pooling. The pool has 12 regular and 4 reserve PostgreSQL connections for
the application database and admits up to 100 clients. API and Celery disable
their asyncpg and SQLAlchemy statement caches. SQLAlchemy still prepares
statements through the PostgreSQL protocol, which PgBouncer tracks across
transactions. Each Gunicorn worker reuses up to eight client connections to
PgBouncer, with four extra during bursts. Celery opens connections inside each
task's event loop. Use `COMPOSE_DATABASE_URL` for the application connection and
`COMPOSE_MIGRATION_DATABASE_URL` for a direct migration connection. The default
credentials are for local development.

```sh
docker compose logs -f app worker beat
docker compose logs migrate pgbouncer
docker compose run --rm migrate
docker compose down
```

`docker compose run --rm migrate` is safe to repeat on an upgraded database.
`docker compose down` preserves the named volumes. To reset a disposable test
project, run `docker compose -p <project> down --volumes` and
`docker image rm olea-backend:<project>`.

`GET /healthcheck` returns 200 when the API process is responsive and never
contacts dependencies. `GET /readyz` runs PostgreSQL `SELECT 1` and Redis
`PING` in parallel with independent deadlines (0.75 s each by default).
It returns 200 when both checks are `ok`, or 503 with the failed check marked
`unavailable` or `timeout`. Keep liveness and readiness separate so a Redis
outage can mark the API unready without restarting the process.

```sh
docker compose stop redis
curl -i http://127.0.0.1:8000/readyz
curl -i http://127.0.0.1:8000/healthcheck
docker compose start redis
```

Profile, questions, mood aggregates and journal reads fall back to PostgreSQL
during an outage. Readiness probes bypass the cache cooldown and can report
recovery immediately. Login returns 503 while the shared Redis limiter is
unavailable. Registration uses a bounded, per-process IP quota during the
outage. Requests authorized with an existing access token can still read the
database.

For a host-run API, configure `REDIS_URL` and the pool/timeout fields from
`.env.example`. Use `rediss://` for TLS and supply credentials through the
environment. Pool and timeout overrides belong in the dedicated variables.
Optional live Redis tests use an exported `TEST_REDIS_URL`; they delete only
their uniquely named keys.

## Celery worker and beat

`docker compose up --build -d --wait` starts the API, prefork worker and beat
from the same image. For a host-run worker, use:

```sh
uv run celery -A infrastructure.tasks.worker:celery_app worker \
  --pool=prefork --concurrency=2 --loglevel=INFO --queues=default,notifications
```

Redis DB 0 holds application data and ping idempotency keys. DB 1 is the
Celery broker and DB 2 stores JSON task results for one hour. Host-run
services read `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND`. For Compose
overrides, set `COMPOSE_CELERY_BROKER_URL` and `COMPOSE_CELERY_RESULT_BACKEND`.
Application code uses the `TaskDispatcher` port. Celery tasks live in
`infrastructure/tasks`. Ping, the reminder tick and token cleanup run on
`default`. Each reminder delivery runs on `notifications`.

With `ENVIRONMENT=development` or `test`, open `/docs` and run
`POST /system/tasks/ping` with `{"idempotency_key":"ping-1"}`. A 202 returns a
`task_id`; look for that ID and `result=pong` in `docker compose logs -f worker`.
Submit the same key again to see `result=duplicate`. The worker claims the key
with a 30-second Redis lease and keeps the completion marker for one hour.
The ping performs a read-only PostgreSQL probe using a session scoped to the task.

The API allows two seconds for publication and returns 503 when it cannot
confirm delivery. A timed-out publication can still arrive at the worker.
Reuse the same idempotency key if you retry the same operation.

With late acknowledgements, Redis can redeliver unfinished tasks after a worker
crash. After `docker compose kill worker`, allow at least the 60-second Redis
visibility timeout plus polling time for recovery. To reproduce, submit a new
key with `"delay_seconds": 10`, wait for `ping started`, kill and start the worker,
then look for `result=pong` with the same task ID. A delay above 12 seconds hits
the soft limit. The prefork pool enforces a hard limit of 20 seconds. Transient
connection failures get up to three retries with exponential backoff and jitter.

### Scheduled jobs

Compose runs one beat process. The `beat_schedule` volume holds the scheduler
state and an exclusive lock. Keep one scheduler per broker schedule. Watch
publication and execution with `docker compose logs -f beat worker`.

- `reminders.dispatch_due` runs every 60 seconds. It selects users by their
  profile timezone and queues delivery for 20:00 local time by default. During
  a spring-forward gap the reminder moves forward by the gap. During a fall-back
  overlap it uses the first occurrence. The broker expires each tick after one
  interval and the worker discards timestamps 90 seconds old or older by default.
- `reminders.send_one` queues `email.send`, which loads the question for the
  user's local date and uses `reminder:{user_id}:{local_date}` in Redis for 27 hours.
  A confirmed failure before SMTP accepted the message releases the claim for
  retry. An ambiguous SMTP response keeps the claim to prevent a duplicate.
  When Redis is unavailable the reminder is skipped. `EMAIL_DELIVERY=smtp` uses
  the shared SMTP settings. `stub` records a simulated delivery in worker logs.
- `auth.cleanup_expired_tokens` runs daily at 03:00 UTC by default. It commits
  batches of up to 500 rows and skips rows locked by concurrent transactions.
  The retention window starts at revocation for revoked tokens and expiration
  for other tokens.
- `system.ping` runs every five minutes by default and checks PostgreSQL from
  a worker process.
- `notifications.process_outbox` drains the durable push outbox every 10 seconds.

The schedule can be changed with the reminder, cleanup and heartbeat settings
in `.env.example`.

## Notification settings and devices

Send an access token with each request. `POST /devices` takes a hexadecimal
iOS token, `platform` set to `ios`, and `environment` set to `sandbox` or
`production`. Registering the same token updates the existing row and assigns
it to the current account. `DELETE /devices/{token}` removes only a registration
owned by the current account and returns 204 for an absent registration.

Use `GET` and `PATCH /users/me/notification-settings` to read and update
`enabled` and the local `reminder_time` in `HH:MM` format. `null` restores the
default from `REMINDER_DEFAULT_HOUR`. The preference applies to push and email.
The reminder tick commits one push event per user and local date before it
publishes email work. Disabling reminders skips queued push events.

The current push provider simulates delivery in worker logs. Set
`PUSH_LOGGING_RESULT` to `invalid_token` or `temporary_error` for a local
failure scenario. [APNs architecture and response handling](docs/apns.md)

## Email and Mailpit

The local Compose stack delivers welcome, password reset and daily reminder
emails through Mailpit. Open the inbox at `http://127.0.0.1:8025`. Host-run
workers use `SMTP_HOST=localhost` and `SMTP_PORT=1025`. If Compose needs a
different SMTP server, configure `COMPOSE_SMTP_HOST`, `COMPOSE_SMTP_PORT` and
`COMPOSE_SMTP_STARTTLS`. Set `MAIL_FROM` for the sender identity and `MAIL_WEB_URL`
for the journal link. `PASSWORD_RESET_URL` points to the frontend reset form.
Production uses a trusted HTTPS frontend and an SMTP server with STARTTLS.

`email.send` renders matching HTML and plain text templates and delivers them
as `multipart/alternative`. Registration accepts an optional `display_name`
for the greeting. Reminder delivery requires a question for the user's local
date. Auth events are published after the database commit using identifiers.
Publication is best effort and a broker failure is logged separately from the
registration response. A reset can be requested again once the broker recovers.

For the HTTP integration test against an isolated Compose stack, set
`TEST_MAIL_API_URL` and `TEST_MAILPIT_URL` and run
`pytest tests/auth/test_mailpit.py -q`. It creates a synthetic account and checks
both MIME parts and one-time use of the reset link.

## Cache and auth quotas

The key namespace is `olea:v1`. Redis stores validated Pydantic JSON.
Malformed values count as misses and can be replaced by a successful load.

- **Question of the day** uses `olea:v1:question:{date}:{id}:{xmin}`. Its TTL
  is capped by the user's next local midnight. PostgreSQL's row revision
  separates edited questions and the date lookup prevents an old key from
  serving a deleted or rescheduled question.
- **Profile** uses `olea:v1:user:{id}:profile:{version}`, capped at 120 seconds
  by default. Each profile edit, including timezone, rotates the version in
  the same database transaction. Reads still check account existence and
  version in PostgreSQL before serving cached data. Editing or deleting an
  account attempts to remove the previous profile key immediately.
- **Mood aggregates** use
  `olea:v1:user:{id}:mood:{version}:{start_date}:{end_date}`, capped at 300
  seconds. `GET /mood/aggregate` accepts an inclusive range of up to 366
  days and returns count, mean (null when empty), and counts for scores 1–5.
  Create, PATCH and DELETE rotate one user version in the same transaction
  as the change, invalidating all periods. Deleting the account makes all
  profile and mood versions unreachable. Inactive keys expire naturally.
- **Journal entries and auth tokens** stay outside the cache. Entries contain
  private, editable text. Token rotation and revocation require authoritative
  state.

TTL jitter shortens the configured TTL by up to 10%. SET NX leases expire in
3 seconds by default. The lease holder alone can publish or release it.
Other readers wait up to 200 ms for a fill, then load directly from PostgreSQL
without publishing. Cache connection failures also bypass Redis, with a
per-process cooldown before one optional operation probes for recovery.
Logs emit `cache_hit` and `cache_miss` with type and cumulative per-process
count from the first lookup, with no keys or data values.

Login permits 5 schema-valid attempts per 60 seconds by IP and normalized
email. Registration permits 5 per 300 seconds by IP. One atomic Redis script
increments the counter and sets expiry. The window starts with the first
attempt and blocked requests do not extend it. Keys store HMAC digests of
the identifiers. HTTP 429 includes a whole-second `Retry-After`. During a
Redis outage, login returns 503 and registration uses the local IP quota.
Behind a reverse proxy, configure Uvicorn to accept forwarded headers only
from the known proxy addresses. The application reads the ASGI peer IP.
All TTLs and limits can be configured in `.env`.

## Prometheus metrics

Compose runs the API with two Gunicorn workers by default. Configure the count
with `GUNICORN_WORKERS`. The API exposes the Prometheus text format at `/metrics`.
Prometheus is available on loopback port 9090 by default and keeps 15 days of
data in the `prometheus_data` volume. It scrapes `api`, `redis`, `postgres` and
`celery` every 15 seconds. Exporter ports stay on the Compose network. Keep the
API metrics endpoint internal at the production ingress.

The PostgreSQL setup container creates `olea_metrics` and grants
`pg_read_all_stats`. Set `POSTGRES_EXPORTER_PASSWORD` in `.env`. The Celery
exporter reports the depth of the `default` and `notifications` Redis queues
across priority buckets and reads active tasks, task outcomes, and email and
push counters from the worker's metrics volume. `olea_celery_broker_up` reports
broker availability separately from exporter availability. Set
`PROMETHEUS_ENVIRONMENT` to label the scraped metrics and select them in Grafana.

HTTP metrics use the route template, HTTP method and response status. Unmatched
requests share `handler="unmatched"`. Readiness, liveness and scrapes are
excluded. API process counters remain summed when a Gunicorn child exits, and
the `livesum` in-flight gauge drops that child's contribution. API metrics
reset when the container starts. Celery delivery counters reset when the worker
container starts.

Use these queries on the Prometheus expression page or through its HTTP API.

```promql
up{job=~"api|redis|postgres|celery"}
sum(rate(olea_http_requests_total[1m]))
count by (handler) (olea_http_requests_total)
histogram_quantile(0.95, sum by (handler, le) (rate(olea_http_request_duration_seconds_bucket[5m])))
```

## Grafana dashboards and alerts

Grafana generates a random initial password on a fresh volume when
`GRAFANA_ADMIN_PASSWORD` is empty. Retrieve it locally with:

```sh
docker compose exec grafana cat /var/lib/grafana/.initial-admin-password
```

Set `GRAFANA_ADMIN_USER` to choose the initial login instead of `admin`.
Set `GRAFANA_ADMIN_PASSWORD` before the first start to supply your own password.
Open Grafana at `http://localhost:3001` (or set `GRAFANA_PORT`) and sign in.
The **Olea** folder contains **Olea Operations** for HTTP, Celery, Postgres and
Redis, and **Olea Business** for cache, accounts and delivery attempts. Both
dashboards use the `Environment` and `Rate interval` selectors. Dashboard JSON
and alert definitions live in `grafana/` and load from files. The administrator
credentials initialize the Grafana data volume on first start.

The provisioned rules evaluate every 30 seconds and fire when the condition
holds for 30 seconds. They cover a 5xx share above 5%, route p95
above 500 ms, growth of more than ten pending messages in a Celery queue over
five minutes, and unavailable Prometheus scrape targets. Grafana sends these
notifications through Mailpit to `GRAFANA_ALERT_RECIPIENT`.
Open Mailpit at `http://localhost:8025` (or set `MAILPIT_WEB_PORT`).

## Sentry

Create a FastAPI project in your Sentry organization and put its client DSN in
the runtime environment shared by the API, Celery worker, and beat. An empty
`SENTRY_DSN` disables reporting. Set `SENTRY_ENVIRONMENT` to `local`, `staging`,
or `production`. The default follows `ENVIRONMENT=production` and is `local`
otherwise. Trace sampling defaults to 100% in `local` and `staging` and 5% in
`production`. Set `SENTRY_TRACES_SAMPLE_RATE` to override the sampling rate.
Error events are independent of trace sampling.

Set the same `SENTRY_RELEASE` for all three services. Compose passes it as a
build argument and the image retains it as a runtime default.

```sh
export SENTRY_RELEASE="olea-backend@$(git rev-parse --short HEAD)"
docker compose up -d --build app worker beat
```

For a smoke check, set `SENTRY_SMOKE_ENABLED=true` in an isolated local or
staging deployment and restart the API and worker. The flag defaults to false
and both production settings disable the checks. Send synthetic requests only.

```sh
curl -i -X POST http://localhost:8000/_internal/sentry-smoke/api
curl -i -X POST http://localhost:8000/_internal/sentry-smoke/worker
```

The API returns `500` and the worker dispatch returns `202`. In Sentry Issues,
find `SentryApiSmokeError` and `SentryWorkerSmokeError` under the chosen
environment. The worker reports once after its retry is exhausted. Check the
file and line number in the stack, the release, and the `service` tag. Match
each event's `request_id` to the corresponding `X-Request-ID` response header
and API log. For the worker, open the trace to see the API request and task.
Request bodies, headers, concrete URLs, task arguments, exception messages,
and frame locals are excluded. Disable the smoke flag and restart when done.

In Sentry **Monitors → Alerts**, create an issue alert scoped to this project
and the `production` environment. Select **A new issue is created** and add an
email notification for the intended member or team. Use a new issue in the
staging environment with a temporary staging rule to verify mail delivery
without exposing the smoke checks in production. See the
[Sentry alert setup](https://docs.sentry.io/product/monitors-and-alerts/alerts/create-alerts/).

## Checks

Use a separate PostgreSQL database for integration tests: the fixture applies
Alembic migrations and deletes test rows. Never point `TEST_DATABASE_URL` at
the application database.

```sh
uv sync --frozen
uv run pytest -q
uv run ruff check .
uv run mypy .
uv run pip-audit --strict
uv run pip-audit -r requirements.txt --require-hashes --disable-pip --strict
```

`pyproject.toml` is the dependency source, `uv.lock` locks development and
runtime versions, and `requirements.txt` is the runtime export with hashes.
Regenerate it after dependency changes:

```sh
uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file requirements.txt
```

See [the OWASP checklist](docs/owasp-api-checklist.md) for evidence, remaining
deployment controls and the Swagger verification procedure.

See [the PostgreSQL performance report](docs/perf-queries.md) for query plans,
benchmark results, and steps to reproduce them in a disposable Compose database.

## CI and release

GitHub Actions runs Ruff, mypy (strict for application and runtime code),
pytest with an 85% coverage gate, and `alembic check` against PostgreSQL.
It starts Redis, Mailpit, the API and a Celery worker for integration tests.
The coverage XML and test results are downloadable from each run.

The image job audits the hashed runtime requirements with `pip-audit`, runs
the built container, and gates publication on a Trivy critical-vulnerability
scan. There are currently no vulnerability exceptions. If an exception is
ever necessary, document the advisory ID, justification, owner and expiry
next to the audit configuration.

Pushes to `main` publish `main` and `sha-<full commit SHA>`. A version tag
such as `v0.1.0` publishes that version tag and its SHA tag. GHCR creates the
package on its first successful publication using GitHub's built-in token.
The publish job has package-write access, and pull requests only build and scan.
See [VDS deployment and database backups](deploy/README.md).
