import { useQuery } from '@tanstack/react-query';
import { get } from '../../api/client';
import type { components } from '../../api/schema';
import { BreakdownRows } from '../../components/BreakdownList';
import { money, monthLabel } from '../../components/format';
import { type MonthRange, periodLabel, shortMonthLabel } from '../../components/period';
import { formatDate, missingMonthMessage } from '../bank/labels';
import { MonthTransactions } from './MonthTransactions';

type CombinedPeriod = components['schemas']['CombinedPeriod'];
type PeriodMonth = CombinedPeriod['months'][number];

interface OverviewPeriodViewProps {
  period: MonthRange;
  openCardMonth: (month: string) => void;
  openBankMonth: (month: string) => void;
  openOverviewMonth: (month: string) => void;
  openCategorization: () => void;
}

const statusLabels: Record<PeriodMonth['status'], string> = {
  complete: 'Completo',
  partial: 'Incompleto',
  missing: 'Sem dados',
};

function monthList(months: string[]): string {
  return months.map(shortMonthLabel).join(', ');
}

/** What is missing, in words: totals only add the months that have each source. */
function incompleteNotes(data: CombinedPeriod): string[] {
  const notes: string[] = [];
  if (data.missing_card_months.length) {
    notes.push(`sem fatura com vencimento em ${monthList(data.missing_card_months)}`);
  }
  if (data.missing_bank_months.length) {
    notes.push(`sem extrato em ${monthList(data.missing_bank_months)}`);
  }
  if (data.partial_bank_months.length) {
    notes.push(`extrato cobre só parte de ${monthList(data.partial_bank_months)}`);
  }
  return notes;
}

function monthSources(month: PeriodMonth): string {
  const card = month.card_spending_centavos === null ? 'sem fatura' : null;
  const bank = month.bank_coverage === 'missing'
    ? 'sem extrato'
    : month.bank_coverage === 'partial' ? 'extrato parcial' : null;
  return [card, bank].filter(Boolean).join(' · ');
}

