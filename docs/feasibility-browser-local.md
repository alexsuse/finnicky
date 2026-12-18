# Feasibility: Finnicky as a browser-local static site

Status: feasibility study and spike, 2026-12-17. Not an implementation and not a decision.
Branch `spike-browser-local`. Spike code: `spikes/browser-local/`. Synthetic data only.

**Question:** could Finnicky be a hosted static site that runs entirely in the owner's
browser and keeps all data in browser storage, with no server holding financial data?

## Summary and recommendation

**It is technically feasible, and the cheapest credible route is (a): run the existing
Python code in Pyodide.** The spike shows that the unmodified Itaú parser produces a
`BillImportDraft` identical to native CPython for the synthetic fixture (Node and headless
Chromium). All nine Alembic migrations run in the browser through the app's own engine
factory. The SQLite database survives a reload, a full browser restart, and is gone after
"clear site data", with both IndexedDB (IDBFS) and OPFS. A strict CSP that allows no inline
script and no `eval`, and only this origin, produced no violations.

**I recommend keeping the local-server architecture (option c, status quo) as the supported
deployment for now.** Build the browser-local edition only if the owner decides that "no
server to run" is worth these costs:

- **Durability rests on the browser.** One "clear site data", a Safari eviction or a lost
  phone deletes everything that has not been exported. Backups become the owner's manual
  job.
- **The host can read everything.** Whoever serves the JavaScript can read all the data,
  because every visit runs the host's current code. No static-hosting setup removes that
  trust, and it is a new trust relationship the current private-network design does not have.
- **Multi-device use and the folder scan are lost.** Encrypted export files are the only
  sync that keeps plaintext off servers, and they are manual and single-writer.
- **Startup is heavy:** about 16 MB (brotli) to download on the first visit, and about
  10–15 s on a desktop until the parser and database are ready. A 4× CPU throttle,
  a rough proxy for a low-end phone, took 74 s.

If the owner wants it, do **(a) in a Web Worker with OPFS, the same Python services, and an
encrypted export compatible with the existing backup format**. Estimate: **4–6 weeks for one
engineer** (milestones below). Do **not** port the logic to TypeScript (b): it duplicates
about 3,500 lines of financial logic and 3,600 lines of tests. It also forces the PDF parser
to be re-derived on a different text extractor, which has to be revalidated against real
layouts. The financial invariants would then live in two codebases.

## Evidence: what was measured and what was inferred

Measured on 2026-12-17 on the owner's Windows 11 machine: Node v24.19.0, headless Chromium
159.0.8154.6 from Playwright 1.65.2, Pyodide 314.0.8 (CPython 3.14.2, Emscripten 5.0.3).
The server was on loopback, so **the download times in the timings below are close to zero**.
Network transfer comes on top. Each number comes from the result files in
`spikes/browser-local/measured/` or from repeated runs, as noted. Anything not listed in this
section is inferred, and is marked as inferred where it appears.

### Parser parity (measured)

| Check | Result |
| --- | --- |
| Pyodide (Node) draft vs native CPython draft, canonical JSON comparison | **Identical**, 6 of 6 runs |
| Pyodide (Chromium) draft vs native draft | **Identical** in every browser load (16 loads over 2 runs, plus the CSP and throttled runs) |
| Same in Chromium with the **real** `cryptography` 47.0.0 instead of the stub | **Identical** |
| Text diff of `build/pyodide-draft.json` vs `build/reference.json` | Only the final newline differs |

The fixture yields 2 cards, 8 transactions, due date 2026-12-05 and amount due 43200 centavos.
The native reference used the locked versions: pdfplumber 0.11.11, pdfminer.six 20260107 and
pydantic 2.14.4, under CPython 3.14.7. Pyodide used the same pdfplumber and pdfminer wheels
but its own builds of the compiled packages: **pydantic 2.12.5 / pydantic-core 2.41.5,
SQLAlchemy 2.0.48 and SQLite 3.39.0**. Natively they are pydantic 2.14.4, SQLAlchemy 2.1.10
and SQLite 3.50.4. Parity therefore held despite this version skew, but it is a standing
risk (see Open risks). Only one small synthetic PDF was compared. That proves the toolchain,
not parity on real layouts.

### Dependency findings (measured)

