import { useQuery } from '@tanstack/react-query';
import { get } from '../../api/client';
import type { components } from '../../api/schema';
import { BreakdownRows } from '../../components/BreakdownList';
import { money, monthLabel } from '../../components/format';
import { formatDate, missingMonthMessage } from '../bank/labels';
import { MonthTransactions } from './MonthTransactions';

type CombinedMonth = components['schemas']['CombinedMonth'];

interface OverviewViewProps {
  month: string;
  openCardMonth: (month: string) => void;
  openBankMonth: (month: string) => void;
  openCategorization: () => void;
}

function merchantsMessage(count: number) {
  return count === 1
    ? '1 estabelecimento ainda não foi categorizado.'
    : `${count} estabelecimentos ainda não foram categorizados.`;
}

function categoriesHint(count: number) {
  if (count === 0) return 'Nenhum gasto neste mês.';
  return count === 1 ? '1 categoria · cartões e conta' : `${count} categorias · cartões e conta`;
}

export function OverviewView({
  month,
  openCardMonth,
  openBankMonth,
  openCategorization,
}: OverviewViewProps) {
  const overview = useQuery({
    queryKey: ['overview', month],
    queryFn: () => get<CombinedMonth>(`/api/overview/${month}`),
  });

  if (overview.isPending) return <p role="status">Carregando visão geral…</p>;
  if (overview.isError) {
    return (
      <p role="alert">
        {missingMonthMessage(overview.error, 'Nenhuma fatura ou extrato disponível para este mês.')}
      </p>
    );
  }
  const data = overview.data;
  const cardPart = data.card_available && data.card_spending_centavos !== null;
  const bankExpensePart = data.bank_available && data.bank_expense_centavos !== null;

  return (
    <>
      {data.unreviewed_merchants > 0 && (
        <aside className="call-to-action" aria-label="Categorização pendente">
          <span>{merchantsMessage(data.unreviewed_merchants)}</span>
          <button type="button" className="primary-button" onClick={openCategorization}>
            Categorizar agora
          </button>
        </aside>
      )}

      <div className="tiles">
        <section aria-label="Gasto total">
          <span>Gasto total</span>
          <strong>{money(data.spending_centavos)}</strong>
          <small>Cartões + despesas da conta.</small>
        </section>
        <section aria-label="Entradas">
          <span>Entradas</span>
          <strong className="credit">{money(data.income_centavos)}</strong>
          <small>{data.bank_available ? 'Receitas da conta.' : 'Sem extrato neste mês.'}</small>
        </section>
        <section aria-label="Saldo">
          <span>Saldo</span>
          <strong className={data.net_centavos >= 0 ? 'credit' : 'debit'}>
            {money(data.net_centavos)}
          </strong>
          <small>Entradas menos gasto total.</small>
        </section>
      </div>

      <div className="breakdowns">
        <section aria-label="Composição do mês">
          <h2>Composição do mês</h2>
          <div className="amount-row">
            <span>
              Gastos nos cartões
              <small>
                {cardPart
                  ? 'Faturas com vencimento neste mês.'
                  : 'Indisponível: nenhuma fatura com vencimento neste mês.'}
              </small>
            </span>
            {cardPart ? (
              <button type="button" className="text-button"
                aria-label={`Gastos nos cartões: ${money(data.card_spending_centavos!)}. Abrir cartão de crédito`}
                onClick={() => openCardMonth(data.month)}>
                <b>{money(data.card_spending_centavos!)}</b>
              </button>
            ) : <span className="muted">—</span>}
          </div>
          <div className="amount-row">
            <span>
              Despesas da conta
              <small>
                {bankExpensePart
                  ? 'Lançamentos da conta neste mês.'
                  : 'Indisponível: nenhum extrato cobre este mês.'}
              </small>
            </span>
            {bankExpensePart ? (
              <button type="button" className="text-button"
                aria-label={`Despesas da conta: ${money(data.bank_expense_centavos!)}. Abrir extrato`}
                onClick={() => openBankMonth(data.month)}>
                <b>{money(data.bank_expense_centavos!)}</b>
              </button>
            ) : <span className="muted">—</span>}
          </div>
          {data.card_amount_due_centavos !== null && (
            <div className="amount-row">
              <span>
                Total a pagar das faturas
                <small>Inclui saldos anteriores e pagamentos.</small>
              </span>
              <b>{money(data.card_amount_due_centavos)}</b>
            </div>
          )}
        </section>
        <section aria-label="Faturas pagas neste mês">
          <h2>Faturas pagas neste mês</h2>
          {data.card_payments.length === 0 ? (
            <p className="muted">
              {data.bank_available
                ? 'Nenhum pagamento de fatura identificado no extrato deste mês.'
                : 'Sem extrato neste mês para identificar pagamentos de fatura.'}
            </p>
          ) : (
            data.card_payments.map((payment) => (
              <div className="amount-row" key={payment.card_statement_id}>
                <span>
                  <button type="button" className="text-button"
                    onClick={() => openCardMonth(payment.card_month)}>
                    Fatura de {monthLabel(payment.card_month)}
                  </button>
                  <small>
                    {payment.paid_on ? `Paga em ${formatDate(payment.paid_on)} · ` : ''}
                    Valor da fatura {money(payment.amount_due_centavos)}
                  </small>
                </span>
                <b>{money(payment.paid_centavos)}</b>
              </div>
            ))
          )}
        </section>
      </div>

      {/* Categories are secondary to the totals and the timeline: collapsed by default. */}
      <section aria-label="Por categoria" className="disclosure">
        <details>
          <summary>
            <span className="disclosure-title">Por categoria</span>
            <small>{categoriesHint(data.categories.length)}</small>
          </summary>
          <BreakdownRows items={data.categories} emptyMessage="Nenhum gasto neste mês." />
        </details>
      </section>

      <MonthTransactions month={data.month} rows={data.transactions}
        openCardMonth={openCardMonth} />
    </>
  );
}
