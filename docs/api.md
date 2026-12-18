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
| GET /api/months?from_month=YYYY-MM&to_month=YYYY-MM&category_id= | Inclusive history; max 120 months; defaults fixture range; missing month total is null; optional category series |
| GET /api/months/range | First and last month with an accepted bill or bank statement (null when none) and `max_months` (120) |
| GET /api/months/{month} | Detail with optional cardholder_id, category_id and card_id filters. Returns 404 if no accepted statement. |

History returns currency, month points, statement counts and category, card and
cardholder breakdowns. Those original fields (`status`, `spending_centavos`,
`statement_count`, `categories`, `cardholders`, `cards`) describe card bills by due month
only. Each point also carries checking-account rows by posting month (D13):
`bank_status`, `bank_expense_centavos` and `bank_income_centavos`, null when no accepted
statement covers the month. The combined fields use the definitions of
GET /api/overview/{month}, so a month's history equals its overview:
`combined_spending_centavos` (card spending + bank expenses), `income_centavos` (bank
income), `net_centavos` (income - combined spending) and `combined_categories`.
`combined_status` is `complete` (bill and statement), `partial` (one source; the other
counts as nothing, as in the overview, so income is 0 for a bill-only month) or `missing`
(neither; combined amounts are null and categories empty). Transfers and card payments
are neither spending nor income (D14).
With `category_id`, the response echoes `category_id` and `category` (its name) and each
point adds `category_card_centavos` (that category's card spending by due month; null
without an accepted bill), `category_bank_centavos` (its bank expenses by posting month;
null without a covering statement) and `category_spending_centavos` (their sum, the
missing source counting as nothing; null only when both are missing). They come from the
same unfiltered month reports, so a month's category amounts add up to
`combined_spending_centavos`. Without `category_id` these fields are null. An unknown
category is 422.
GET /api/months/range returns `first_month` and `last_month`: the earliest and latest
month with an accepted card bill (due month) or an accepted bank statement (every month of
its period and the posting month of its rows), null when nothing is accepted; bills and
statements under review do not count. Months between them may still be missing.
`max_months` is the history's range limit; a client wanting the whole window asks for the
latest `max_months` months when it is longer. Card totals use the stored card ID. A printed label can appear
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
- Uploads also accept one OFX statement as `application/x-ofx` (FND-03). The importer is
  chosen from the file's content, not its media type or name; folder scans include
  `.ofx` files. `ImportFile` adds `document_kind` (`card_bill` or `bank_statement`) and
  `report_months` (every month the file contributes rows to). Original downloads keep the
  file's own format.
- GET /api/bank/months/{month} (RPT-02): checking-account rows posted in the month, with
  income, expense, transfer and card-payment totals (positive centavos), net = income -
  expense, expense categories, and covering statements. Optional `category_id` and
  `treatment` filters. 404 when no accepted statement covers the month.
- GET /api/overview/{month} (RPT-02): combined month. Card spending by due month plus
  bank expenses by posting month, bank income, net, merged categories, bills paid this
  month, and the count of unreviewed merchants. 404 when neither source covers the month.
  `transactions` interleaves the card rows of the bill due that month with the bank rows
  posted that month, by date (purchase date or posting date); card rows without a known
  purchase date come last, raw date preserved. Amounts are signed from the owner's side
  (negative = money out) and `effect` is spending, income or excluded (transfers and the
  bank debit that pays a bill), so spending rows sum to -spending and income rows to income.
  Each row carries `month`, its reporting month (the bill's due month or the posting month).
- GET /api/overview?from_month=YYYY-MM&to_month=YYYY-MM (PER-01, D23): the combined month
  over an inclusive range of months (`CombinedPeriod`). Totals and categories are the sums
  over the months that have each source, so a one-month period equals
  GET /api/overview/{month}. `months` gives each month's status (complete, partial,
  missing), card spending, bank expense and income (null when missing) and bank coverage
  (full, partial, missing); `missing_card_months`, `missing_bank_months` and
  `partial_bank_months` list the gaps, which are never counted as zero. `bills` lists the
  bills due in the period with their amount due (never summed: carried balances repeat)
  and linked payment; `payments` lists card payments posted in the period, whose bill may
  be due outside it (`bill_in_period`). `unreviewed_merchants` counts distinct merchants.
  `transactions` is each month's timeline in month order; for more than 12 months it is
  null and `transactions_omitted` is true. 400 for a reversed range or one over 120
  months; 404 when every month is missing.
- GET /api/bank?from_month=YYYY-MM&to_month=YYYY-MM (PER-01, D23): checking-account rows
  posted in an inclusive range (`BankPeriod`), built from the month reports: per-month
  coverage and totals (null when no statement covers the month), `missing_months`,
  `partial_months`, the covering statements, summed totals and categories, and the rows of
  every month in order. `category_id` and `treatment` narrow the rows only. 400 as above;
  404 when no month has a statement.
- GET /api/categorization/merchants?status=pending|all&limit=N (RPT-02): merchants across
  card and bank rows ordered by total absolute amount, each with sources, count, current
  category, bank treatment, and whether an owner rule exists.
- POST /api/merchant-classifications (RPT-02): `{merchant_key, category_id?, treatment?}`
  in the body (never the URL). CSRF-protected. Sets the merchant's category and/or bank
  treatment for every past and future row; returns affected card and bank row counts.
  Card-payment rows keep their treatment; `card_payment` cannot be set by the owner.
- POST /api/merchant-transactions: `{merchant_key, limit?}` in the body (read-only; POST
  keeps the key out of URLs and logs; CSRF-protected). Every card and bank row the
  merchant's classification would reach, newest first, with date (or raw date and bill
  month), source and final digits, amount, current category and treatment, installment,
  and whether its bill or statement is still under review. `total_count` counts all rows.
  404 when the key has no rows.
- POST /api/merchant-similar (D18): `{merchant_key, limit?}` in the body (read-only,
  CSRF-protected). Merchants whose descriptions look like variants of this one, most
  similar first, each a `MerchantSummary` plus `score` (1 same core name, 0.95 one name
  inside the other, else fuzzy) and `preselected` (exact or contained, still pending).
  `suggestion`: the category, and bank treatment when both have checking-account rows,
  of the most similar merchant the owner reviewed, with that merchant's description.
- POST /api/merchant-classifications also takes `also_merchant_keys`: merchants the
  owner confirmed as similar get the same category in the same transaction; a treatment
  reaches only those with checking-account rows. `merchants_updated` counts them all.
  An unknown key fails the whole request.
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
  Category names are trimmed and collapsed; a name equal to an existing category when
  case, accents and spacing are ignored returns 409.
- GET /api/source-documents/{id}/download: authorized original, safe content disposition.
- GET /api/source-documents/review: archived statements that require review.

Financial mutations require a valid session and CSRF token. Health remains public.
Error messages do not include filesystem paths or raw PDF rows.