| Dependency | In Pyodide 314.0.8? | Result |
| --- | --- | --- |
| pdfplumber 0.11.11, pdfminer.six 20260107 | No; pure-Python wheels from PyPI installed with `micropip`, `deps=False` | Works. pdfplumber declares `Pillow>=13` and `pypdfium2`; neither is needed for text extraction (Pillow 13 is not in Pyodide, pypdfium2 has no wasm build), so dependency resolution must be skipped |
| pydantic / pydantic-core | Yes (2.12.5 / 2.41.5) | Works; older than the lock |
| cryptography | Yes (47.0.0; lock has 51.0.1) | **In Node 24: importing `cryptography.hazmat.primitives.ciphers` aborts the whole runtime with a Rust panic** (`crypto-probe.mjs`). **In Chromium the import works** and the parse is identical. pdfminer imports it at module load but uses it only for AES-encrypted PDFs, so the spike stubs it in Node |
| SQLAlchemy | Yes (2.0.48; lock has 2.1.10) | Works for engine, migrations, inspection |
| Alembic 1.20.1 + Mako 1.4.3 | No; pure-Python wheels | Work; also need `markupsafe` (in Pyodide). All migrations to head `9c4e2b7d1f53`, 17 tables, `render_as_batch` included |
| sqlite3 (stdlib) | Built in, SQLite **3.39.0** | Works; `PRAGMA foreign_keys` = 1; `journal_mode` reports `wal` |
| argon2-cffi | Yes (23.1.0 + bindings 25.1.0) | **Not tested** (inferred to load; listed in the Pyodide lock) |
| FastAPI / Uvicorn | Not used | No HTTP server exists in the browser; routes would become in-process calls |

### Size (measured)

Everything a cold load fetched for parse + migrate came to 26 files:
**24.6 MB raw, 17.4 MB gzip -9, 16.0 MB brotli**. These are compressed with Node's zlib.
A host's on-the-fly compression may differ, and the wheels and wasm are already partly
compressed.

| Largest items | Raw |
| --- | --- |
| `pyodide.asm.wasm` | 9.6 MB |
| `pdfminer_six` wheel (mostly CJK CMap data a Portuguese bill never uses; trimmable, inferred) | 6.6 MB |
| `python_stdlib.zip` | 2.5 MB |
| SQLAlchemy wheel | 2.0 MB |
| pydantic-core wheel | 1.3 MB |
| `pyodide.asm.mjs` | 1.25 MB |
| pydantic, alembic, the rest | < 0.5 MB each |

Adding the real `cryptography` brings the cold fetch to 27.0 MB raw. The backend sources
the spike needs are 67 kB. After the first load, every later load in the same profile
(reload, restart, after clearing site data) **fetched 0 bytes** from the server, all from the
HTTP cache (`Cache-Control: max-age=86400`).

### Cold start and timings (measured, ms)

Browser marks are milliseconds since navigation start. Headless Chromium, loopback, two full runs.

| Load | Pyodide ready | Packages + wheels ready | Fixture parsed | Migrations + flush done |
| --- | --- | --- | --- | --- |
| First visit (empty cache), IDBFS | 3,366–4,415 | 4,867–6,431 | 7,270–9,598 | 10,939–15,718 |
| First visit, OPFS | 3,469–5,932 | 5,103–10,618 | 7,093–13,936 | 10,747–18,407 |
| Reload / restart (warm HTTP cache) | 2,277–4,749 | 3,535–7,192 | 5,248–10,479 | 8,069–16,349 |
| First visit, **CPU throttled 4×** | 22,103 | 32,710 | 48,772 | **74,204** |

The parse alone took 121–368 ms in the browser on a warm runtime. The first import of the
parser modules took about 2 s. Running `alembic upgrade head` on every load took about
1.2–2.7 s, even when it was a no-op. In Node (6 runs): `loadPyodide` 3.0–3.9 s, packages
0.6–0.9 s, wheel install 0.8–2.0 s, parser import 1.8–3.2 s, first parse 165–439 ms, second
parse 75–210 ms, migrations 1.3–2.7 s. Native CPython on the same machine: parser import
0.74–0.91 s, parse 62–69 ms. Pyodide is roughly 3× slower than native for the parse.

The timings varied by up to 2× between runs on the same machine. They are indicative, not
benchmarks. **Inferred:** at 20 Mbit/s the 16 MB brotli payload adds about 7 s to the first
visit; Python runs on the page's main thread in the spike, so a real build must use a Web
Worker to keep the UI responsive.

