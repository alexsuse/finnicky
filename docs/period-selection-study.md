# Study: selecting a period instead of a single month

Status: implemented 2026-12-18 as PER-01 (D23), with the defaults recommended below.
The prototype became `backend/app/finance/period.py`, wired to GET /api/overview and
GET /api/bank; its tests are `backend/tests/test_period.py` and the benchmark
`backend/tests/bench_period.py` (not collected by pytest). The rest of this document is
the study as written; see `docs/api.md` for the contract.

Question: can the month selector that drives Visão geral, Mês em detalhe / Cartões and
Extrato select a period (a range such as 2026-09..2026-12, or presets such as the last 3
months or this year) instead of one month?

## Recommendation

Yes, for Visão geral and Extrato, as a new period endpoint next to the unchanged month
endpoints, with single month as the default. Keep Mês em detalhe and Cartões single-month
for now.

1. **Semantics.** A period is the union of its months for every row-based figure: spending,
   income, net, categories and the timeline. Each counted row has exactly one reporting
   month: a card row the due month of its bill (D01), a bank row its posting month (D13). So
   no row is counted twice and none falls into a gap between months. Five things do not add
   up month by month, and the period report must treat them on their own terms: amounts due
   (never summed), the unreviewed-merchant count (a set union), month status (a per-month
   list), bills paid (two lists that differ at the edges of the period) and bank coverage
   (full or partial months).
2. **API.** Add `GET /api/overview?from_month=YYYY-MM&to_month=YYYY-MM` returning a new
   `CombinedPeriod` schema, and later `GET /api/bank?from_month&to_month` for Extrato. Do
   not overload `/api/overview/{month}`. Compute totals with range queries, not by calling
   the month reports in a loop. A period of one month must equal the month report; the
   prototype tests check this.
3. **UI.** Keep the current single-month control as the default. Add a "Período" toggle
   that shows from/to month inputs and preset chips. Views without period support keep
   using the period's last month and say so.
4. **Effort.** Roughly 5–7 working days across three milestones (M1 backend, M2 Visão geral,
   M3 Extrato), plus optional M4 (card views) and M5 (speeding up `/api/months`).

## 1. Semantics

### Why a period is the union of its months

| Source | Month key in code | Consequence |
| --- | --- | --- |
| Card bill | `Statement.month` = due month; `detail()` selects `Statement.month == month` (`app/reporting/service.py`) | All rows of a bill belong to one month, including installments without a printed year |
| Bank row | `BankTransaction.month` = posting month; `bank_month()` selects `BankTransaction.month == month` (`app/finance/bank.py`) | Each row belongs to one month |
| Combined | `combined_totals()` = card spending + bank expense; income = bank income; net = income − spending | Every figure is a sum over rows, so it adds up across months |

Since the month keys partition the rows, the period totals are the sum of the monthly
totals. The prototype's test `test_single_month_and_sum_of_months_match_existing_reports`
checks this against `history_point` and `combined_month`.

### Edge cases checked

- **A bill paid inside the period.** The bill's purchases count in its due month. The bank
  debit that pays it has treatment `card_payment` (D15 linking in
  `app/imports/ofx/matching.py`) and is excluded from spending and income. Counting the
  bill once and the payment never holds for any period. Because D15 allows ±5 days, a
  payment can post in the month before the due month (bill due 12-03, paid 11-30). Then:
  - period = Nov only: the payment is listed, but its bill is outside the period
    (`bill_in_period = False`). Nov spending does not include the bill.
  - period = Dec only: the bill is counted. Its payment posted outside the period
    (`payment_in_period = False`).
  - period = Nov–Dec: both are inside, and the bill is counted once.

  Test: `test_payment_posted_before_the_due_month`.
- **Payments that are not linked.** This problem already exists for a single month and is
  not new with periods. An ambiguous or partial payment stays `expense` (it is only
  flagged `ambiguous_card_payment`), so it counts alongside the bill's purchases. A period
  makes it more likely that both appear in the same report. The period view should show
  the count of flagged rows, as the categorization call-to-action does.
- **Amounts due.** These must not be summed. `amount_due = previous_balance − payments +
  spending + adjustments`, so an unpaid balance carried into the next bill appears in both
  bills. Synthetic example: Oct is due 100.00 and Dec 432.00, a total of 532.00. But Dec
  carries 100.00 − 80.00 = 20.00 from Oct, and the two bills' spending is 512.00. The
  period lists each bill with its amount due and its payment instead (test
  `test_amount_due_is_listed_per_bill_not_summed`).
