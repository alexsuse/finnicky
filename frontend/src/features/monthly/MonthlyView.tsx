import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { get, type MonthlyDetail, type TransactionView } from '../../api/client';
import type { components } from '../../api/schema';
import { BreakdownList } from '../../components/BreakdownList';
import { money } from '../../components/format';
import { AssignmentSelect, PRINTED_HOLDER_PREFIX, VIRTUAL_CARD_OPTION } from './AssignmentSelect';
import { CatalogForm } from './CatalogForm';

type CategoryUpdateResult = components['schemas']['CategoryUpdateResult'];

function categoryAnnouncement(count: number) {
  return count === 1
    ? 'Categoria aplicada a 1 lançamento deste estabelecimento.'
    : `Categoria aplicada a ${count} lançamentos deste estabelecimento.`;
}

interface MonthlyViewProps {
  month: string;
  /** Selected card key ('' = every card; 'unassigned' = account-level rows). */
  card: string;
  selectCard: (id: string) => void;
}

function printedHolders(rows: TransactionView[]) {
  const options = new Map<string, string>();
  for (const row of rows) {
    const name = row.card_printed_holder?.trim();
    if (name && row.card_id && !row.cardholder_id && !row.card_is_virtual) {
      options.set(row.card_id, `${name} · Final ${row.card_last4}`);
    }
  }
  return [...options].sort((a, b) => a[1].localeCompare(b[1], 'pt-BR'));
}

function displayedHolder(row: TransactionView) {
  if (row.card_is_virtual) return 'Cartão virtual';
  if (row.cardholder_id) return row.cardholder;
  return row.card_printed_holder ?? row.cardholder;
}

