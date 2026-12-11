import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { get, type MonthlyDetail } from '../../api/client';
import type { components } from '../../api/schema';
import { BreakdownList } from '../../components/BreakdownList';
import { money } from '../../components/format';
import { AssignmentSelect } from './AssignmentSelect';
import { CatalogForm } from './CatalogForm';

interface MonthlyViewProps {
  month: string;
}

export function MonthlyView({ month }: MonthlyViewProps) {
  const [holder, setHolder] = useState('');
  const [category, setCategory] = useState('');
  const categories = useQuery({
    queryKey: ['categories'],
    queryFn: () => get<components['schemas']['CategoriesResponse']>('/api/categories'),
  });
  const cardholders = useQuery({
    queryKey: ['cardholders'],
    queryFn: () => get<components['schemas']['CardholdersResponse']>('/api/cardholders'),
  });

  const base = useQuery({
    queryKey: ['month', month],
    queryFn: () => get<MonthlyDetail>(`/api/months/${month}`),
  });

  const hasFilters = Boolean(holder || category);

  const filtered = useQuery({
    queryKey: ['month', month, holder, category],
    queryFn: () => {
      const params = new URLSearchParams();
      if (holder) params.set('cardholder_id', holder);
      if (category) params.set('category_id', category);
      return get<MonthlyDetail>(`/api/months/${month}?${params}`);
    },
    enabled: hasFilters,
  });

  const query = hasFilters ? filtered : base;

  if (query.isPending) {
    return <p role="status">Carregando fatura…</p>;
  }
  if (query.isError) {
    return <p role="alert">{query.error.message}</p>;
  }

  const data = query.data;

  return (
    <>
      <div className="filters" role="region" aria-label="Filtros do mês">
        <label>
          Titular
          <select value={holder} onChange={(e) => setHolder(e.target.value)}>
            <option value="">Todos os titulares</option>
            {base.data?.cardholders.map((p) => (
              <option key={p.id ?? 'unassigned'} value={p.id ?? 'unassigned'}>
                {p.label}
              </option>
            ))}
          </select>
        </label>

        <label>
          Categoria
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">Todas as categorias</option>
            {base.data?.categories.map((p) => (
              <option key={p.id ?? 'uncategorized'} value={p.id ?? ''}>
                {p.label}
              </option>
            ))}
          </select>
        </label>

        {hasFilters && (
          <div className="filter-actions">
            <button
              type="button"
              onClick={() => {
                setHolder('');
                setCategory('');
              }}
            >
              Limpar filtros
            </button>
          </div>
        )}
      </div>

      <div className="summary">
        <section aria-label="Gastos do mês">
          <span>{data.filters_applied ? 'Gastos filtrados' : 'Gastos do mês'}</span>
          <strong>{money(data.spending_centavos)}</strong>
          <small>
            {data.filters_applied
              ? 'Total dos lançamentos filtrados.'
              : `${data.statement_count} ${data.statement_count === 1 ? 'fatura aceita' : 'faturas aceitas'}.`}
          </small>
        </section>

        <section aria-label="Total a pagar">
          <span>Total a pagar · todas as faturas</span>
          <strong>{money(data.statement_amount_due_centavos)}</strong>
          <small>Inclui saldos anteriores e pagamentos.</small>
        </section>
      </div>

      <div className="breakdowns">
        <BreakdownList title="Por categoria" items={data.categories} />
        <BreakdownList title="Por titular" items={data.cardholders} />
      </div>

      <section aria-label="Lançamentos">
        <h2>Lançamentos</h2>
        <CatalogForm />
        {(categories.isError || cardholders.isError) && (
          <p role="alert">Não foi possível carregar as opções de edição.</p>
        )}
        {data.transactions.length === 0 ? (
          <p className="muted">Nenhum lançamento corresponde aos filtros.</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Data impressa</th>
                  <th scope="col">Descrição</th>
                  <th scope="col">Titular / cartão</th>
                  <th scope="col">Categoria</th>
                  <th scope="col">Valor</th>
                </tr>
              </thead>
              <tbody>
                {data.transactions.map((row) => (
                  <tr key={row.id}>
                    <td>{row.raw_date}</td>
                    <td>
                      {row.description}
                      {row.installment_current !== null && row.installment_total !== null && (
                        <small>
                          Parcela {row.installment_current}/{row.installment_total}
                        </small>
                      )}
                    </td>
                    <td>
                      {row.card_id && cardholders.data ? (
                        <AssignmentSelect label={`Titular do cartão final ${row.card_last4}`}
                          value={row.cardholder_id ?? ''}
                          choices={[
                            { id: '', label: 'Sem titular' },
                            ...cardholders.data.cardholders.map((person) => ({
                              id: person.id, label: person.display_name,
                            })),
                          ]}
                          path={`/api/cards/${row.card_id}/cardholder`} field="holder_id" />
                      ) : row.cardholder}
                      <small>
                        {row.card_last4 ? `Final ${row.card_last4}` : 'Sem cartão atribuído'}
                      </small>
                    </td>
                    <td>{categories.data ? (
                      <AssignmentSelect label={`Categoria de ${row.description}`}
                        value={row.category_id}
                        choices={categories.data.categories.map((item) => ({
                          id: item.id, label: item.name,
                        }))}
                        path={`/api/transactions/${row.id}/category`} field="category_id" />
                    ) : row.category}</td>
                    <td className={row.amount_centavos < 0 ? 'credit' : ''}>
                      {money(row.amount_centavos)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
