# AI Psychologist Backend

Backend API for a self-discovery and daily reflection application built with FastAPI.

Refresh tokens are opaque random values; only their SHA-256 hex digests are stored
in `refresh_tokens.token_hash`. Their lifetime is configured with
`REFRESH_TOKEN_TTL_DAYS` (default: 30 days).

Successful login returns an access token and a refresh token. Send the refresh
token to `POST /auth/refresh` to rotate the token pair. Reuse of a previously
rotated refresh token revokes its entire token family and emits a security event;
security logs never include refresh-token values.

`POST /auth/logout` revokes the presented token's complete family and is
idempotent. Scheduled cleanup can call the `PurgeExpiredTokens` use case; it
deletes expired rows immediately and keeps revoked rows for
`REVOKED_REFRESH_TOKEN_RETENTION_DAYS` (default: 30 days) before deletion.

Password reset requests use `POST /auth/password-reset/request`; the API returns
the same accepted response whether or not the email exists. Reset tokens are
one-time random values, stored only as SHA-256 digests, and expire according to
`PASSWORD_RESET_TOKEN_TTL_MINUTES` (default: 30). `EMAIL_DELIVERY=stub` discards
mail without logging the reset link until delivery is enabled. For real delivery,
set `EMAIL_DELIVERY=smtp`, `SMTP_HOST`, `SMTP_FROM_EMAIL`, and, when required,
`SMTP_USERNAME` and `SMTP_PASSWORD`. Production requires SMTP with STARTTLS.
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

Apply migrations with `uv run alembic upgrade head`. In Swagger (`/docs`),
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
- `GET /entries?q=...` searches the owner's text for a literal substring
  (case insensitive, up to 200 characters).
- `POST /mood` takes `{"score": 4}` on a scale of 1–5. You can record multiple
  moods in one day. `GET /mood` filters by `start_date` and/or `end_date`
  (ISO dates, inclusive), using each log's local day recorded at creation.

Both collections return `{"items": [...], "next_cursor": "..."}`, newest
first. Send `next_cursor` as `cursor` on the next request with the same
filters. A null cursor marks the last page. The default limit is 20 and the
maximum is 100.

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
