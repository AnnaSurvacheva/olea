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

Create `/opt/olea/deploy/.env` and `/opt/olea/deploy/.env.app` on the server
with permissions `0600`. Use the repository's `.env.example` as a reference.

- Put `DEPLOY_DOMAIN`, `DEPLOY_ACME_EMAIL`, `POSTGRES_PASSWORD`,
  `POSTGRES_APP_PASSWORD`, `POSTGRES_MIGRATION_PASSWORD` and
  `POSTGRES_EXPORTER_PASSWORD` in `.env`.
- Put `JWT_SECRET_KEY`, `DUMMY_PASSWORD_HASH`, `PASSWORD_RESET_URL`,
  `EMAIL_DELIVERY=smtp`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_STARTTLS=true` and
  `MAIL_FROM` in `.env.app`.

Use a real SMTP server with STARTTLS
and set `SMTP_USERNAME` and `SMTP_PASSWORD` if it requires authentication.
Production also requires an HTTPS `MAIL_WEB_URL` when you set it. Configure
`CORS_ALLOWED_ORIGINS` for the frontend domain. `ENVIRONMENT=production` and
the internal service URLs are set by Compose.

Generate each database password and the JWT secret independently with
`openssl rand -hex 32`. Keep the existing bootstrap password when upgrading
an existing PostgreSQL volume. Use an Argon2id
dummy hash with the same hashing settings as the application and quote the
hash with single quotes in the env file. Keep this file and the Docker
credential store on the server.

### Rotate the access-token signing key

Keep `JWT_SECRET_KEY` unchanged during this procedure. The application also
uses it for password reset links, admin sessions and quota keys. The first
rotation starts with `JWT_SECRET_KEY` as the current access signing key.

1. Generate an independent random key. Add it as `JWT_ACCESS_VERIFICATION_KEY`
   on every API instance and verify that the rollout is complete.
2. Set `JWT_ACCESS_SIGNING_KEY` to the new key and
   `JWT_ACCESS_VERIFICATION_KEY` to the previous signing key. Verify that the
   current signing key has switched across every instance.
3. Wait at least `ACCESS_TOKEN_TTL_MINUTES` from the last instance update,
   allowing for clock skew. Remove the temporary verification key everywhere.

If the previous access signing key is compromised, remove it without a grace
period. Users with expired or rejected access tokens can refresh their sessions
using their existing refresh tokens. Compromise of `JWT_SECRET_KEY` also
requires incident handling for each of its other uses.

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

The script pulls the image and resolves its registry digest. It validates
the production environment in that image before changing running services or
applying migrations. It then waits for PostgreSQL and Redis, provisions
database roles, starts PgBouncer, applies migrations, and starts the API,
worker and scheduler. It waits for their health checks and
probes `/readyz` inside the application container before recording the active
digest. Repeating the same release keeps the same digest and persistent
volumes. The script serializes deploys via `deploy/.state/deploy.lock`. If a
process was killed and left an empty lock directory, confirm that no deploy is
running before clearing it.

Production PostgreSQL uses three roles. The bootstrap role `olea` provisions
roles and extensions. Alembic connects directly as `olea_migrator`, which
owns the application schema objects. API and worker processes connect through
PgBouncer as `olea_app` with table DML and sequence usage.
New volumes use UTF-8 with a Unicode-aware locale. The deployment checks
Cyrillic full-text matching on the actual database. If an existing volume
fails the check, take a backup, restore into a fresh Unicode-aware PostgreSQL
cluster, then run the deployment against the recovered cluster.

The migration that removes journal text snapshots requires downtime on its
first deployment. The script stops the public proxy and old writers before
taking a pre-upgrade dump and applying the migration. If activation fails after
that migration, bring up a compatible image or restore the pre-upgrade dump
according to the recovery plan. For compatible upgrades the script attempts
the last verified image on activation failure.
If the pre-upgrade backup fails, the script cancels the migration and starts
the containers that were running before the backup attempt.

From outside the VDS, verify the certificate, liveness and internal-route rules.

```bash
curl -I http://api.example.com/healthcheck
curl -fsS https://api.example.com/healthcheck
for path in /metrics /readyz /admin/login /questions/create/; do
  curl -sS -o /dev/null -w '%{http_code}\n' "https://api.example.com$path"
done
```

Expect a redirect to HTTPS, a JSON liveness response, and HTTP 404 for each
internal path. The HTTPS response includes HSTS. Internal Prometheus uses
`http://app:8000/metrics`. The deployment waits for internal `/readyz`.

## Admin access