- **Undated installments.** These have no `purchase_date`, and no year is invented. In the
  month timeline (`_interleave`) they come last. A period timeline that sorted all rows by
  date would have nowhere honest to put them. The prototype therefore concatenates the
  monthly timelines in month order, so the undated rows end their bill's month block (test
  `test_statement_covering_part_of_a_month`). This also keeps every month block identical to
  that month's Visão geral.
- **Statements that cover only part of the period.** `_covering_statements` treats a month
  as covered if any accepted statement overlaps it. An export for 2026-12-01..2027-01-10
  therefore marks January bank data "available" with only 10 days. This happens today for
  single months too. Over a period it understates the bank side without any warning. The
  prototype adds `bank_coverage` (`full` / `partial` / `missing`) per month from the union
  of statement periods, and the period lists `partial_bank_months`.
- **Missing months inside the period.** A month without an accepted bill (an under-review
  bill counts as missing, like the synthetic November) or without a covering statement adds
  nothing. It is listed in `missing_card_months` / `missing_bank_months` and never shown as
  zero. The period status is `complete` only when every month is complete. Recommendation:
  show the totals with a prominent "Período incompleto" note that names the missing months
  per source, as the History tab labels gaps.
- **Purchase timing versus due month.** "Sep–Dec" means bills due Sep–Dec (purchases
  mostly Aug–Nov) plus bank rows posted Sep–Dec. This is the same as D01 for one month, but
  the shift is easier to notice over a range. Keep the footer note and label the card part
  "faturas com vencimento no período".
- **Multiple accounts.** Coverage does not distinguish accounts. With two accounts and
  only one exported, the month still counts as covered. This is not new. Per-account
  coverage would be an extension.

### What each figure means over a period

| Figure | Period meaning | Additive? |
| --- | --- | --- |
| Gasto total, Entradas, Saldo | Sum of the monthly combined values (D14) | Yes |
| Card spending / bank expense / income / transfers / card payments | Sums | Yes |
| Por categoria | Per-category sums of card spending and bank expense | Yes |
| Total a pagar das faturas | **Not shown as a sum.** One row per bill due in the period, with its amount due and whether a linked payment was seen, and where | No |
| Faturas pagas | Two lists: bills due in the period (with payment status), and payments posted in the period (marked when the bill is outside it) | No |
| Estabelecimentos sem categoria | Distinct merchants in the period without an owner rule. Synthetic Oct–Dec: 15, whereas the monthly counts 2 + 5 + 10 = 17 | No (set) |
| Timeline | The monthly timelines concatenated in month order, with month headers | Yes (concatenation) |
| Status | Per month; the period is complete only if every month is | No |
| Average per month (optional) | Total ÷ number of complete months, labelled with that number | Owner decision |

Hand-computed synthetic Oct–Dec 2026 (in `test_october_to_december_by_hand`): card 512.00
(100.00 + 412.00, November missing), bank expense 821.90 (732.00 + 89.90, October missing),
spending 1,333.90, income 5,020.00, net 3,686.10.

## 2. API

### Options

| Option | Contract impact | Pros | Cons |
| --- | --- | --- | --- |
| A. `?to_month=` on `/api/overview/{month}`, `/api/bank/months/{month}` | Changes the meaning of existing responses (`month`, `card_payments` "this month") | No new path | Same schema with two meanings. Generated types would make the new fields optional. Breaks the "month = overview" invariant the History tab relies on |
| B. New `GET /api/overview?from_month&to_month` (+ `GET /api/bank?from_month&to_month`) returning `CombinedPeriod` / `BankPeriod` | Additive | Month endpoints and views stay as they are. The schema can express bills, payments, coverage and missing months honestly | Two endpoints to keep consistent. Tests must check that a period of one month equals the month report |
| C. No backend work: the client sums `/api/months` and makes N `/api/overview/{month}` calls | None | Fastest way to show totals; `MonthPoint` already has the combined totals and `combined_categories` | The unreviewed count cannot be unioned without merchant keys. N requests for the bills and the timeline. Business logic (status, coverage) duplicated in the client |

