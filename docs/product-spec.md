# MVP product specification

Status: coordinator baseline, 2026-12-11. Working decisions are recorded in
`decisions.md`; changes must update contracts, fixtures, and acceptance criteria.

## Outcome
One owner imports Itaú credit-card PDF bills and Itaú checking-account OFX statements
(by upload or from a folder on the server) and uses a browser to understand spending for
a selected month and across months: per card bill, per checking account, and combined.
The interface uses Brazilian currency/date conventions and works on narrow screens.

## Monthly semantics
- A statement belongs to the calendar month of its due date. Store the actual
  due date and any printed period separately. Never derive the month from the filename.
- Report spending as purchases + fees + IOF - refunds, in integer BRL centavos.
- Show statement amount due separately. It can differ from spending because of
  prior balances, payments, and other statement adjustments.
- Installments contribute only the amount charged on this bill. Future commitments
  are preserved as separate source information, not counted in monthly spending.
- International spending uses the billed BRL amount. Retain original currency and
  printed conversion information for provenance; do not recompute settled BRL values.
- Incomplete/ambiguous imports are visible in the import queue, excluded from reports.
- A missing month is missing, not zero. Multiple accepted statements in a month are
  aggregated, with source statements available in detail.

## Monthly detail
The credit-card bill view ("Cartão de crédito") is one view for every card and for a
single card. Show monthly spending, statement amounts due, category and card breakdowns,
and transactions (printed purchase date, merchant, signed amount, category, card,
cardholder, installment notation). Filter by category and cardholder. Label filtered
spending distinctly from the unfiltered statement amount due. Support category edits
and explicit card-to-person assignment; unknown assignments remain visible. Show the
titular as text on transactions and edit the assignment once, with a card selected.
A category change applies to the merchant: every past and future transaction from the
same merchant takes that category, and the UI says how many transactions changed.
Selecting a card (in the card filter or the card breakdown) shows that card's spending,
categories and transactions in the same view; "Todos os cartões" returns to the whole bill.

Acceptance: totals agree with fixture expectations; refunds reduce spending; IOF
appears separately; changing category moves a transaction between breakdowns without
changing spending. Filters affect transaction rows and spending breakdowns consistently.

## Monthly history
Choose an inclusive month range and see, per month, card spending (due month), checking-
account expenses (posting month), combined spending, income and net, with combined
category and card breakdowns. The combined values use the combined month's definitions,
so a month's history equals its Visão geral. Open any month's card detail, statement or
overview. A month without an accepted bill or covering statement shows that source as
missing (null, labelled, a gap in the chart), never as zero; a month with only one source
is marked partial, and a month with neither is missing.
The default view is combined (card bills and checking account together); "Só cartões" and
"Só conta" show one source. The default window runs from the first to the last month with
any accepted card bill or bank statement (the latest 120 months when there are more);
months without data inside it still show as missing. "Todo o período" returns to that
window after the owner picks other months. A category choice shows that category's
monthly spending across the window: card spending by due month (purchases, fees and IOF
minus refunds) plus account expenses by posting month, per source and combined; "Todas as
categorias" is the default.
Acceptance: history totals match unfiltered detail and the combined month, and never
hide gaps as zeroes; a month's category amounts add up to its spending.

## Checking accounts and the combined month (D13-D16)
- Checking-account rows come from Itaú OFX statements and report in the calendar month
  of their posting date. Card bills keep the due month.
- Each bank row has a treatment: expense, income, transfer or card payment. A debit that
  pays a card bill (unique exact amount due within five days of the due date) is a card
  payment. Card payments and transfers are neither spending nor income, because card
  purchases already count through the bill.
- Default treatment: investment movements (applications, redemptions, yields) are
  transfers (D17); other debits are expenses and credits income. The owner reclassifies
  a merchant (category and treatment) once and it applies to every row of that merchant.
- Combined month: spending = card spending (due month) + bank expenses (posting month);
  income = bank income; net = income - spending. It shows which bills were paid that
  month and how many merchants still need review.
- The combined month lists one timeline: the purchases of the bill due that month (by
  purchase date, often the previous month) interleaved with the account rows posted that
  month. Transfers and the bill payment are shown but marked as not counting, so the
  bill is never counted twice; installments without a printed year are listed last.
- Visão geral leads with the spending, income and net tiles, then the month's
  composition and bills paid, and the timeline. Its category breakdown is a disclosure,
  collapsed by default.
- Periods (D23): Visão geral and Extrato switch between one month and a period of months
  (Mês | Período), chosen with De/Até or a preset (last 3, 6 or 12 months, this year,
  last year) counted back from the latest month with data; ‹ › move by the period's
  length. A period is the union of its months. Missing months are listed with a
  "Período incompleto" warning, never counted as zero, and partly covered statement months
  are marked. Bills appear as two lists: bills due in the period and card payments posted
  in it. The timeline is grouped by month (omitted beyond 12 months). Cartão de crédito
  stays one bill month: in period mode it shows the period's last month, with a note.
  History keeps its own range.
- Overlapping statements never duplicate rows (D19). Itaú FITIDs are the posting date
  plus a sequence in file order, so they change between exports; a row is instead the same
  row when its account, posting date, signed amount and memo match. Occurrences are
  counted: two identical purchases on one day stay two rows, and a later export showing a
  third adds only that one.
- Categorization flow: a queue of merchants without an owner rule, card and bank
  together, ordered by total amount, with progress. The owner can create a category
  inline; it is selected at once, and an existing name is reused instead of duplicated.
  Each merchant shows a preview of the rows the choice will change, with their dates.
  Similar merchants (the same place printed differently, its refunds, PIX to the same
  printed name) are listed with checkboxes so one choice can cover them; a pending
  merchant is pre-filled with the category of its most similar reviewed merchant (D18).

## Import workflow
Owner chooses PDF files in the browser, or, when a backend folder is configured, selects
Scan folder; then reviews file-level results. Uploads send file bytes only: the browser
cannot submit server paths. Uploaded bills are kept in the local private archive. Process sequentially. Provide accepted, needs-review, failed, and duplicate
outcomes. Identify unsupported layouts and unparsed candidate rows. Original files remain
in private storage. No automatic publication of partially parsed bills.

Exact duplicate files do not create records twice. A different file for an existing
statement enters a replacement/review flow; MVP may reject it with a clear explanation
rather than automatically merging it. Equal merchant/date/amount rows within a bill
must not be collapsed. Manual categorization must survive harmless reimports.

## Authentication and operations
One owner password; no registration. Backend sessions, logout, expiry, CSRF defense,
and login rate limiting. Local disk database and original-file archive. Encrypted
backup and documented restoration. Cross-device access requires private networking
and HTTPS. Frontend supports unauthenticated, loading, empty, failure, and review states.

## Out of scope
Bank accounts, Open Finance connectors, OCR, LLM parsing, budgets, forecasting,
automatic merchant enrichment, multi-user authorization, automatic scheduled scans,
public internet deployment, and automated resolution of revised bills.

## Foundation versus finished MVP
The foundation implements a synthetic-only read path, executable schemas, a database
migration, fixtures, and two browser views. It does not claim to implement authentication,
PDF parsing, scanning, correction controls, or production deployment. Those are tracked
issues with explicit gates before real data is allowed.
