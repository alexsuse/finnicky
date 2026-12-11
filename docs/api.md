# Backend/frontend contract

The authoritative implemented schema is `contracts/openapi.json`, generated from
FastAPI. `frontend/src/api/schema.d.ts` is generated from that artifact. Source-neutral
import schema is `contracts/bill-import.schema.json`.

## Implemented foundation v0.1
All financial responses are synthetic demo data only. No production auth exists yet.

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

## Planned v0.2 (not implemented; coordinator finalizes before assignment)
- POST /api/auth/login: password; session cookie and CSRF setup. 401 invalid credential,
  429 throttled. GET /api/auth/session: current owner/session and CSRF information.
  POST /api/auth/logout: invalidate server session and clear cookie.
- POST /api/import-runs: no arbitrary folder path; start configured-folder scan; return
  202 and run ID. GET /api/import-runs/{id}: file statuses, warnings, reconciliation.
- PATCH /api/transactions/{id}/category: category ID; save durable override; return row.
- PATCH /api/cards/{id}/cardholder: holder ID or null; explicit mapping, return card.
- GET /api/categories and GET /api/cardholders: filter/editor choices.
- GET /api/source-documents/{id}/download: authorized original, safe content disposition.

AUTH-01 must lock login/session/CSRF payloads before UI auth work. ING-02 must lock import
status payloads before import UI work. Do not generate pretend endpoints to imply these
are implemented. All these routes and existing financial reads will require backend auth;
health stays non-sensitive. Error messages must not disclose filesystem paths or PDF text.