### Persistence (measured)

Each load inserts one synthetic marker row, then flushes the file system to storage.

| Mode | First load | Reload | Browser closed and relaunched (same profile) | After `Storage.clearDataForOrigin` (all types) |
| --- | --- | --- | --- | --- |
| IDBFS (Emscripten file system kept in IndexedDB, `FS.syncfs`) | 1 row, file new | 2 rows, file existed | 3 rows | 1 row, file new (**data gone**) |
| OPFS (`pyodide.mountNativeFS` on `navigator.storage.getDirectory()`) | 1 | 2 | 3 | 1 (**data gone**) |

The database file was 287 kB after migrations. Only `finnicky.sqlite3` remained after
`engine.dispose()`, so the WAL was checkpointed on close. `navigator.storage.persisted()` and
`navigator.storage.persist()` both returned **false** in headless Chromium.
`navigator.storage.estimate()` reported a quota of about 10.7 GB for the origin.

Both modes in the spike **copy whole files** between Python's in-memory file system and
browser storage on each flush. A write is durable only after the flush finishes, so a tab
closed mid-flush loses that write (inferred from how `syncfs` works). Neither mode is SQLite
writing pages directly into OPFS.

### Strict CSP (measured)

This policy was served as a header on every response:
`default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'; style-src 'self';
img-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none';
require-trusted-types-for 'script'`. Under it, the full parse, migrations and OPFS flush
succeeded, the draft was identical, and the console reported no CSP or Trusted Types
violation. Pyodide needs `'wasm-unsafe-eval'` but not `'unsafe-eval'` or `'unsafe-inline'`.
That held for this spike page, not for the React UI, which was not tested.

Integrity: Pyodide's `loadPackage` checks each package against the SHA-256 in its lock file.
When a package URL returned 404, Chromium logged "SRI's integrity checks failed". The wheels
the spike installs with `micropip` from its own origin have **no** such check (see Security).

### Not measured

The spike did not measure or test the following: mobile Safari or any real phone; Firefox;
the React UI; Argon2id in Pyodide; the OFX import, deduplication, reporting and backup code
in Pyodide; the backend pytest suite under Pyodide; real Itaú PDFs; AES-encrypted PDFs;
storage behavior under disk pressure; and installation as a PWA.

## 1. Approaches compared

