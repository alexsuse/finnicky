import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { get } from '../../api/client';
import type { components } from '../../api/schema';
import { BreakdownList } from '../../components/BreakdownList';
import { money, monthLabel } from '../../components/format';
import {
  type BankTreatment,
  formatDate,
  missingMonthMessage,
  treatmentLabels,
} from './labels';

type BankMonthDetail = components['schemas']['BankMonthDetail'];
type CategoriesResponse = components['schemas']['CategoriesResponse'];

interface BankViewProps {
  month: string;
  /** Open a card bill's due month in the card month view. */
  openCardMonth: (month: string) => void;
}

const treatmentFilters = Object.entries(treatmentLabels) as [BankTreatment, string][];

export function BankView({ month, openCardMonth }: BankViewProps) {
  const [category, setCategory] = useState('');
  const [treatment, setTreatment] = useState<BankTreatment | ''>('');
  const categories = useQuery({
    queryKey: ['categories'],
    queryFn: () => get<CategoriesResponse>('/api/categories'),
  });
  const base = useQuery({
    queryKey: ['bank-month', month],
    queryFn: () => get<BankMonthDetail>(`/api/bank/months/${month}`),
  });
  const hasFilters = Boolean(category || treatment);
  const filtered = useQuery({
    queryKey: ['bank-month', month, category, treatment],
    queryFn: () => {
      const params = new URLSearchParams();
      if (category) params.set('category_id', category);
      if (treatment) params.set('treatment', treatment);
      return get<BankMonthDetail>(`/api/bank/months/${month}?${params}`);
    },
    enabled: hasFilters && base.isSuccess,
  });

  if (base.isPending) return <p role="status">Carregando extrato…</p>;
  if (base.isError) {
    return (
      <p role="alert">
        {missingMonthMessage(base.error, 'Nenhum extrato disponível para este mês.')}
      </p>
    );
  }

  const query = hasFilters ? filtered : base;
  const data = query.data;
  // Totals always describe the whole month; filters narrow only the transaction list.
  const totals = base.data;

  return (
    <>
      <div className="tiles">
        <section aria-label="Entradas">
          <span>Entradas</span>
          <strong className="credit">{money(totals.income_centavos)}</strong>
          <small>Receitas creditadas na conta.</small>
        </section>
        <section aria-label="Saídas">
          <span>Saídas</span>
          <strong>{money(totals.expense_centavos)}</strong>
          <small>Despesas debitadas da conta.</small>
        </section>
        <section aria-label="Transferências">
          <span>Transferências</span>
          <strong>{money(totals.transfer_centavos)}</strong>
          <small>Não contam como gasto nem receita.</small>
        </section>
        <section aria-label="Pagamentos de fatura">
          <span>Pagamentos de fatura</span>
          <strong>{money(totals.card_payment_centavos)}</strong>
          <small>Os gastos já contam pela fatura do cartão.</small>
        </section>
        <section aria-label="Saldo do mês">
          <span>Saldo do mês</span>
          <strong className={totals.net_centavos >= 0 ? 'credit' : 'debit'}>
            {money(totals.net_centavos)}
          </strong>
          <small>Entradas menos saídas.</small>
        </section>
      </div>

      <div className="breakdowns">
        <BreakdownList title="Saídas por categoria" items={totals.categories}
          emptyMessage="Nenhuma saída neste mês." />
        <section aria-label="Extratos do mês">
          <h2>Extratos do mês</h2>
          {totals.statements.map((statement) => (
            <div className="amount-row" key={statement.id}>
              <span>
                {statement.account_label}
                <small>
                  Conta final {statement.account_last4} · {formatDate(statement.period_start)} a{' '}
                  {formatDate(statement.period_end)}
                </small>
              </span>
              {statement.ledger_balance_centavos !== null && (
                <span className="balance">
                  <b>{money(statement.ledger_balance_centavos)}</b>
                  <small>
                    Saldo{statement.balance_as_of ? ` em ${formatDate(statement.balance_as_of)}` : ''}
                  </small>
                </span>
              )}
            </div>
          ))}
        </section>
      </div>

      <section aria-label="Lançamentos da conta">
        <h2>Lançamentos da conta</h2>
        <div className="filters" role="group" aria-label="Filtros do extrato">
          <label>
            Categoria
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">Todas as categorias</option>
              {(categories.data?.categories ?? []).map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          </label>
          <label>
            Tratamento
            <select value={treatment}
              onChange={(e) => setTreatment(e.target.value as BankTreatment | '')}>
              <option value="">Todos os tratamentos</option>
              {treatmentFilters.map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </label>
          {hasFilters && (
            <div className="filter-actions">
              <button type="button" onClick={() => {
                setCategory('');
                setTreatment('');
              }}>
                Limpar filtros
              </button>
            </div>
          )}
        </div>
        {categories.isError && (
          <p role="alert">Não foi possível carregar as categorias.</p>
        )}
        {query.isPending && <p role="status">Carregando lançamentos…</p>}
        {query.isError && <p role="alert">{query.error.message}</p>}
        {data && (data.transactions.length === 0 ? (
          <p className="muted">Nenhum lançamento corresponde aos filtros.</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Data</th>
                  <th scope="col">Descrição</th>
                  <th scope="col">Tratamento</th>
                  <th scope="col">Categoria</th>
                  <th scope="col">Valor</th>
                </tr>
              </thead>
              <tbody>
                {data.transactions.map((row) => (
                  <tr key={row.id}>
                    <td>{formatDate(row.posted_date)}</td>
                    <td>
                      {row.description}
                      <small>Conta final {row.account_last4}</small>
                      {row.review_reason && <small>{row.review_reason}</small>}
                    </td>
                    <td>
                      {treatmentLabels[row.treatment]}
                      {row.treatment === 'card_payment' && row.card_statement_month && (
                        <small>
                          <button type="button" className="text-button inline"
                            onClick={() => openCardMonth(row.card_statement_month!)}>
                            Fatura de {monthLabel(row.card_statement_month)}
                          </button>
                        </small>
                      )}
                    </td>
                    <td>{row.category}</td>
                    <td className={row.amount_centavos > 0 ? 'credit' : ''}>
                      {money(row.amount_centavos)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </section>
    </>
  );
}
