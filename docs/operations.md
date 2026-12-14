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

Set `FINNICKY_PRIVATE_HOST=finnicky.internal` and preserve the original Host header.
Start Uvicorn with `--proxy-headers --forwarded-allow-ips 127.0.0.1` when Caddy
connects from that address. Keep the backend port reachable only by the local proxy.
Verify that login sends a cookie with `Secure`, `HttpOnly`, and `SameSite=Lax` from
the private HTTPS origin.

## Startup and upgrade

From `backend`, install the locked Python environment with `uv sync --locked`.
Build the UI from `frontend` with `pnpm install --frozen-lockfile` and `pnpm build`.
Run `uv run alembic upgrade head` before starting `uv run uvicorn app.main:app
--host 127.0.0.1 --port 8000`. Set up the owner password with `uv run python
-m app.auth.cli` before browser access; do not put passwords in process arguments
or logs.

For imports, set `FINNICKY_DATABASE` to a dedicated SQLite file before running
migrations and owner setup. Set `FINNICKY_ARCHIVE` to a private directory and
`FINNICKY_IMPORT_ACCOUNT` to a stable local identifier for the one Itaú account. Run one
Uvicorn process, sign in, and select **Importar faturas**. Choose PDF files there to
upload them: each is checked, imported and kept in the archive, so it survives
restarts and is part of backups. Optionally set `FINNICKY_INBOX` to a separate private
directory to also offer **Verificar pasta de faturas**. The scanner leaves inbox files
in place. Move processed files out to make room if the inbox reaches 100 PDFs.

Without import settings, the app uses the synthetic demo path by default. Load the
demo only with the explicit `uv run python -m app.seed_demo` command. Give real data its
own database, archive, and owner credential. Review any PDFs flagged by the importer
before relying on totals. A different PDF for the same account and due date stays
out of reports and leaves the earlier version and any edits intact. Imported cards
start without assigned holders and are scoped to the statement when the PDF has no
stable card identifier.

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

## Synthetic browser acceptance

From `frontend`, run `pnpm exec playwright install chromium` once, then
`pnpm build` and `pnpm exec playwright test`. The test starts a loopback server
with a temporary database, test credential, and repository-owned synthetic PDF.
