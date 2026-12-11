# Work plan and coordinator ledger

Foundation changes are local until explicitly recorded with a commit. No workers have
been launched. Implementation starts after foundation review/integration.

| ID | Issue | Depends on | Owner/scope | State |
| --- | --- | --- | --- | --- |
| FND-01 | Spec, contracts, fixtures, runnable demo | — | Coordinator/shared foundation | In progress |
| AUTH-01 | Owner setup, sessions, CSRF, access enforcement | FND-01 | Security worker; auth/API + coordinated migration | Blocked: foundation |
| ING-01 | Itaú layout parser to BillImportDraft | FND-01 | Ingestion worker; imports/adapters + synthetic PDF tests | Blocked: foundation |
| UI-01 | Monthly/history UX and responsive states | FND-01 | UI worker; frontend/features/components | Blocked: foundation |
| ING-02 | Safe folder scanner, archive, import persistence | AUTH-01, ING-01 | Ingestion worker + coordinator schema | Blocked: prerequisites |
| DATA-01 | Categories, overrides, cardholder mapping | AUTH-01 | Data worker; finance/storage + coordinated API | Blocked: prerequisites |
| UI-02 | Login/import review/editing flows | ING-02, DATA-01 | UI worker | Blocked: prerequisites |
| OPS-01 | Backup/restore, same-origin deployment | AUTH-01, ING-02 | Operations worker | Blocked: prerequisites |
| E2E-01 | Integrated security/financial acceptance | UI-02, OPS-01 | Coordinator + focused independent review | Blocked: prerequisites |

## Issue acceptance and bounded runs

### FND-01
Deliver all planning documents, schema/migration, typed draft/API contracts, independent
synthetic expected totals, generated synthetic PDF fixture, monthly/history demo, and
repeatable setup. Verify migration/seed/reseed, missing months, filters, signed refunds,
history/detail consistency, API schema regeneration, frontend typecheck/build.

### AUTH-01
Run A: credential setup + hashed sessions + expiry/revocation. Run B: API dependency,
CSRF/origin/host defense + rate limiting + adversarial access tests. All financial reads
and future write/download routes deny unauthenticated access. No credential/token logging.
Settle session contract with coordinator before UI implementation. No public deployment.

### ING-01
Run A: column reading and card context across pages. Run B: installments, international
rows, IOF, and exclusion sections. Run C: malformed/unsupported layouts and reconciliation
warnings. All runs use synthetic PDFs and expected drafts; no DB/API changes. Generated
fixture is a layout exercise, not proof of compatibility with all real Itaú variants.
Coordinator validates privately against the supplied sample before closing the issue.

### UI-01
Run A: monthly table, filters, readable amounts/dates. Run B: history charts, missing-month
states, navigation, narrow-screen/accessibility checks. Reuse generated API types.
Show amount due separately from filtered spending. Do not implement financial calculations.

### ING-02
Run A: input limits, confined inbox scan, immutable archive, content-hash deduplication.
Run B: atomic persistence, card/statement identity, review queue, unknown rows, revised-bill
handling. Preserve legitimate identical rows and overrides. Reruns/crashes must not create
partial accepted statements. Add draft provenance/currency fields to storage without loss.

### DATA-01
Run A: category override API and persistence. Run B: explicit cardholder mapping and
filter catalogs. Verify edits survive reimport; reassignment updates historical reporting
consistently with documented semantics. Update contract before handing off UI work.

### UI-02
Run A: login/logout/expired-session flows. Run B: scan statuses and review explanations.
Run C: category and cardholder editing. Verify errors, pending actions, and cache refresh.

### OPS-01
Run A: consistent database + source backup and encrypted archive. Run B: restore to a
clean location and prove totals/files survive. Run C: documented private-network HTTPS,
production cookie configuration, startup and upgrade procedure. No public exposure.

### E2E-01
Use Playwright for login -> import -> monthly -> edit -> history -> logout. Backend
tests verify unauthenticated downloads/reads/writes fail, duplicate scans are harmless,
and malformed PDFs cannot become accepted data. Independent review focuses on auth and
financial invariants. Fix findings and record final integrated check results.

## Handoff / evidence ledger
FND-01: base `9777ee5`; coordinator; checks pending. No delegated runs or PRs yet.
Track subsequent issue base/head, worker link, review, commands/results, and limitations here.