**Recommendation: B.** Use the same query parameters and the same 400 rule as
`/api/months` (ordered range, at most 120 months, default = a single month), and 404 only
when every month is missing. Keep the timeline in the same response for periods up to a
bound (for example 12 months or N rows), with `transactions_truncated` and a separate
paginated rows call above it. Over 12 months of realistic volume the response holds
thousands of rows.

### Performance (measured)

`tests/bench_period.py` (then `bench_period_prototype.py`) uses SQLite and generated synthetic data: 120 months, one
bill per month and one bank statement per month. Results are the best of 3 runs on the
owner's Windows machine (Python 3.14.7, SQLAlchemy 2.1.10), while other agent threads were
running. Two runs at the same settings differed by up to ~3×, so read the numbers as orders
of magnitude.

250 card rows per bill, 120 bank rows per month (two runs):

| Months | Per-month aggregation: `history_point` × N (what `/api/months` does) | Range queries: `combined_period` totals |
| --- | --- | --- |
| 1 | 17–36 ms | 8–18 ms |
| 3 | 44–111 ms | 9–21 ms |
| 12 | 188–629 ms | 22–57 ms |
| 36 | 594–1460 ms | 50–137 ms |
| 120 | 2.2–2.8 s | 157–182 ms |

80 card rows / 40 bank rows: 12 months 99 ms vs 13 ms; 120 months 1.5 s vs 136 ms.

With the timeline included, both approaches cost about the same (12 months: 350–760 ms for
`combined_month` × 12 vs 360–890 ms for `combined_period` with timeline). Building ~4,400 row
views costs more than the queries, so the timeline needs a bound or pagination rather than
better queries.

Inferred, not measured: HTTP and JSON serialization (the TestClient was not used), the
owner's real data volume, and PostgreSQL (not applicable: D04 is SQLite).

Conclusions:
- Per month, the existing reports cost about 3–6 queries plus full ORM row loading
  (`detail()` loads every transaction to sum them). For totals the range query is about
  10× faster at 12 months and more beyond that.
- The 120-month limit on `/api/months` is about 2–3 s today with this volume. A period
  endpoint can use the same limit and still answer in under 0.2 s for totals. `/api/months`
  itself could move to the grouped queries (M5) without changing its contract.
- `/api/overview/{month}` does not need to change: one month is 20–40 ms.

## 3. UI

### Selector (in `frontend/src/main.tsx`, the `.month-nav` group)

- **Default unchanged:** ‹ [month] › with the current per-view label ("Mês de referência",
  "Mês de vencimento", "Mês do lançamento").
- Add a segmented toggle **Mês | Período**. Choosing Período shows:
  - two `<input type="month">` controls, De and Até (as the History tab already does), with
    the same "início ≤ fim" validation and a 120-month limit;
  - preset chips: **Últimos 3 meses**, **Últimos 6 meses**, **Este ano**, **Ano passado**,
    **12 meses**. A preset is computed from an anchor month (see decisions) and fills De/Até;
    editing either input drops the preset highlight;
  - ‹ › shift the whole window by its length, so Q3 → Q4.