export function OverviewPeriodView({
  period,
  openCardMonth,
  openBankMonth,
  openOverviewMonth,
  openCategorization,
}: OverviewPeriodViewProps) {
  const overview = useQuery({
    queryKey: ['overview-period', period.from, period.to],
    queryFn: () => get<CombinedPeriod>(
      `/api/overview?from_month=${period.from}&to_month=${period.to}`),
  });

  if (overview.isPending) return <p role="status">Carregando visão geral do período…</p>;
  if (overview.isError) {
    return (
      <p role="alert">
        {missingMonthMessage(overview.error,
          'Nenhuma fatura ou extrato disponível neste período.')}
      </p>
    );
  }
  const data = overview.data;
  const notes = incompleteNotes(data);
  const merchants = data.unreviewed_merchants;

  return (
    <>
      {notes.length > 0 && (
        <aside className="period-warning" aria-label="Período incompleto">
          <strong>Período incompleto.</strong> Os totais somam só os meses disponíveis:{' '}
          {notes.join('; ')}.
        </aside>
      )}

      {merchants > 0 && (
        <aside className="call-to-action" aria-label="Categorização pendente">
          <span>
            {merchants === 1
              ? '1 estabelecimento do período ainda não foi categorizado.'
              : `${merchants} estabelecimentos do período ainda não foram categorizados.`}
          </span>
          <button type="button" className="primary-button" onClick={openCategorization}>
            Categorizar agora
          </button>
        </aside>
      )}

      <div className="tiles">
        <section aria-label="Gasto total">
          <span>Gasto total</span>
          <strong>{money(data.spending_centavos)}</strong>
          <small>Cartões + despesas da conta, {periodLabel(period)}.</small>
        </section>
        <section aria-label="Entradas">
          <span>Entradas</span>
          <strong className="credit">{money(data.income_centavos)}</strong>
          <small>Receitas da conta no período.</small>
        </section>
        <section aria-label="Saldo">
          <span>Saldo</span>
          <strong className={data.net_centavos >= 0 ? 'credit' : 'debit'}>
            {money(data.net_centavos)}
          </strong>
          <small>Entradas menos gasto total.</small>
        </section>
      </div>

      <section aria-label="Mês a mês">
        <h2>Mês a mês</h2>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Mês</th>
                <th scope="col">Situação</th>
                <th scope="col">Cartões</th>
                <th scope="col">Despesas da conta</th>
                <th scope="col">Entradas</th>
              </tr>
            </thead>
            <tbody>
              {data.months.map((month) => (
                <tr key={month.month}>
                  <th scope="row">
                    {month.status === 'missing' ? monthLabel(month.month) : (
                      <button type="button" className="text-button"
                        aria-label={`Abrir visão geral de ${monthLabel(month.month)}`}
                        onClick={() => openOverviewMonth(month.month)}>
                        {monthLabel(month.month)}
                      </button>
                    )}
                  </th>
                  <td>
                    <span className={`status-chip status-${month.status}`}>
                      {statusLabels[month.status]}
                    </span>
                    {monthSources(month) && <small>{monthSources(month)}</small>}
                  </td>
                  <td>{month.card_spending_centavos === null
                    ? <span className="muted">—</span> : money(month.card_spending_centavos)}</td>
                  <td>{month.bank_expense_centavos === null
                    ? <span className="muted">—</span> : money(month.bank_expense_centavos)}</td>
                  <td className="credit">{month.bank_income_centavos === null
                    ? <span className="muted">—</span> : money(month.bank_income_centavos)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="breakdowns">
        <section aria-label="Faturas com vencimento no período">
          <h2>Faturas com vencimento no período</h2>
          {data.bills.length === 0 ? (
            <p className="muted">Nenhuma fatura com vencimento no período.</p>
          ) : (
            data.bills.map((bill) => (
              <div className="amount-row" key={bill.card_statement_id}>
                <span>
                  <button type="button" className="text-button"
                    onClick={() => openCardMonth(bill.card_month)}>
                    Fatura de {monthLabel(bill.card_month)}
                  </button>
                  <small>
                    Vence em {formatDate(bill.due_date)} ·{' '}
                    {bill.paid_on
                      ? `paga em ${formatDate(bill.paid_on)}${bill.payment_in_period ? '' : ' (fora do período)'}`
                      : 'pagamento não identificado'}
                  </small>
                </span>
                <b>{money(bill.amount_due_centavos)}</b>
              </div>
            ))
          )}
          <small>
            Valores a pagar de cada fatura; não são somados, pois incluem saldos anteriores.
          </small>
        </section>
        <section aria-label="Pagamentos de fatura no período">
          <h2>Pagamentos de fatura no período</h2>
          {data.payments.length === 0 ? (
            <p className="muted">
              {data.missing_bank_months.length === data.months.length
                ? 'Sem extrato no período para identificar pagamentos de fatura.'
                : 'Nenhum pagamento de fatura identificado nos extratos do período.'}
            </p>
          ) : (
            data.payments.map((payment) => (
              <div className="amount-row" key={payment.card_statement_id}>
                <span>
                  <button type="button" className="text-button"
                    onClick={() => openBankMonth(payment.paid_on.slice(0, 7))}>
                    Pago em {formatDate(payment.paid_on)}
                  </button>
                  <small>
                    Fatura de {monthLabel(payment.card_month)}
                    {payment.bill_in_period ? '' : ' (vence fora do período)'} · valor{' '}
                    {money(payment.amount_due_centavos)}
                  </small>
                </span>
                <b>{money(payment.paid_centavos)}</b>
              </div>
            ))
          )}
          <small>Pagamentos não contam como gasto: as compras já contam pela fatura.</small>
        </section>
      </div>

      <section aria-label="Por categoria" className="disclosure">
        <details>
          <summary>
            <span className="disclosure-title">Por categoria</span>
            <small>
              {data.categories.length === 1
                ? '1 categoria · cartões e conta'
                : `${data.categories.length} categorias · cartões e conta`}
            </small>
          </summary>
          <BreakdownRows items={data.categories} emptyMessage="Nenhum gasto no período." />
        </details>
      </section>

      {data.transactions ? (
        <MonthTransactions month={period.to} period={period} rows={data.transactions}
          openCardMonth={openCardMonth} />
      ) : (
        <section aria-label="Lançamentos do período">
          <h2>Lançamentos do período</h2>
          <p className="muted">
            Períodos com mais de 12 meses não listam os lançamentos. Escolha um período menor
            ou abra um mês na tabela acima.
          </p>
        </section>
      )}
    </>
  );
}
