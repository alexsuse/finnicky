# Work plan and coordinator ledger

The foundation and first implementation batch are integrated. The remaining issues
were handled in order in the coordinator checkout.

| ID | Issue | Depends on | Owner/scope | State |
| --- | --- | --- | --- | --- |
| FND-01 | Spec, contracts, fixtures, runnable demo | — | Shared foundation | Verified on synthetic fixtures |
| AUTH-01 | Owner setup, sessions, CSRF, access enforcement | FND-01 | Auth/API | Verified locally |
| ING-01 | Itaú layout parser to BillImportDraft | FND-01 | Adapter | Verified on synthetic fixtures and 4 private sample bills |
| UI-01 | Monthly/history UX and responsive states | FND-01 | Monthly and history views | Integrated |
| ING-02 | Safe folder scanner, archive, import persistence | AUTH-01, ING-01 | Import service and migration | Integrated |
| DATA-01 | Categories, overrides, cardholder mapping | AUTH-01 | Finance API and storage | Integrated |
| UI-02 | Login/import review/editing flows | ING-02, DATA-01 | Browser views | Integrated |
| OPS-01 | Backup/restore, same-origin deployment | AUTH-01, ING-02 | Operations | Local restore verified; private HTTPS deployment pending |
| E2E-01 | Integrated security/financial acceptance | UI-02, OPS-01 | Coordinator | Synthetic browser acceptance |
| FND-02 | Merchant key, merchant rules schema, shared PDF import, contracts | E2E-01 | Coordinator | Integrated |
| CAT-02 | Merchant-wide categorization | FND-02 | Finance, import category assignment, monthly UI | Integrated; private sample verified |
| ING-03 | Choose bills to import (upload) | FND-02 | Import API/config, import UI | Integrated; private sample verified |
| FND-03 | Bank schema, OFX dispatch, synthetic OFX, contracts | ING-03, CAT-02 | Coordinator | Integrated |
| ING-04 | Itaú OFX import and card-payment matching | FND-03 | OFX adapter and bank persistence | Integrated |
| RPT-02 | Bank month, combined month, categorization API | FND-03 | Bank reporting and classification API | Integrated |
| UI-03 | Statement and combined month views, categorization flow | FND-03 | Browser views | Integrated |
| PER-01 | Period selection in Visão geral and Extrato (D23) | RPT-02, UI-03 | Coordinator | Integrated; private sample verified |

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

### FND-02
Coordinator-owned groundwork for CAT-02 and ING-03: `merchant_key` on transactions with a
frozen normalization (case, accents, whitespace), a `merchant_categories` table migrated
from existing per-transaction overrides (newest wins; conflicts counted, never logged with
data), `import_pdf_bytes` shared by folder scan and upload, and API contracts with stub
routes so generated types exist before workers start.

### CAT-02
Changing a transaction's category sets the rule for its merchant: every past and future
transaction with the same merchant key takes that category, refunds included. No
per-transaction exceptions. Import assigns the merchant rule, else the kind default.
Category rules are not manual edits that block adapter retries. Spending never changes
when a category changes. UI reports how many transactions a change affected.

### ING-03
Owner chooses PDFs in the browser; each is sent as raw `application/pdf` (filename in a
header, never the URL) and imported through `import_pdf_bytes` with the same limits,
deduplication and review rules as a folder scan. Bytes persist in the local immutable
archive. The inbox becomes optional; folder scan is offered only when configured.
Authenticated and CSRF-protected; serialized with scans.

### FND-03
Coordinator groundwork for checking-account statements: bank account, statement and
transaction tables, merchant treatment rules, content-based import dispatch (PDF bill or
OFX), archive keys for both formats, a synthetic OFX fixture with independent expected
totals, and API contracts with stub routes.