export function MonthlyView({ month, card, selectCard }: MonthlyViewProps) {
  const [holder, setHolder] = useState('');
  const [category, setCategory] = useState('');
  const [announcement, setAnnouncement] = useState<{ month: string; text: string } | null>(null);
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

  const baseCards = base.data?.cards ?? [];
  const cardKey = (id: string | null) => id ?? 'unassigned';
  // A card that is not on this month's bills (e.g. after a month change) shows every card.
  const selectedCard = card
    ? baseCards.find((item) => cardKey(item.id) === card)
    : undefined;
  const selectedCardRow = selectedCard?.id
    ? base.data?.transactions.find((row) => row.card_id === selectedCard.id)
    : undefined;
  const printed = printedHolders(base.data?.transactions ?? []);
  const holderOptions = [
    ...(base.data?.cardholders ?? []).map((p) => ({
      id: p.id ?? 'unassigned',
      label: p.id ? p.label : 'Sem titular cadastrado',
    })),
    ...printed.map(([id, label]) => ({ id: `${PRINTED_HOLDER_PREFIX}${id}`, label })),
  ];
  const activeHolder = holderOptions.some((option) => option.id === holder) ? holder : '';
  const printedFilter = activeHolder.startsWith(PRINTED_HOLDER_PREFIX);
  const cardFilter = selectedCard
    ? cardKey(selectedCard.id)
    : printedFilter ? activeHolder.slice(PRINTED_HOLDER_PREFIX.length) : '';
  const assignedHolderFilter = printedFilter ? '' : activeHolder;
  const hasFilters = Boolean(cardFilter || assignedHolderFilter || category);
  // A selected card already implies its holder, so the holder filter is cleared and hidden.
  function chooseCard(id: string) {
    setHolder('');
    selectCard(id);
  }

  const filtered = useQuery({
    queryKey: ['month', month, assignedHolderFilter, category, cardFilter],
    queryFn: () => {
      const params = new URLSearchParams();
      if (assignedHolderFilter) params.set('cardholder_id', assignedHolderFilter);
      if (category) params.set('category_id', category);
      if (cardFilter) params.set('card_id', cardFilter);
      return get<MonthlyDetail>(`/api/months/${month}?${params}`);
    },
    enabled: hasFilters && base.isSuccess,
  });

  const query = hasFilters ? filtered : base;
  const data = query.data;

  if (base.isPending) return <p role="status">Carregando fatura…</p>;
  if (base.isError) return <p role="alert">{base.error.message}</p>;

  return (
    <>
      <div className="filters" role="region" aria-label="Filtros da fatura">
        <label>
          Cartão
          <select value={selectedCard ? cardKey(selectedCard.id) : ''}
            onChange={(e) => chooseCard(e.target.value)}>
            <option value="">Todos os cartões</option>
            {baseCards.map((item) => (
              <option key={cardKey(item.id)} value={cardKey(item.id)}>{item.label}</option>
            ))}
          </select>
        </label>

        {!selectedCard && (
          <label>
            Titular
            <select value={activeHolder} onChange={(e) => setHolder(e.target.value)}>
              <option value="">Todos os titulares</option>
              {holderOptions.map(({ id, label }) => (
                <option key={id} value={id}>{label}</option>
              ))}
            </select>
          </label>
        )}

        {selectedCardRow?.card_id && cardholders.data && (
          <label>
            Titular do cartão
            <AssignmentSelect key={selectedCardRow.card_id}
              label={`Titular do cartão final ${selectedCardRow.card_last4}`}
              value={selectedCardRow.card_is_virtual
                ? VIRTUAL_CARD_OPTION
                : selectedCardRow.cardholder_id ?? ''}
              choices={[
                { id: '', label: selectedCardRow.card_printed_holder ?? 'Sem titular' },
                { id: VIRTUAL_CARD_OPTION, label: 'Cartão virtual' },
                ...cardholders.data.cardholders.map((person) => ({
                  id: person.id, label: person.display_name,
                })),
                ...printed.map(([id, name]) => ({
                  id: `${PRINTED_HOLDER_PREFIX}${id}`, label: `Cadastrar ${name}`,
                })),
              ]}
              path={`/api/cards/${selectedCardRow.card_id}/cardholder`} field="holder_id" />
          </label>
        )}

        <label>
          Categoria
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">Todas as categorias</option>
            {categories.data
              ? categories.data.categories.map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))
              : base.data.categories.map((p) => (
                <option key={p.id ?? 'uncategorized'} value={p.id ?? ''}>{p.label}</option>
              ))}
          </select>
        </label>

        {(selectedCard || activeHolder || category) && (
          <div className="filter-actions">
            <button
              type="button"
              onClick={() => {
                selectCard('');
                setHolder('');
                setCategory('');
              }}
            >
              Limpar filtros
            </button>
          </div>
        )}
      </div>

      {query.isPending && <p role="status">Carregando lançamentos…</p>}
      {query.isError && <p role="alert">{query.error.message}</p>}
      {data && <>
      <div className="summary">
        <section aria-label={selectedCard ? 'Gastos do cartão' : 'Gastos do mês'}>
          <span>{category || activeHolder ? 'Gastos filtrados' : selectedCard ? 'Gastos do cartão' : 'Gastos do mês'}</span>
          <strong>{money(data.spending_centavos)}</strong>
          <small>
            {data.filters_applied
              ? 'Total dos lançamentos filtrados.'
              : `${data.statement_count} ${data.statement_count === 1 ? 'fatura aceita' : 'faturas aceitas'}.`}
          </small>
        </section>

        {!selectedCard && <section aria-label="Total a pagar">
          <span>Total a pagar · todas as faturas</span>
          <strong>{money(data.statement_amount_due_centavos)}</strong>
          <small>Inclui saldos anteriores e pagamentos.</small>
        </section>}
      </div>

      <div className="breakdowns">
        <BreakdownList title="Por categoria" items={data.categories} />
        {!selectedCard && <BreakdownList title="Por cartão" items={data.cards} onSelect={chooseCard} />}
      </div>

      <section aria-label="Lançamentos">
        <h2>Lançamentos</h2>
        <p role="status" className="muted">
          {announcement?.month === month ? announcement.text : ''}
        </p>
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
                  <th scope="col">Cartão / titular</th>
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
                      {displayedHolder(row)}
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
                        path={`/api/transactions/${row.id}/category`} field="category_id"
                        onSaved={(result) => setAnnouncement({
                          month,
                          text: categoryAnnouncement(
                            (result as CategoryUpdateResult).affected_transactions,
                          ),
                        })} />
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
      </>}
    </>
  );
}
