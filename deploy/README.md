# Deploy Olea API on a VDS

The production Compose project uses a published Linux amd64 image from
`ghcr.io/annasurvacheva/olea-api`. Caddy obtains and renews the certificate
automatically. Only Caddy publishes ports. Prometheus scrapes the API over
the private Compose monitoring network.

## Prepare the server

1. Install Docker Engine and Docker Compose v2 on a Linux amd64 VDS. Create a
   non-root deployment account named `olea` with SSH key access. Add it to the
   `docker` group and reconnect. Docker group access grants root-equivalent
   control of this server.
2. Point the API domain's A record at the VDS. Configure AAAA only when the
   server accepts public IPv6. Allow inbound TCP 80/443 at the provider firewall
   and host firewall. Keep the actual SSH port allowed and confirm a second SSH
   login before enabling a new firewall. Docker publishes only the proxy ports
   in this stack. [Docker firewall documentation](https://docs.docker.com/engine/network/packet-filtering-firewalls/)
3. Place this checkout at `/opt/olea`, owned by `olea`. The deployment uses
   `deploy/` and `observability/pgbouncer.ini` from the checkout. Application
   code comes from the registry image.
4. Sign in to GHCR as the deployment account when the package is private. Use a
   token with `read:packages` and package access. Pass it to
   `docker login ghcr.io -u <account> --password-stdin` from a secret manager
   or protected prompt. [GHCR authentication](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)

## Set production variables

Create `/opt/olea/deploy/.env` on the server and set permissions to `0600`.
Use the repository's `.env.example` as a reference. Set at least
`DEPLOY_DOMAIN`, `DEPLOY_ACME_EMAIL`, `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`,
`DUMMY_PASSWORD_HASH`, `PASSWORD_RESET_URL`, `SMTP_HOST`, `SMTP_PORT`,
`SMTP_STARTTLS=true` and `MAIL_FROM`. Use a real SMTP server with STARTTLS
and set `SMTP_USERNAME` and `SMTP_PASSWORD` if it requires authentication.
Production also requires an HTTPS `MAIL_WEB_URL` when you set it. Configure
`CORS_ALLOWED_ORIGINS` for the frontend domain. `ENVIRONMENT=production` and
the internal service URLs are set by Compose.

Generate the database password and JWT secret independently with
`openssl rand -hex 32`. The database password is embedded in an internal
PostgreSQL URL, so use hex or another URL-safe alphabet. Use an Argon2id
dummy hash with the same hashing settings as the application and quote the
hash with single quotes in the env file. Keep this file and the Docker
credential store on the server.

By default Caddy listens on TCP 80 and 443. `DEPLOY_BIND_IP`,
`DEPLOY_HTTP_PORT` and `DEPLOY_HTTPS_PORT` let you place an isolated test
instance on loopback. Keep the standard public ports for ACME. Caddy uses
`DEPLOY_PROXY_IP` in `DEPLOY_EDGE_SUBNET`. Change both if that subnet
overlaps a network on the server. Gunicorn trusts forwarded headers from that
proxy address. [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)

## Deploy and roll back

```bash
./deploy/deploy.sh v0.1.0
# Or use an exact CI image tag, e.g. sha- followed by the full Git SHA.
```

The script pulls the image, resolves its registry digest, waits for PostgreSQL,
PgBouncer and Redis, applies Alembic migrations in a separate container, and
starts the application, worker and beat. It waits for their health checks and
probes `/readyz` inside the application container before recording the active
digest. Repeating the same release keeps the same digest and persistent
volumes. The script serializes deploys via `deploy/.state/deploy.lock`. If a
process was killed and left an empty lock directory, confirm that no deploy is
running before clearing it.

On an activation failure the script tries the last verified application image
and returns a nonzero exit code. The running database schema stays at its
applied revision. Use backward-compatible migrations during application
rollouts. Before deploying a breaking migration, take a fresh backup and plan
the database recovery separately.

From outside the VDS, verify the real certificate, readiness and the metrics
rule.

```bash
curl -I http://api.example.com/readyz
curl -fsS https://api.example.com/readyz
curl -sS -o /dev/null -w '%{http_code}\n' https://api.example.com/metrics
```

Expect a redirect to HTTPS, a JSON readiness response, and HTTP 404. The
HTTPS response includes HSTS. Internal Prometheus uses `http://app:8000/metrics`.

## Back up and verify restore

`deploy/backup.sh` creates a dated UTC custom-format `pg_dump` with gzip
compression, checks its table of contents, and rotates copies after 14 days.
The default directory is `deploy/backups/`. Export `BACKUP_DIR` and
`BACKUP_RETENTION_DAYS` to override these values. The dump contains private
application data. Keep backups accessible to the deployment account and copy
them to protected off-site storage.

Install the included systemd units for a daily 03:15 UTC backup. These units
assume `/opt/olea`, user/group `olea`, and `/var/backups/olea`.

```bash
sudo install -d -m 0700 -o olea -g olea /var/backups/olea
sudo install -m 0644 deploy/olea-backup.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now olea-backup.timer
sudo systemctl start olea-backup.service
```

Restore into a uniquely named empty database to check a backup.

```bash
export DEPLOY_ENV_FILE="$PWD/deploy/.env"
export OLEA_IMAGE="$(cat deploy/.state/active-image)"
compose=(docker compose --env-file "$DEPLOY_ENV_FILE" -f deploy/docker-compose.prod.yml)
restore_db="olea_restore_$(date -u +%Y%m%dT%H%M%SZ)"
dump=/var/backups/olea/olea-YYYYMMDDTHHMMSSZ.dump
"${compose[@]}" exec -T postgres createdb -U olea "$restore_db"
"${compose[@]}" exec -T postgres pg_restore -U olea --exit-on-error \
  --no-owner --no-privileges -d "$restore_db" < "$dump"
"${compose[@]}" exec -T postgres psql -U olea -d "$restore_db" \
  -c 'SELECT version_num FROM alembic_version; SELECT count(*) FROM users;'
```