| | (a) Python in Pyodide | (b) Port to TypeScript | (c) Keep a local server (status quo), optionally hybrid |
| --- | --- | --- | --- |
| Financial logic | Unchanged Python: services, Pydantic contracts, reporting | Rewritten: imports service, OFX, D19 dedup, D12/D16/D17/D18 rules, reporting (about 3,500 lines) | Unchanged |
| PDF extraction | pdfplumber/pdfminer, identical output on the fixture (**measured**) | pdf.js text items have different geometry and grouping from pdfminer chars. `columns.py` and the row grammar must be re-derived and revalidated on real layouts (inferred, high risk) | pdfplumber |
| Storage | SQLite (Pyodide's 3.39.0) via SQLAlchemy on IDBFS/OPFS, whole-file flush (**measured**) | sql.js (in memory, manual export) or wa-sqlite / official SQLite WASM with an OPFS VFS that writes pages in place (inferred: better durability and performance) | SQLite on disk, WAL, online backup |
| Migrations | Same Alembic scripts (**measured**) | Rewrite as SQL migrations; keep them in step with Alembic or drop Alembic | Alembic |
| `cryptography` | Works in Chromium (**measured**); aborts in Node 24 (**measured**) | WebCrypto (AES-GCM, PBKDF2 native; Argon2 needs a wasm library) | Works |
| argon2-cffi | In Pyodide (not tested) | wasm library | Works |
| Tests | pytest can stay. CI must also run it under Pyodide to catch version skew (not yet tried). D20 private test stays native | Rewrite 3,600 lines of tests, or keep Python as an oracle and diff outputs. D20 needs a TS runner | Unchanged |
| Download / start | 16 MB brotli; 8–18 s desktop, 74 s at 4× CPU (**measured, loopback**) | Likely 1–3 MB, sub-second start (inferred) | Small UI bundle; server does the work |
| Effort | 4–6 weeks | 10–14 weeks plus revalidation | 0 |
| Main risk | Pyodide's package versions diverge from the lock; cold start on phones; durability | Two implementations of financial rules drifting; parser regressions on real bills | Needs a host machine and a private network for other devices |

**How the AGENTS.md financial invariants carry over.** All of them (integer centavos,
due-month reporting, the spending formula, raw dates, provenance, duplicate-looking
purchases, card identity, review gating) are code in `imports/`, `finance/` and `reporting/`.
Under (a) they are the same code, so carrying them over reduces to version parity, which CI
can check by running the suite under Pyodide. Under (b) every invariant must be
reimplemented and re-proved. JavaScript `number` is a float, so integer centavos need
discipline: safe-integer checks, or `bigint`, and never `parseFloat` on "1.234,56".

**Hybrids within (c).** (c1) The current server, reached from a phone through a private
network or VPN (`docs/operations.md`); this is the status quo. (c2) The same Python services
shipped twice: behind FastAPI on the owner's machine, and in Pyodide for a browser-only
edition. The UI talks to one interface with two transports, HTTP or a Web Worker. This is
how (a) should be built anyway, so both editions share one codebase. (c3) Keep processing on
the server and use the browser only as an offline cache of reports. This gains little and
adds sync work.

## 2. Spike results for (a)

- **Parser:** proven. The same `BillImportDraft` comes out in Node and Chromium (see Evidence).
- **Download size:** 24.6 MB raw / 16.0 MB brotli. The largest items are the Python runtime and
  the pdfminer wheel.
- **Cold start:** 3.4–5.9 s until Python is ready, and 11–18 s until the parse and migrations
  finish, on a desktop over loopback. With a 4× CPU throttle it took 74 s.
- **SQLite persists across reload and browser restart (IDBFS and OPFS):** proven. Clearing
  site data deletes it.
- **Alembic runs in the browser:** proven, through `app.storage.database.make_engine` and
  `migrations/env.py` unchanged. A real build should run it only when the stored revision is
  behind, which saves 1–3 s per load.
- **Surprise:** `cryptography` aborts the Pyodide runtime in Node, so a Node-based CI for
  Pyodide must stub it or use a browser. **Surprise:** pdfplumber's declared dependencies
  (Pillow ≥ 13, pypdfium2) do not resolve in Pyodide, so installs must skip dependency
  resolution and pin wheels by hash.

Reproduce: see `spikes/browser-local/README.md`. In short, from `spikes/browser-local`:
`npm install`, `node prepare.mjs`, `python reference.py` (backend environment),
`node node-parse.mjs`, `node crypto-probe.mjs`, `node browser-run.mjs`.

## 3. Storage

- **Quota.** Browsers set a per-origin quota from free disk space. Headless Chromium reported
  about 10.7 GB here. Finnicky's data (a database of a few MB plus PDFs of about 100–500 kB
  per bill) fits comfortably on every engine (inferred from the spike's 287 kB empty schema
  and typical bill sizes). Storing the original PDFs is the main growth.
- **Eviction and `persist()`.** Without persistent mode, best-effort storage can be evicted
  under storage pressure, least recently used first. `navigator.storage.persist()` asks for
  exemption. Chromium grants it by heuristics such as an installed app or site engagement
  (headless returned false). Firefox asks the user. Safari grants it by heuristics such as
  running as a Home Screen web app. The app must call it, show the result, and treat "not
  persisted" as "export now".
- **Mobile Safari.** Safari applies a 7-day cap to script-writable storage. If the site is
  not used in Safari for 7 days of browser use, its IndexedDB and OPFS data can be deleted.
  WebKit says Home Screen web apps keep their own day count that resets on use, and treats
  deletion there as a bug. Developers have reported losses anyway (WebKit bugs 232302 and
  237350). **For iOS, durability must be assumed weak.** The app must be installed to the
  Home Screen, and regular encrypted exports are mandatory, not optional. Not tested on a
  device.
- **Clearing site data** deletes everything. This was measured for both IDBFS and OPFS.
  Private or incognito windows lose everything when closed. The UI must say so.
- **Backup, export and import.** Export a consistent snapshot: close the engine, or use
  SQLite's backup API inside Pyodide, then add the archived PDFs and a manifest. Encrypt it
  with the **same format as `app.ops.backup`** (AES-256-GCM, PBKDF2-HMAC-SHA256 600k,
  manifest with hashes) and download it as a file. The same backup can then be restored on
  the server edition and back (inferred; `backup.py` was not run in Pyodide). Import goes
  through a file picker, with the same checks as the server restore. Remind the owner when
  the last export is older than N days.
