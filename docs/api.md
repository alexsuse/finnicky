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
| GET /api/months/{month} | Detail; optional cardholder_id and category_id filters; 404 if no accepted statement |

History returns currency, month points, statement counts and category/cardholder breakdowns.
Detail returns all-statement amount due, filtered spending, whether filters are applied,
breakdowns and transactions. Null cardholder IDs mean unassigned; the filter value
`unassigned` selects those rows. Amounts are centavos. Empty filtered detail is 200 with
zero spending and empty rows, not 404. Invalid input is 422. Reversed/excessive ranges
are 400. Errors use `{error:{code,message,details}}`.

## Authentication, imports, and editing
- POST /api/auth/login: password; session cookie and CSRF setup. 401 invalid credential,
  429 throttled. GET /api/auth/session: current owner/session and CSRF information.
  POST /api/auth/logout: invalidate server session and clear cookie.
- POST /api/import-runs: start a scan of the configured folder and return 202 with a run
  ID. GET /api/import-runs/{id}: run status, file statuses, warnings, original document
  IDs, and report months for accepted statements.
- PATCH /api/transactions/{id}/category: category ID; save durable override; return row.
- PATCH /api/cards/{id}/cardholder: holder ID or null; explicit mapping, return card.
- GET /api/categories and GET /api/cardholders: filter/editor choices.
- POST /api/categories and POST /api/cardholders: create a catalog entry with a name.
- GET /api/source-documents/{id}/download: authorized original, safe content disposition.
- GET /api/source-documents/review: archived statements that require review.

Financial mutations require a valid session and CSRF token. Health remains public.
Error messages do not include filesystem paths or raw PDF rows.