- The page title and labels show the period ("set–dez 2026", "Faturas com vencimento de
  set a dez").
- State: `{ kind: 'month', month } | { kind: 'period', from, to, preset? }` in
  `AuthenticatedApp`. Keep it in the URL query string if routing comes later. `changeMonth`
  already clears the card selection, and a period change should do the same.

### Per view

| View | Period behaviour |
| --- | --- |
| Visão geral | Tiles show the period sums. "Composição do período" shows card and bank parts, and the bills as a list (amount due per bill, paid or not, payment date, "fora do período" markers) in place of "Total a pagar". A per-month strip of small status chips or bars marks missing and partial months. The categories breakdown is unchanged. The timeline gets month headers and month blocks, collapsible, with the latest month open first |
| Extrato | Same table with a month header per block. Totals (income, expense, transfers, card payments, net) are sums. Filters behave as they do now (rows only). Covering statements are listed with partial-month warnings |
| Mês em detalhe / Cartões | Stay single-month in M2–M3. In period mode they use the period's last month and show "Mostrando {mês}; período não se aplica a esta visão". Category edits and card assignment are month-oriented workflows, and History already shows card and person breakdowns per month |
| Histórico mensal | Already a range view. Decision: share the period state with it (choosing a period in Visão geral pre-fills History), or keep them independent. Another thread is changing it now, so this is deferred |
| Categorizar, Importar | No month selector; unchanged |

### Mobile (≤ 680px, `style.css`)

`.title` already stacks the heading above the selector. In period mode:
- first row: toggle + ‹ ›; second row: De / Até as two equal-width columns (`grid-template-columns: 1fr 1fr`);
- preset chips in a single horizontally scrollable row (`overflow-x: auto`, no wrapping) so
  they do not push the content down;
- the month-status strip uses compact chips (`set ✓ out ◐ nov —`) that wrap;
- timeline month blocks start collapsed except the latest, to keep long periods short.

## 4. Effort, risks and milestones

| Milestone | Scope | Estimate |
| --- | --- | --- |
| M0 (this PR) | Study and prototype | Done |
| M1 Backend period overview | `CombinedPeriod` schema and `GET /api/overview?from_month&to_month` built on the prototype's grouped queries. Bounded timeline with a truncation flag. Contract export and `pnpm generate:api`. Tests: a period of one month equals the month report; a period equals the sum of history points; the hand-computed synthetic cases | 1.5–2 days |
| M2 Selector + Visão geral | Mês/Período control, presets, period state, period rendering of Visão geral (tiles, bills list, status strip, month-grouped timeline), mobile CSS, Playwright e2e for presets and missing months | 2–3 days |
| M3 Extrato over a period | `BankPeriod` + `GET /api/bank?from_month&to_month`, month-grouped table, coverage warnings, e2e | 1–1.5 days |
| M4 (optional) Card views | Card/cardholder/category spending over a period by due month. Amount due per bill, not summed | ~2 days |
| M5 (optional) `/api/months` speed | Reimplement `history_point` × N with grouped queries; contract unchanged | 0.5–1 day |

Which views benefit: Visão geral (quarter or year totals, net and categories in one place)
and Extrato (searching rows over several months). Mês em detalhe and Cartões are
statement-oriented (amount due, per-bill reconciliation, edits) and should stay
single-month for now.

Risks:
- **Misreading amounts due.** Mitigation: never sum them; list them per bill.
- **Hidden gaps.** A period total that silently leaves out missing or partial months looks
  complete. Mitigation: per-month status strip, a "Período incompleto" note, coverage per
  month.
- **Double counting from unlinked payments** (not new). More visible over periods.
  Mitigation: surface flagged `ambiguous_card_payment` rows in the period view.
- **Two definitions drifting.** The period endpoint and the month endpoint could diverge.
  Mitigation: tests that a period of one month equals the month report and that a period
  equals the sum of history points, as in the prototype.
- **Payload size** of multi-month timelines. Mitigation: bound or paginate.
- **Merge conflicts:** `main.tsx` and the History tab are being changed by other threads
  now, so M2 should start after those land.
- **Contract ownership:** the new schemas and endpoints go through the coordinator (D07).

## Decisions for the owner

1. Which views get periods first: recommended Visão geral, then Extrato. Card views stay
   single-month.
2. Presets and their anchor: relative to today's month or to the latest month with data?
   Should "Este ano" mean Jan to the current month?
3. Incomplete periods: show totals with a warning (recommended), or hide totals until every
   month is complete?
4. Bills list over a period: show bills due in the period and payments posted in it as two
   lists (recommended), or only bills due?
5. Should partial bank coverage (a statement covering only some days of a month) be marked
   as partial in single months and in the History tab too? The prototype finds it, and
   today it shows as "available".
6. A per-month average tile: wanted? If so, divide by complete months only.
7. Should the period selection be shared with the History tab?

## Prototype: what it is and is not

- `combined_period(db, from_month, to_month, include_transactions=False)` returns frozen
  dataclasses, not API schemas, and is not used by any route or view. It reuses the
  existing helpers (`_breakdown`, `_interleave`, `_ruled_keys`, `bank_month`, `detail`) and
  the same rules: accepted statements only, card payments and transfers excluded (D14).
- Tests (synthetic, expectations computed by hand in comments): Oct–Dec totals and
  categories; amounts due not summed; merchant union 15 vs monthly sum 17; a period of one
  month equal to `combined_month` for 2026-09..2027-01; a period equal to the sum of
  `history_point`; a payment posted before the due month; partial January coverage and the
  month-grouped timeline with undated installments; period bounds.
- Not covered: filters (category or treatment over a period), multiple accounts or
  multiple bills in one month beyond what the synthetic ledger has, HTTP/serialization,
  frontend.