- **Is encryption at rest in the browser meaningful?** **Only partly.** It protects against
  someone who copies the browser profile or disk while Finnicky is locked: a stolen laptop
  without full-disk encryption, another OS user, profile sync or backup tools, forensic
  copies. It does **not** protect against the main threats in this model, XSS or a malicious
  or compromised host. Their code runs in the origin after the owner unlocks and sees the
  plaintext. Full-disk encryption already covers most of the first case.
  - **Recommendation:** make it optional, and on by default only for the export file, which
    leaves the device.
  - **Mechanics if adopted:** derive a key from a passphrase (Argon2id via argon2-cffi in
    Pyodide, or PBKDF2 in WebCrypto) and decrypt the database whole into memory on unlock.
    Encrypt it on each flush, with a fresh nonce each time. SQLCipher is not available in
    Pyodide.

## 4. Security and privacy

- **Auth.** With no server, a login cannot be access control. There is nothing to protect
  except local data, and anyone with the unlocked device or code in the origin bypasses any
  UI gate. A "login" becomes an **unlock**. Concretely:
  - The passphrase derives the data key (if encryption at rest is adopted) and gates nothing
    else.
  - Idle lock clears the key and the decrypted database from memory.
  - There is no recovery: a forgotten passphrase loses the data unless an export exists.
  - Sessions, CSRF, login throttling and cookies (D05) all disappear because there is no
    request to forge. AGENTS.md: "Do not claim frontend route guards are access control."
    The unlock screen must be documented exactly that way.
- **XSS exposes everything,** including the parser runtime and the whole database. Needed:
  - A strict CSP header:
    - The **measured** policy above: `script-src 'self' 'wasm-unsafe-eval'`, `connect-src 'self'`.
    - No inline script and `require-trusted-types-for 'script'`.
    - `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'none'`, `object-src 'none'`.
    - `connect-src 'self'` also blocks fetch-based exfiltration to other origins.
      Navigation-based leaks remain possible.
  - React escaping only: no `dangerouslySetInnerHTML`, no Markdown or HTML rendering of
    merchant memos.
  - Merchant text from PDFs and OFX is attacker-influenced, so treat it as untrusted.
  - No third-party scripts, analytics, fonts or error reporting.
  - A locked dependency tree with `pnpm install --frozen-lockfile`, reviewed upgrades and
    `pnpm audit` in CI. Python wheels pinned by SHA-256, and the Pyodide distribution itself
    pinned and self-hosted.
- **Hosting supply chain.** Whoever controls what the origin serves can read everything:
  the hosting provider, its CDN, the DNS registrar, the GitHub or Cloudflare account, or the
  CI that deploys. Each visit, and each service-worker update, runs whatever code is served
  at that moment. This is the decisive difference from today's design, where code comes from
  the owner's own checkout. Mitigations, all partial:
  - Self-host everything on one origin: no public CDN at runtime. The spike already does.
  - Protect the deploy path: hardware-key 2FA, branch protection, deploy only from tagged
    commits, and record the hashes of the built files.
  - Use a service worker that serves a pinned, hash-checked bundle and shows "update
    available" for the owner to approve, instead of updating silently. The host can still
    replace `sw.js` itself, so this narrows the window but does not close it.
  - The strongest option: serve the static build from the owner's own machine (a local
    static server, or a packaged desktop shell). That brings back "a local process" but not
    a database server.
- **Subresource Integrity.** SRI protects subresources referenced from a trusted HTML page.
  It cannot protect the HTML entry document, so it does not defend against the host. Vite
  can emit SRI for its bundles. Pyodide packages are hash-checked by Pyodide's lock
  (measured). Wheels fetched by `micropip` are **not** checked, so a real build must verify
  their SHA-256 before installing, or bundle them into the Pyodide lock.
- **Offline and installable PWA.** This is desirable. A service worker caching the roughly
  16 MB runtime gives offline use and faster starts. Installing helps `persist()` grants and
  Safari's storage treatment. It also makes the update-approval flow above possible. Not
  tested.
