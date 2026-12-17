# Data model and database design

IDs are opaque strings (UUIDs in production; stable descriptive IDs in fixtures).
Amounts are signed integer centavos in BRL. Dates are ISO dates; month keys YYYY-MM.
All foreign keys are enforced. Deletion/replacement requires an explicit import policy.

| Entity | Key fields and relationships | Constraints |
| --- | --- | --- |
| Account | id, institution, label | One credit-card account can have many cards/statements |
| Cardholder | id, display_name | User-managed identity; names are not unique keys |
| Card | id, account_id, source_key, last4, holder_id nullable | Unique account + source_key; last4 alone is not identity |
| Category | id, name | Stable IDs; built-in unassigned category |
| Statement | id, account_id, source_key, due_date, month, amount_due, previous_balance, payments, adjustments, status | Unique account + source_key; month follows due date; amounts in centavos |
| Transaction | id, statement_id, card_id nullable, source_row_key, raw_date, purchase_date nullable, description, merchant_key, amount, kind, category_id, installment_current/total nullable, source_page | Unique statement + source_row_key; preserve identical legitimate purchases |
| ImportRun (planned) | id, started/finished timestamps, status | Serial scanner execution; interrupted runs detectable |
| SourceDocument | id, run_id, sha256, archive_key, adapter_version (produced the stored draft), retry_adapter_version nullable (newest adapter that re-parsed without replacing it), status, warnings, statement_id nullable | Unique SHA-256; immutable source; no user-supplied archive path |
| MerchantCategory | merchant_key, category_id, updated_at | One category per merchant key; applied to every matching transaction, past and future |
| Session (planned) | token_hash, expires_at, revoked_at | Never store raw session tokens |
| OwnerCredential (planned) | singleton id, password_hash | No plaintext password |

The foundation migration creates Account, Cardholder, Card, Category, Statement, and
Transaction only. Planned tables require coordinator-owned migrations during their issues.
Source row keys and source statement keys are synthetic in the demo, not a production
deduplication algorithm.

## Financial constraints
Transaction kinds: purchase, fee, iof (nonnegative), refund (nonpositive).
Payments and balances live in the statement summary, not the spending table.
Installment fields are both null or satisfy 1 <= current <= total.
Statement state: accepted or needs_review. Failed parsing need not create a statement.
Indexes cover statement month/status and transaction statement/card/category.

Statement reconciliation:

`amount_due = previous_balance - payments + current_spending + adjustments`

`current_spending = sum(purchase, fee, iof, signed refund amounts)`

Adjustments must have source explanations in the real importer. They must never be
an automatically invented balancing amount. The fixture uses a carried balance and
payment that cancel. Real importer also reconciles printed card/section subtotals;
domestic subtotals must not be mistaken for totals including international spending.

## Checking accounts (FND-03)
- `bank_accounts`: institution, bank ID and full account ID (unique together); only the
  last four digits are displayed. Never matched by last four alone.
- `bank_statements`: one per imported OFX file (unique source document), raw and parsed
  period, ledger balance and date, status accepted or needs_review, new and duplicate
  row counts.
- `bank_transactions`: deduplicated by content per account (D19): (posting date, signed amount, memo ignoring case, accents and spacing), counted so identical rows on one day stay separate; FITID kept as provenance, not unique; raw posted text and parsed date, `month`
  = posting month; signed integer centavos (debits negative); memo, `merchant_key`,
  category, `treatment` in (expense, income, transfer, card_payment), optional link to
  the paid card `statements` row, optional review reason. A card payment must be a debit.
- `merchant_treatments`: owner treatment (expense, income, transfer) per merchant key.
- Month totals: expense = -sum(expense rows), income = sum(income rows); transfers and
  card payments are excluded from both. Only rows of accepted statements count.

## Identity and dates
The real adapter needs explicit account binding and statement identity (account, due
date, and available printed identifiers), not just filename/date. Replacement cards can
reuse last-four digits. Cardholder aliases require confirmation. Foreign-currency fields
and card subtotal provenance exist in the draft contract and will receive persistence
support during ING-02; do not discard them at import.

Keep raw dd/mm dates even when a full date is unknown. For installments, do not assign
a year simply because the bill is current. Due date determines monthly reporting.