### ING-04
Parse Itaú OFX 1.02 (SGML, charset from the header) into integer centavos, preserving
raw dates and memo text. Bind the account by bank ID plus full account ID, never last
four digits. Deduplicate rows across overlapping files by counted content (D19, which
replaced the original FITID rule). Files with warnings create no rows.
Link a card-bill payment when exactly one debit equals a bill's amount due within five
days of its due date, in either import order; ambiguity is flagged, never guessed.

### RPT-02
Bank month detail by posting date; combined month = card spending (due month) + bank
expenses (posting month). Payments of card bills and transfers are never spending or
income. Categorization queue of merchants without a reviewed rule, card and bank, by
amount; merchant-wide classification (category and, for bank rows, treatment) with the
merchant key in the request body, never the URL.

### UI-03
Extrato view, combined month view (both with month navigation), and a categorization
flow that works through the merchant queue with progress. Import view accepts OFX.

## Handoff / evidence ledger

### PER-01 (2026-12-18)
- Study and prototype on PR #2 (`docs/period-selection-study.md`); implemented by the
  coordinator on the same branch: `app/finance/period.py`, GET /api/overview and
  GET /api/bank with `from_month`/`to_month`, `CombinedTransactionView.month`, the
  Mês | Período selector, period modes of Visão geral and Extrato, D23.
- Checks: backend pytest and ruff; private fixtures (now also checking that the imported
  range as one period equals the sum of its months; the synthetic baseline test now
  asserts its invariants); frontend typecheck, build and Playwright 3 specs
  (`period.spec.ts` new).
- Follow-ups: owner review of the D23 defaults; Extrato rows are not grouped by month in
  period mode (dates show the month).

### FND-03 / ING-04 / RPT-02 / UI-03 (2026-12-14)
- FND-03 `0383add` (coordinator): bank schema, migration 7b1d4f6a2c90, content dispatch,
  contracts with stub routes, synthetic OFX fixtures, D13-D16.
- ING-04 `63e69a6` (merge `8c2c136`): OFX 1.02 SGML/XML parser, FITID dedup, review on
  warnings or FITID conflicts, D15 matching in either import order, 17 tests.
- RPT-02 `86fe870` (merge `d2c93b5`): bank month, combined month, categorization queue
  and merchant classification, 15 tests against expected-bank.json.
- UI-03 `036c72e` (merge `ce71a4f`): Visão geral (landing), Extrato, Categorizar, OFX
  upload; e2e `bank.spec.ts`. Playwright now runs specs serially (bills, then bank)
  because they share one synthetic database.
- Coordinator checks after integration: backend 101 passed, ruff clean; frontend
  typecheck, build (no chunk warning) and Playwright 2 passed; contracts unchanged.
- Follow-ups: review UI for `ambiguous_card_payment` rows and manual link/unlink;
  review/accept flow for needs_review OFX files; contract gaps noted by workers
  (per-source category split, card label on paid bills, no-account OFX review record).