- **Interaction with the AGENTS.md security rules:**
  - *Never commit real data or credentials; D20 bundle rules:* unchanged. The static site
    holds no data, and the D20 private test still runs natively.
  - *Workers never set `FINNICKY_PRIVATE_TESTS`*: unchanged.
  - *No real financial data in logs:* easier, because there is no server log. The app must
    still not send telemetry, and CSP `connect-src 'self'` enforces that.
  - *Backend authentication protects every financial endpoint and original-file download:*
    **no longer applicable**. There are no endpoints. This rule, D05 and D06 need an explicit
    owner amendment, not a quiet reinterpretation.
  - *The demo binds to loopback and is not exposed before auth:* a public static deploy is
    a public internet deployment, which `product-spec.md` lists as out of scope. It is safe
    only because the site holds no data. That reasoning must be recorded as a decision, with
    the supply-chain risk named.
  - *Synthetic fixtures visibly identified:* unchanged. A public demo must load only the
    synthetic fixtures until the owner opts into their own files.

## 5. What is lost

- **Multi-device access and sync.** Today any device on the private network sees the same
  data. Browser-local data lives in one browser profile on one device.
- **Folder scan** (`FINNICKY_INBOX`) disappears. It can be replaced by a multi-file picker
  and drag-and-drop. On Chromium desktop, the File System Access directory picker can re-scan
  a chosen folder after a permission prompt. Firefox and Safari do not support it (inferred).
- **Server-side backups** with `app.ops.backup` on the host. Backups become manual exports
  from the browser.
- **Startup cost** (16 MB, seconds of CPU) and phone performance.
- **Sync options without a server holding plaintext:**
  1. **Encrypted export file, manual (recommended first).** The owner exports from device A
     and imports on B: a full replacement, single writer. Carry it through their own cloud
     drive, a USB stick or a messenger.
  2. **Encrypted file in a synced folder.** File System Access writes the encrypted export to
     a Dropbox or Drive folder on desktop. Chromium only.
  3. **End-to-end encrypted blob store.** A minimal server or object store keeps only
     ciphertext plus a version number. Devices pull, decrypt, merge and push with optimistic
     concurrency. It needs a server, but never plaintext.
  4. **Real merge.** Imports are naturally idempotent (SHA-256 per source document, D19
    content dedup), so replaying source files on another device converges. Owner edits
     (merchant categories and treatments, card holders, review resolutions) would need
     last-writer-wins records with timestamps. That is feasible but a project of its own,
     and it risks silently losing manual edits, which AGENTS.md says to preserve.

  Recommendation: option 1 with a single designated primary device. Other devices only
  receive snapshots.

## 6. Hosting options

| Host | Custom headers (CSP) | Cost for one owner | Notes |
| --- | --- | --- | --- |
| Cloudflare Pages / Workers static assets | Yes (`_headers`) | Free tier | Brotli; account security becomes critical |
| Netlify | Yes (`_headers` / `netlify.toml`) | Free tier | Similar |
| GitHub Pages | **No** custom headers; CSP only via `<meta>`, which cannot set `frame-ancestors` | Free | Weakest CSP story |
| S3 + CloudFront (or similar) | Yes (response headers policy) | About $0–1/month at this traffic | More setup, more knobs |
| The owner's own Caddy (static only) | Yes | Existing machine | No database or Python process; strongest supply-chain position |

**Cost and operations (inferred).** Hosting is free or close to it. One owner downloads
16 MB on the first visit and almost nothing after that. Operations shrink in these ways:

- No process to run.
- No database migrations at deploy time; the browser runs them on load (measured).
- No TLS certificates for a private name.

Operations grow in these ways:

- Deploy-account security.
- Release pinning and the update-approval flow.
- Export reminders.
- Recovery documentation that now relies on the owner's discipline: the export file, its
  passphrase, and a second copy.

Upgrades must snapshot the database inside OPFS before migrating, so a failed migration can
roll back without needing an export.

## Effort estimate by milestone (option a; one engineer, inferred)

