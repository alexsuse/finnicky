# Architecture

## Stack
Python 3.12+ (validated locally with 3.14), FastAPI/Pydantic, synchronous SQLAlchemy 2,
Alembic, SQLite; React/TypeScript/Vite, TanStack Query, Recharts. Use pdfplumber for
the initial Itaú adapter after a layout proof. uv manages the backend lock; pnpm manages
the frontend lock. pytest/Ruff and TypeScript/Vite are the foundation checks.
Tailwind/shadcn and Playwright can enter in the UI and end-to-end issues; they are not
needed to prove the initial read path.

## Modules and direction
`imports/contracts.py` defines source-neutral drafts, independent of ORM/API.
An adapter yields drafts and warnings; an import service validates, reconciles,
deduplicates, and persists. `storage` owns ORM mappings and transactions. `reporting`
owns calculations and response construction. `api` owns HTTP/auth boundaries. Frontend
consumes generated OpenAPI types and does not calculate authoritative financial totals.

## Runtime
Development: Vite proxies `/api` to loopback FastAPI. Built UI is served by FastAPI
after API routes. One backend process and one local SQLite file. Enable foreign keys,
WAL, and a bounded busy timeout. No network-shared database, queue, Redis, or Celery.
Scans will process serially; extract PDFs before opening short write transactions.

## Foundation safety boundary
The demo reads a fixed ignored `data/demo.sqlite3` location. Only the explicit demo seed
command loads a repository-owned synthetic fixture. No upload/scan/write HTTP endpoints
exist. Bind to 127.0.0.1. Add actual authentication and access tests before any route
accepts real financial files or data. Demo mode is not a deployable security model.

## Import extension boundary
`BillImportDraft` includes source key, content hash, account/card source identities,
due date, summary amounts, card totals, transactions, and warnings. Normalized dates
are optional; raw dates mandatory. Source row keys include page/column/row identity.
An Open Finance adapter can later supply equivalent drafts without embedding provider
logic in reporting. Transaction-level sync that does not provide closed bills will
need an explicit contract extension; it must not fabricate statements.

## Auth design (planned)
Use argon2-cffi password hashes. A first-run local CLI sets the owner credential, never
logs it, and does not accept it as a command-line argument. Opaque random session token
in HttpOnly/SameSite cookie; persist only its hash. Expiry and revocation enforced by
backend dependency. Secure cookies over HTTPS. CSRF token for state-changing requests,
including a defined login CSRF/origin defense. Throttle login attempts without trusting
unconfigured forwarded headers. Validate Host/Origin for local services. No JWT required.

## Files and backups (planned)
Store original PDFs under an application-owned archive with generated filenames.
Never serve the archive as static files; downloads require auth and safe identifiers.
Limit file size, validate type/content, bound parser resources, and reject traversal and
symlinks escaping the configured inbox. Logs contain opaque import IDs, not financial rows.
Use full-disk encryption and OS access control for live storage. SQLite backup API yields
a consistent snapshot; combine with immutable archived sources and a manifest, encrypt
the archive with a maintained tool, and test restore to a separate directory. Key storage
and recovery instructions must be settled in OPS-01. Disk encryption does not protect
against an authorized process on an unlocked machine.

## Contract evolution
Checked-in OpenAPI and JSON Schema are generated from Python types. API errors use
`{error:{code,message,details}}`. Update schema, generated TypeScript, fixtures, and
consumers together. Coordinator owns boundary changes and integration.