The admin proxy requires a client certificate from a dedicated operator CA.
Issue short-lived client certificates to individual operators, keep their
private keys on their devices, and keep the operator CA private key off the VDS.
Put its public CA certificate on the VDS and set `DEPLOY_ADMIN_CLIENT_CA_FILE`
to the absolute path. The proxy listens only on loopback. Start it when ready.

```bash
export DEPLOY_APP_ENV_FILE="$PWD/deploy/.env.app"
export OLEA_IMAGE="$(cat deploy/.state/active-image)"
docker compose --env-file deploy/.env -f deploy/docker-compose.prod.yml \
  --profile admin up -d admin-proxy
ssh -N -L 8443:127.0.0.1:8443 olea@api.example.com
```

Use the operator certificate and trust the admin proxy's local server CA on
the operator device. The proxy stores that public root certificate at
`/data/caddy/pki/authorities/local/root.crt` inside the admin proxy container.
Open `https://localhost:8443/admin/` through the tunnel and sign in
with the operator's admin account. Session IDs are server-side, expire after
30 minutes, and are invalidated by sign-out or a password change. If an
operator key is exposed, replace the affected CA trust or disable the admin
proxy pending rotation. The journal and public API remain available.

## Monitoring

Prometheus scrapes the API, Celery workers and queue, PostgreSQL, and each Redis
instance. Cache and Celery task results can be evicted. The broker and
authentication state persist separately with a no-eviction policy. Application
readiness checks writes to the authentication store and falls back to
PostgreSQL for data when the optional cache is unavailable.

Put `GF_SMTP_HOST`, `GF_SMTP_USER`, `GF_SMTP_PASSWORD`,
`GF_SMTP_FROM_ADDRESS` and `GRAFANA_ALERT_RECIPIENT` in a separate
mode-0600 `deploy/.env.monitoring`. Use an SMTP endpoint that supports STARTTLS.
Start the Grafana profile with the same environment exports as the admin
command, then access Grafana through an SSH tunnel to loopback port 3001.

```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.prod.yml \
  --profile monitoring up -d grafana
```

Check that all scrape targets are healthy. Verify the Grafana contact point with
a test notification to the on-call address and confirm that a deliberately
stale heartbeat alert fires and resolves on a staging instance.

The metadata cleanup task removes expired reset tokens after one day and
notification events and journal replay keys after 30 days. Retry a journal
write with its idempotency key within that 30-day window.

## Back up and verify restore

`deploy/backup.sh` checks a PostgreSQL custom-format dump, encrypts it using
OpenSSL 3 CMS with AES-256-GCM, and rotates local copies after 14 days. The
default directory is `deploy/backups/`. Set `BACKUP_DIR` and
`BACKUP_RETENTION_DAYS` to override these values.

Create a recovery certificate with an RSA public key. Keep the private key
offline and put the public certificate on the backup server. Set
`BACKUP_RECIPIENT_CERT` to the public certificate path in a mode-0600
`deploy/.env.backup`. Configure an off-site rclone remote for the backup service
account and set `BACKUP_REMOTE`, for example `backup-storage:olea-dumps`.
Use immutable off-site storage and configure its retention with your provider.
The scheduled job reports failure if the off-site copy fails. After a successful
upload, it atomically records the completion time in the deployment state
directory. The metrics exporter reads this timestamp from a read-only mount.
Grafana alerts if the timestamp is missing or older than 30 hours. To clear
this alert, verify that an encrypted archive exists at the remote destination
and that the scheduled job and metrics exporter share the same state directory.
Grafana also warns when an unexpired password reset request stays pending for
three minutes. Check the Celery notification queue and SMTP delivery results.

Install the included systemd units for a daily 03:15 UTC backup. These units
assume `/opt/olea`, user/group `olea`, and `/var/backups/olea`.

```bash
sudo install -d -m 0700 -o olea -g olea /var/backups/olea
sudo install -m 0644 deploy/olea-backup.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now olea-backup.timer
sudo systemctl start olea-backup.service
```

Copy a recent off-site archive to an isolated restore host and verify it with
the offline key. The script creates a unique empty database, verifies the dump
and migration revision, reports elapsed time, and drops the temporary database.

```bash
export DEPLOY_ENV_FILE="$PWD/deploy/.env"
export DEPLOY_APP_ENV_FILE="$PWD/deploy/.env.app"
./deploy/restore-check.sh /path/to/olea-YYYYMMDDTHHMMSSZ.dump.cms \
  /path/to/recovery-cert.pem /path/to/recovery-key.pem
```

Record restore time, age of the recovered data and migration revision as part
of each drill. For actual service recovery, restore into a fresh database with
the expected locale, run role provisioning against the restored schema, and
start the verified application image only after checking the data and readiness.
