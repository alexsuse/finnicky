# Private operations

Finnicky stores a SQLite database and immutable source PDFs on local disk. Keep the
database, archive, and backups readable only by the service owner. Enable full disk
encryption on the host. Never publish the service, its data directory, or its backup
files on the public internet.

## Private same-origin HTTPS

Install the backend and built frontend on one host on a trusted private network or
VPN. The browser should load the UI and `/api` from the **same HTTPS origin**. Bind
Uvicorn to loopback, for example `127.0.0.1:8000`; expose only the HTTPS reverse
proxy on the private interface. A Caddy example (replace the name with your private
DNS name and provision a certificate trusted by your devices):

```caddyfile
finnicky.internal {
    bind 10.0.0.5
    tls /etc/finnicky/tls/cert.pem /etc/finnicky/tls/key.pem
    reverse_proxy 127.0.0.1:8000
}
```

Before using this with real data, the coordinator must configure backend Host and
Origin validation for the private DNS name and make the backend recognize the proxy's
HTTPS scheme **only from that trusted proxy**. Login currently sets `Secure` on the
session cookie when the request scheme is HTTPS; an unconfigured reverse proxy can
therefore issue a cookie without `Secure`. Verify the browser receives `Secure`,
`HttpOnly`, and `SameSite=Lax` on the session cookie. Do not rely on frontend route
guards for access control. The current app uses a fixed synthetic demo database and
is not ready for production data until the import and deployment integration gates
are complete.

## Startup and upgrade

From `backend`, install the locked Python environment with `uv sync --locked`.
Build the UI from `frontend` with `pnpm install --frozen-lockfile` and `pnpm build`.
Run `uv run alembic upgrade head` before starting `uv run uvicorn app.main:app
--host 127.0.0.1 --port 8000`. Set up the owner password with `uv run python
-m app.auth.cli` before browser access; do not put passwords in process arguments
or logs.

For an upgrade, stop the application and any import process, create and verify a
backup, deploy the locked backend and built frontend, run migrations, then restart.
Check login, monthly totals, and source downloads from the private HTTPS origin.
Keep the old encrypted backup until the upgrade is verified. Restore into a separate
empty location if rollback is needed; never overwrite the live database in place.

## Encrypted backup and restore

Stop or pause imports while backing up. Archived source files must remain immutable
during backup; the database is copied with SQLite's online backup API, which includes
committed WAL transactions. The command bundles the database snapshot and archive
with a checksum manifest, then encrypts with AES-256-GCM. A fresh random salt and
nonce are generated for each backup. The key is derived from an interactive
passphrase with PBKDF2-HMAC-SHA256 (600,000 iterations). The passphrase is never
written to the archive or command line.

From `backend`:

```sh
uv run python -m app.ops.backup create --database /private/data/finnicky.sqlite3 --archive /private/data/archive --output /private/backups/finnicky-2026-12-11.enc
uv run python -m app.ops.backup restore --input /private/backups/finnicky-2026-12-11.enc --destination /private/restore-2026-12-11
```

The destination must not exist. On success it contains `database.sqlite3` and an
`archive/` directory. The restore checks the encryption tag, file hashes, and SQLite
integrity before placing the directory. Wrong passphrases and damaged backups fail.
Compare expected statement counts/totals and sample source hashes before switching
the service to restored data. Keep a second backup copy in a separate protected
location. Store the passphrase in a password manager with a recovery copy accessible
to the owner; losing it makes the backup unrecoverable. Test a clean restore after
each backup procedure change and periodically thereafter.
