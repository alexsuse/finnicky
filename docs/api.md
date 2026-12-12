# Backend/frontend contract

The authoritative implemented schema is `contracts/openapi.json`, generated from
FastAPI. `frontend/src/api/schema.d.ts` is generated from that artifact. Source-neutral
import schema is `contracts/bill-import.schema.json`.

## Reporting

Financial endpoints require a backend owner session. The default setup uses the
synthetic demo database. Import mode takes its database, inbox, archive and account
binding from server configuration.

| Method and path | Behavior |
| --- | --- |
| GET /api/health | Process health and demo marker; not database readiness |
| GET /api/months?from_month=YYYY-MM&to_month=YYYY-MM | Inclusive history; max 120 months; defaults fixture range; missing month total is null |
| GET /api/months/{month} | Detail with optional cardholder_id, category_id and card_id filters. Returns 404 if no accepted statement. |

History returns currency, month points, statement counts and category, card and
cardholder breakdowns. Card totals use the stored card ID. A printed label can appear
without a confirmed cardholder identity. Account-level transactions use a separate row.
Detail returns all-statement amount due, filtered spending, whether filters are applied,
breakdowns and transactions. Null cardholder IDs mean unassigned; the filter value
`unassigned` selects those rows. Amounts are centavos. Empty filtered detail is 200 with
zero spending and empty rows, not 404. Invalid input is 422. Reversed/excessive ranges
are 400. Errors use `{error:{code,message,details}}`.
`card_id=unassigned` selects account-level rows. The main titular menu filters
unconfirmed printed names by the corresponding card ID.

## Authentication, imports, and editing
- POST /api/auth/login: password; session cookie and CSRF setup. 401 invalid credential,
  429 throttled. GET /api/auth/session: current owner/session and CSRF information.
  POST /api/auth/logout: invalidate server session and clear cookie.
- POST /api/import-runs: start a scan of the configured folder and return 202 with a run
  ID. GET /api/import-runs/{id}: run status, file statuses, warnings, original document
  IDs, and report months for accepted statements.
  When the parser version changes, the scanner retries the same archived bytes for
  failed or flagged files still in the inbox, once per parser version. A successful
  retry can resolve an untouched draft; a retried file that now matches another
  statement becomes a duplicate for review. Accepted statements and drafts with manual
  edits (cardholder or virtual labels) are preserved. Merchant categories are not draft
  edits: they apply again after a retry. A file that fails to save is reported as failed
  without stopping the rest of the scan.
- GET /api/import-config: `folder_scan` (an inbox is configured), `upload` (uploads are
  available), and the per-file byte and page limits.
- POST /api/import-uploads (ING-03): one PDF as the raw `application/pdf` body, with the
  display filename percent-encoded in the `X-Upload-Filename` header (never in the URL,
  never used as a path). CSRF-protected. Runs the same validation, deduplication,
  archive and review rules as a folder scan and returns the completed `ImportResult`
  for a one-file run. 409 while another import is running; 413 over the size limit.
  Uploaded bytes persist in the local archive.
- PATCH /api/transactions/{id}/category: category ID. Sets the category for the
  transaction's merchant: every past and future transaction with the same `merchant_key`
  takes it (CAT-02). Returns `{transaction, merchant_key, category_id,
  affected_transactions}`. Transactions expose `merchant_key`: the description ignoring
  case, accents and extra whitespace.
- PATCH /api/cards/{id}/cardholder: holder ID or null; set `is_virtual: true` with a
  null holder to explicitly label a virtual card. Returns the updated card.
  Alternatively, send `printed_holder_card_id` with a null holder to explicitly
  register the printed name from that same-account card and assign the new identity.
- GET /api/categories and GET /api/cardholders: filter/editor choices.
- POST /api/categories and POST /api/cardholders: create a catalog entry with a name.
- GET /api/source-documents/{id}/download: authorized original, safe content disposition.
- GET /api/source-documents/review: archived statements that require review.

Financial mutations require a valid session and CSRF token. Health remains public.
Error messages do not include filesystem paths or raw PDF rows.