| Milestone | Content | Estimate |
| --- | --- | --- |
| M0 Decisions | Owner decisions below; amend AGENTS.md security rules, D05/D06, product-spec scope | 1–2 days |
| M1 Runtime and build | Pyodide in a Web Worker; self-hosted distribution; wheel pinning by hash; trim pdfminer CMaps; run pytest under Pyodide in CI (headless Chromium, because of the Node `cryptography` abort); version-parity check against `uv.lock` | 4–6 days |
| M2 Transport | Same Python services behind an in-worker dispatcher that mirrors the API routes and Pydantic schemas; frontend client switches transport (HTTP or worker) behind the generated types | 5–8 days |
| M3 Storage | OPFS persistence; flush after each commit; `journal_mode` choice (DELETE/TRUNCATE) for whole-file sync; source-PDF archive in OPFS; `persist()` request and storage status UI; migrate only when behind, with a pre-migration snapshot | 4–6 days |
| M4 Unlock and export | Unlock passphrase, optional encryption at rest, idle lock; encrypted export/import compatible with `app.ops.backup`; restore checks | 4–6 days |
| M5 Hardening and hosting | CSP and Trusted Types on the real UI, SRI, PWA with update approval, deploy pipeline, Safari/iOS and Firefox testing, low-end phone measurement | 5–8 days |
| M6 Parity sign-off | Full synthetic suites under Pyodide; Playwright end-to-end on the static build; owner runs the D20 private test natively and compares a browser import of the same files | 2–4 days |
| **Total** | | **about 25–40 working days (4–6 weeks + contingency)** |

Option (b) for comparison (inferred): parser and imports 15–20 days, finance, bank and
reporting 10–15 days, tests 10–15 days, storage and migrations 5 days, plus M4–M5. That is
about 10–14 weeks, plus real-layout revalidation, which only the owner can run.

## Open risks

1. **Version skew in Pyodide.** pydantic 2.12 vs 2.14, SQLAlchemy 2.0 vs 2.1, SQLite 3.39 vs
   3.50, cryptography 47 vs 51. The lock and the browser runtime can diverge silently.
   Mitigation: CI runs the full suite under Pyodide, and the Pyodide release is pinned.
2. **Whole-file flush durability.** Writes after the last flush are lost on tab close or
   crash. Long imports must flush per committed statement.
3. **iOS storage eviction** (7-day cap, reported Home Screen losses). Not tested on a device.
4. **Phone performance.** 74 s cold at 4× CPU throttle on a desktop. Real phones are not
   measured.
5. **Host compromise reads all data.** Only partly mitigable.
6. **`cryptography` aborts under Node.** It works in Chromium today, but this is a fragile
   native component. Without it, AES-encrypted PDFs cannot be parsed.
7. **Parity was shown on one synthetic PDF only.** Real layouts need the D20 comparison.
8. **Encrypted-export discipline.** Losing the passphrase or never exporting means losing
   the data.

## Decisions the owner would need to make

1. **Build a browser-local edition at all, or keep the local server only?** Recommendation:
   keep the server only, unless "no machine to run" is a real need.
2. If yes: **(a) Pyodide reusing the Python code** (recommended) or (b) a TypeScript port.
3. **Which browsers and devices are supported?** Desktop Chromium/Firefox only, or iOS
   Safari too, accepting weak durability and slow starts.
4. **Where it is hosted:** a public static host, accepting the host as a party that could
   read the data, or the owner's own machine.
5. **Encryption at rest in the browser:** off, optional, or mandatory. And the passphrase
   recovery policy (none, or a recovery export).
6. **The sync model:** a single primary device with encrypted snapshot files, or an E2E blob
   store later.
7. **Amendments to AGENTS.md security rules and decisions D05, D06, D11** (no backend auth,
   no folder scan, public static deploy). Also whether the server edition stays maintained
   alongside it (recommended, sharing one Python codebase).
8. **Keeping original PDFs in browser storage.** This preserves provenance and re-parsing,
   but grows storage. The alternative keeps only hashes and asks for the file again on
   re-parse.

## Sources consulted (not measured here)

- WebKit, "Updates to Storage Policy" (Safari 17 quotas, `persist()` heuristics): https://webkit.org/?p=14403
- Apple Developer Forums, Home Screen web app persistence beyond 7 days: https://developer.apple.com/forums/thread/710157
- WebKit bugs 232302 and 237350 (Home Screen app storage deleted after 7 days):
  https://bugs.webkit.org/show_bug.cgi?id=232302, https://bugs.webkit.org/show_bug.cgi?id=237350
- MDN, "Storage quotas and eviction criteria": https://developer.mozilla.org/docs/Web/API/Storage_API/Storage_quotas_and_eviction_criteria
- web.dev, "Persistent storage": https://web.dev/articles/persistent-storage
