import { Fragment, useMemo, useState } from 'react';
import type { components } from '../../api/schema';
import { money, monthLabel } from '../../components/format';
import { type MonthRange, periodLabel } from '../../components/period';
import { formatDate, treatmentLabels } from '../bank/labels';

type Row = components['schemas']['CombinedTransactionView'];
type Source = Row['source'];

const cardKindLabels: Record<NonNullable<Row['card_kind']>, string | null> = {
  purchase: null,
  fee: 'Tarifa',
  iof: 'IOF',
  refund: 'Estorno',
};

interface MonthTransactionsProps {
  month: string;
  /** Period mode (D23): rows are each month's timeline in month order, under a month header. */
  period?: MonthRange;
  rows: Row[];
  openCardMonth: (month: string) => void;
}

function origin(row: Row): string {
  if (row.source === 'bank') return row.last4 ? `Conta final ${row.last4}` : 'Conta';
  const card = row.last4 ? `Cartão final ${row.last4}` : 'Fatura (sem cartão)';
  return row.cardholder ? `${card} · ${row.cardholder}` : card;
}

/**
 * Card rows of the bill due this month interleaved with the account rows posted this
 * month, in the order the API returns them. The API sorts and decides what counts; this
 * component only filters and displays. For a period, the months follow each other.
 */
export function MonthTransactions({ month, period, rows, openCardMonth }: MonthTransactionsProps) {
  const [source, setSource] = useState<Source | ''>('');
  const [category, setCategory] = useState('');
  const [hideExcluded, setHideExcluded] = useState(false);

  const categories = useMemo(() => {
    const names = new Map<string, string>();
    for (const row of rows) names.set(row.category_id, row.category);
    return [...names].sort((a, b) => a[1].localeCompare(b[1], 'pt-BR'));
  }, [rows]);

  const visible = rows.filter((row) =>
    (source === '' || row.source === source)
    && (category === '' || row.category_id === category)
    && !(hideExcluded && row.effect === 'excluded'));
  const hasFilters = source !== '' || category !== '' || hideExcluded;

  return (
    <section aria-label={period ? 'Lançamentos do período' : 'Lançamentos do mês'}>
      <h2>{period ? 'Lançamentos do período' : 'Lançamentos do mês'}</h2>
      {period ? (
        <p className="muted">
          Mês a mês, de {periodLabel(period)}: as compras da fatura com vencimento em cada mês,
          pela data da compra, junto com os lançamentos da conta daquele mês.
        </p>
      ) : (
        <p className="muted">
          Compras da fatura com vencimento em {monthLabel(month)}, pela data da compra (que pode
          ser do mês anterior), junto com os lançamentos da conta neste mês.
        </p>
      )}
      <div className="filters" role="group" aria-label="Filtros dos lançamentos">
        <label>
          Origem
          <select value={source} onChange={(e) => setSource(e.target.value as Source | '')}>
            <option value="">Cartões e conta</option>
            <option value="card">Só cartões</option>
            <option value="bank">Só conta</option>
          </select>
        </label>
        <label>
          Categoria
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">Todas as categorias</option>
            {categories.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </label>
        <label className="checkbox-label">
          <input type="checkbox" checked={hideExcluded}
            onChange={(e) => setHideExcluded(e.target.checked)} />
          Ocultar transferências e pagamentos de fatura
        </label>
        {hasFilters && (
          <div className="filter-actions">
            <button type="button" onClick={() => {
              setSource('');
              setCategory('');
              setHideExcluded(false);
            }}>
              Limpar filtros
            </button>
          </div>
        )}
      </div>
      {visible.length === 0 ? (
        <p className="muted">
          {rows.length === 0
            ? `Nenhum lançamento neste ${period ? 'período' : 'mês'}.`
            : 'Nenhum lançamento corresponde aos filtros.'}
        </p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Data</th>
                <th scope="col">Descrição</th>
                <th scope="col">Categoria</th>
                <th scope="col">Valor</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((row, index) => {
                const kind = row.card_kind ? cardKindLabels[row.card_kind] : null;
                const excluded = row.effect === 'excluded';
                const previous = index > 0 ? visible[index - 1] : null;
                const monthStart = Boolean(period) && previous?.month !== row.month;
                // Undated installments end their month's block (no year is invented).
                const undatedStart = row.occurred_on === null
                  && (monthStart || !previous || previous.occurred_on !== null);
                return (
                  <Fragment key={`${row.source}-${row.id}`}>
                    {monthStart && (
                      <tr className="group-row month-group">
                        <th scope="rowgroup" colSpan={4}>{monthLabel(row.month)}</th>
                      </tr>
                    )}
                    {undatedStart && (
                      <tr className="group-row">
                        <th scope="rowgroup" colSpan={4}>
                          Sem data da compra
                          <small>Parcelas cuja data impressa não informa o ano.</small>
                        </th>
                      </tr>
                    )}
                    <tr className={excluded ? 'excluded-row' : undefined}>
                      <td>
                        {row.occurred_on ? formatDate(row.occurred_on) : row.raw_date}
                      </td>
                      <td>
                        {row.description}
                        <small>
                          {origin(row)}
                          {kind && ` · ${kind}`}
                          {row.installment_current !== null && row.installment_total !== null
                            && ` · Parcela ${row.installment_current}/${row.installment_total}`}
                        </small>
                        {excluded && row.treatment && (
                          <small>
                            {treatmentLabels[row.treatment]}: não conta como gasto
                            {row.card_statement_month && (
                              <>
                                {' · '}
                                <button type="button" className="text-button inline"
                                  onClick={() => openCardMonth(row.card_statement_month!)}>
                                  Fatura de {monthLabel(row.card_statement_month)}
                                </button>
                              </>
                            )}
                          </small>
                        )}
                      </td>
                      <td>{row.category}</td>
                      <td className={row.amount_centavos > 0 ? 'credit' : ''}>
                        {money(row.amount_centavos)}
                      </td>
                    </tr>
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