- Private validation (owner's Itaú OFX + 4 bills, throwaway DB, counts/booleans only):
  OFX accepted with no warnings, 265 rows over 4 months, re-upload is a duplicate;
  imported before the bills, 3 bill payments were linked from the bill side with no
  ambiguous rows; every month's bank net and categories add up, combined spending =
  card + bank expense, paid amounts equal amounts due. Queue: 463 pending merchants
  (179 bank-only, 284 card-only); a merchant-wide transfer changed all its bank rows.
- D17 (investment movements default to transfer): synthetic expectations recalculated
  by hand; backend 112 passed, Playwright 2 passed. Private OFX: the 38 investment rows
  (applications, redemptions, yields) are transfers, 3 bill payments still linked.
- D18 (similar merchants proposed, never merged): backend 141 passed, Playwright 2 passed.
  Private leave-one-out on the owner's 437 reviewed merchants: where a suggestion exists
  it matched the owner's category 239 of 244 times; the 5 differences are PIX to the same
  person the owner deliberately split. No pair of similar merchants outside those people
  had conflicting owner categories once fuzzy matching required a "-CT" cut or a
  contained name.
- D20 private fixture bundle `224d179`: the owner's Itaú OFX and 4 bills (one
  non-bill PDF excluded at the owner's request) packed with a baseline; all 5 accepted with
  no warnings, each bill's baseline amount due equals its printed total. Run with
  `FINNICKY_PRIVATE_TESTS=1 python -m pytest tests/test_private_fixtures.py`: 6 passed;
  without the opt-in it skips. Image-only PDFs (scans, "Print to PDF" images) now fail
  with `no_text_layer` instead of a generic `parse_error`; checked on the excluded file.
- Foundation `528f637`; first integrated batch and contract sync `e896c53`.
- Login UI `6608d87`, encrypted backup/restore `9cd478e`, review fixes
  `4e781ba` and `147d646`.
- Remaining integration starts at `147d646`. The import and finance migration
  extends the existing schema without replacing the demo tables. Different PDFs
  for the same account and due date require review. Cards without a stable
  printed identifier are statement scoped, with explicit holder mapping.
- Follow-up validation uses privately held sample PDFs and a configured private
  HTTPS proxy. No private data or deployment is part of synthetic acceptance.
- Integrated checks passed: `python -m uv run python -m pytest -q` (30 tests) and
  `python -m uv run ruff check .` from `backend`; `pnpm typecheck`, `pnpm build`,
  and `pnpm exec playwright test` (1 browser test) from `frontend`. Regenerated
  the Python API artifacts with `scripts/export_contracts.py` and the frontend types
  with `pnpm generate:api`. Vite reported a large bundle warning, and Starlette
  emitted a TestClient dependency deprecation warning.
- Itaú v2 hardening `fd1a0e9` (parser signs/IOF/conversion rates, once-per-version
  retries with `retry_adapter_version`, per-file persist errors) after an independent
  review of the uncommitted retry work; frontend route views lazy-loaded (`128ee68`)
  so the build no longer warns about chunk size. Integrated checks: 36 backend tests
  and ruff pass; `pnpm typecheck`, `pnpm build`, and 1 Playwright test pass. The
  test client now uses `httpx2`, which removed the Starlette deprecation warning.
  `.gitattributes` marks PDFs binary so Windows autocrlf cannot corrupt fixtures.
  Still open: OPS-01 private HTTPS deployment.
- ING-01 private validation (2026-12-12): 4 privately held Itaú bills (6 pages, 4 cards
  each) parsed with no warnings, reconciled to the printed totals and per-card domestic
  subtotals, imported as accepted into a throwaway database (deleted afterwards), and
  rescanned as duplicates. Monthly reports matched printed current charges and amount due,
  with category and card breakdowns summing to spending. Fixes found: unlabelled
  "<place> <amount> <CUR> <US$>" original-amount lines, glued "DólardeconversãoR$" labels,
  and conversion rates on IOF reversals (synthetic regression tests added). Only counts and
  booleans were inspected; no private values are recorded. The printed US$ column and
  purchase place are not stored (no contract field).
- FND-02 `cee247a`; CAT-02 `414ebbd` and ING-03 `d6f5809` from parallel workers (both
  stopped by a network error before handoff; the coordinator reviewed, verified and
  committed the ING-03 work). Legacy `category_overrides` dropped by migration
  `5a8c2e7f1b34`. Integrated checks: 64 backend tests and ruff; `pnpm typecheck`,
  `pnpm build`, and the Playwright flow, now importing by upload.
- Private validation (2026-12-14), throwaway database deleted afterwards, counts and
  booleans only: 4 real bills uploaded through the API as accepted, re-uploads reported
  as duplicates, downloaded originals byte-identical. 23 merchants recur across bills; a
  category change reached every row of its merchant, spending and amount due stayed the
  same, breakdowns summed to spending, and a later bill took the merchant rule on import.
