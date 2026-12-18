import { useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { get, type MonthlyHistory, type MonthPoint } from '../../api/client';
import type { components } from '../../api/schema';
import { BreakdownList } from '../../components/BreakdownList';
import { money, monthLabel } from '../../components/format';

type CategoriesResponse = components['schemas']['CategoriesResponse'];
type HistoryRange = components['schemas']['HistoryRange'];

interface HistoryViewProps {
  openCardMonth: (month: string) => void;
  openBankMonth: (month: string) => void;
  openOverview: (month: string) => void;
}

type Source = 'combined' | 'card' | 'bank';
type AmountKey = {
  [K in keyof MonthPoint]: MonthPoint[K] extends number | null | undefined ? K : never;
}[keyof MonthPoint];

interface Series {
  key: AmountKey;
  name: string;
  color: string;
  width: number;
}

// All totals come from GET /api/months; they use the same definitions as the Visão geral
// (card spending by due month + account expenses by posting month). Nothing is summed here.
const COLORS = { total: '#163f38', card: '#b68531', bank: '#7d5ba6', income: '#167048' };

function seriesFor(source: Source, category: string | null): Series[] {
  if (category !== null) {
    const total: Series = {
      key: 'category_spending_centavos', name: `${category}: total`, color: COLORS.total, width: 3,
    };
    const card: Series = {
      key: 'category_card_centavos', name: `${category}: cartões`, color: COLORS.card, width: 2,
    };
    const bank: Series = {
      key: 'category_bank_centavos', name: `${category}: conta`, color: COLORS.bank, width: 2,
    };
    return { combined: [total, card, bank], card: [card], bank: [bank] }[source];
  }
  const total: Series = {
    key: 'combined_spending_centavos', name: 'Gasto total', color: COLORS.total, width: 3,
  };
  const card: Series = { key: 'spending_centavos', name: 'Cartões', color: COLORS.card, width: 2 };
  const bank: Series = {
    key: 'bank_expense_centavos', name: 'Despesas da conta', color: COLORS.bank, width: 2,
  };
  const income: Series = {
    key: 'income_centavos', name: 'Entradas', color: COLORS.income, width: 2,
  };
  return { combined: [total, card, bank, income], card: [card], bank: [bank, income] }[source];
}

/** YYYY-MM shifted by a number of months (calendar arithmetic only). */
function shiftMonth(month: string, delta: number): string {
  const [year, mon] = month.split('-').map(Number);
  const index = year * 12 + (mon - 1) + delta;
  return `${String(Math.floor(index / 12)).padStart(4, '0')}-${String((index % 12) + 1).padStart(2, '0')}`;
}

/** The whole range with data, or its latest `max_months` months when it is longer. */
function defaultWindow(range: HistoryRange): { from: string; to: string } | null {
  if (!range.first_month || !range.last_month) return null;
  const earliestAllowed = shiftMonth(range.last_month, -(range.max_months - 1));
  return {
    from: range.first_month > earliestAllowed ? range.first_month : earliestAllowed,
    to: range.last_month,
  };
}

function sourcesNote(point: MonthPoint): string | null {
  if (point.combined_status !== 'partial') return null;
  return point.status === 'available'
    ? 'Parcial: sem extrato da conta neste mês.'
    : 'Parcial: sem fatura aceita neste mês.';
}

function Missing({ children }: { children: string }) {
  return <span className="missing-label">{children}</span>;
}

interface Column {
  header: string;
  cell: (point: MonthPoint) => ReactNode;
}

export function HistoryView({ openCardMonth, openBankMonth, openOverview }: HistoryViewProps) {
  const [chosenRange, setChosenRange] = useState<{ from: string; to: string } | null>(null);
  const [source, setSource] = useState<Source>('combined');
  const [categoryId, setCategoryId] = useState('');
  const [inspectedMonth, setInspectedMonth] = useState<string | null>(null);

  const rangeQuery = useQuery({
    queryKey: ['history', 'range'],
    queryFn: () => get<HistoryRange>('/api/months/range'),
  });
  const categoriesQuery = useQuery({
    queryKey: ['categories'],
    queryFn: () => get<CategoriesResponse>('/api/categories'),
  });

  // Until the owner picks months, show everything from the first to the last month with an
  // accepted bill or statement (the latest 120 months when there are more).
  const fullWindow = rangeQuery.data ? defaultWindow(rangeQuery.data) : null;
  const from = chosenRange?.from ?? fullWindow?.from ?? '';
  const to = chosenRange?.to ?? fullWindow?.to ?? '';
  const invalidRange = Boolean(from && to && from > to);
  const truncated = Boolean(
    rangeQuery.data?.first_month && fullWindow && rangeQuery.data.first_month < fullWindow.from,
  );

  const params = new URLSearchParams({ from_month: from, to_month: to });
  if (categoryId) params.set('category_id', categoryId);
  const query = useQuery({
    queryKey: ['history', from, to, categoryId],
    queryFn: () => get<MonthlyHistory>(`/api/months?${params.toString()}`),
    enabled: Boolean(from && to && !invalidRange),
  });

  const categoryName = categoryId ? (query.data?.category ?? null) : null;
  const filtered = categoryId !== '';
  const months = query.data?.months ?? [];
  const availableMonths = months.filter((m) => m.combined_status !== 'missing');
  const activePoint: MonthPoint | undefined =
    availableMonths.find((m) => m.month === inspectedMonth) ??
    availableMonths[availableMonths.length - 1];
  // Income is shown on the combined chart only where a statement exists; a bill-only month
  // has no known income, so its point is a gap rather than zero.
  const chartData = months.map((m) => ({
    ...m,
    income_centavos:
      source === 'bank'
        ? m.bank_income_centavos
        : m.bank_status === 'available' ? m.income_centavos : null,
  }));
  const series = filtered && categoryName === null ? [] : seriesFor(source, categoryName);

  const setMonth = (edge: 'from' | 'to', value: string) =>
    setChosenRange({ from, to, [edge]: value });

  const cardCell = (point: MonthPoint, value: number | null | undefined) =>
    value === null || value === undefined ? (
      <Missing>Sem fatura aceita</Missing>
    ) : (
      <button
        type="button"
        className="text-button"
        aria-label={`Cartões em ${monthLabel(point.month)}: ${money(value)}. Abrir cartão de crédito`}
        onClick={() => openCardMonth(point.month)}
      >
        {money(value)}
      </button>
    );
  const bankCell = (point: MonthPoint, value: number | null | undefined) =>
    value === null || value === undefined ? (
      <Missing>Sem extrato</Missing>
    ) : (
      <button
        type="button"
        className="text-button"
        aria-label={`Despesas da conta em ${monthLabel(point.month)}: ${money(value)}. Abrir extrato`}
        onClick={() => openBankMonth(point.month)}
      >
        {money(value)}
      </button>
    );
  const totalCell = (point: MonthPoint, value: number | null | undefined) => {
    if (value === null || value === undefined) return <Missing>Sem fatura nem extrato</Missing>;
    const note = sourcesNote(point);
    return (
      <>
        <b>{money(value)}</b>
        {note && <small>{note}</small>}
      </>
    );
  };
  const incomeCell = (value: number | null | undefined) =>
    value === null || value === undefined ? (
      <Missing>Sem extrato</Missing>
    ) : (
      <span className="credit">{money(value)}</span>
    );

  const columns: Column[] = filtered
    ? [
        ...(source !== 'bank'
          ? [{ header: 'Cartões', cell: (p: MonthPoint) => cardCell(p, p.category_card_centavos) }]
          : []),
        ...(source !== 'card'
          ? [{
              header: 'Despesas da conta',
              cell: (p: MonthPoint) => bankCell(p, p.category_bank_centavos),
            }]
          : []),
        ...(source === 'combined'
          ? [{
              header: 'Total da categoria',
              cell: (p: MonthPoint) => totalCell(p, p.category_spending_centavos),
            }]
          : []),
      ]
    : {
        combined: [
          { header: 'Cartões', cell: (p: MonthPoint) => cardCell(p, p.spending_centavos) },
          {
            header: 'Despesas da conta',
            cell: (p: MonthPoint) => bankCell(p, p.bank_expense_centavos),
          },
          {
            header: 'Gasto total',
            cell: (p: MonthPoint) => totalCell(p, p.combined_spending_centavos),
          },
          { header: 'Entradas', cell: (p: MonthPoint) => incomeCell(p.bank_income_centavos) },
          {
            header: 'Saldo',
            cell: (p: MonthPoint) =>
              p.net_centavos === null || p.net_centavos === undefined ? (
                <Missing>—</Missing>
              ) : (
                <span className={p.net_centavos >= 0 ? 'credit' : 'debit'}>
                  {money(p.net_centavos)}
                </span>
              ),
          },
        ],
        card: [{ header: 'Cartões', cell: (p: MonthPoint) => cardCell(p, p.spending_centavos) }],
        bank: [
          {
            header: 'Despesas da conta',
            cell: (p: MonthPoint) => bankCell(p, p.bank_expense_centavos),
          },
          { header: 'Entradas', cell: (p: MonthPoint) => incomeCell(p.bank_income_centavos) },
        ],
      }[source];

  const sourceText = {
    combined: 'Cartões pelo mês de vencimento da fatura, conta pelo mês do lançamento.',
    card: 'Só cartões, pelo mês de vencimento da fatura.',
    bank: 'Só a conta, pelo mês do lançamento.',
  }[source];
  const categories = categoriesQuery.data?.categories ?? [];
  const noData = rangeQuery.data !== undefined && fullWindow === null;

  return (
    <>
      <div className="filters" role="region" aria-label="Período do histórico">
        <label>
          De
          <input type="month" value={from} onChange={(e) => setMonth('from', e.target.value)} />
        </label>
        <label>
          Até
          <input type="month" value={to} onChange={(e) => setMonth('to', e.target.value)} />
        </label>
        <label>
          Origem
          <select value={source} onChange={(e) => setSource(e.target.value as Source)}>
            <option value="combined">Cartões e conta</option>
            <option value="card">Só cartões</option>
            <option value="bank">Só conta</option>
          </select>
        </label>
        <label>
          Categoria
          <select value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
            <option value="">Todas as categorias</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
        </label>
        {chosenRange && fullWindow && (
          <div className="filter-actions">
            <button type="button" onClick={() => setChosenRange(null)}>
              Todo o período
            </button>
          </div>
        )}
      </div>

      {rangeQuery.isError && <p role="alert">{rangeQuery.error.message}</p>}
      {noData && !chosenRange && (
        <p role="status">Nenhuma fatura ou extrato aceito ainda. Importe arquivos para ver o histórico.</p>
      )}
      {truncated && !chosenRange && (
        <p className="muted">
          Há dados desde {monthLabel(rangeQuery.data!.first_month!)}; o histórico mostra no
          máximo {rangeQuery.data!.max_months} meses por vez. Escolha o período para ver os
          anteriores.
        </p>
      )}
      {invalidRange && (
        <p role="alert">O mês inicial deve ser anterior ou igual ao mês final.</p>
      )}
      {!invalidRange && from && to && query.isPending && (
        <p role="status">Carregando histórico mensal…</p>
      )}
      {!invalidRange && query.isError && <p role="alert">{query.error.message}</p>}

      {!invalidRange && query.data && (
        <>
          <section aria-label="Evolução dos gastos">
            <h2>Evolução dos gastos{categoryName ? `: ${categoryName}` : ''}</h2>
            <p className="muted">
              {sourceText}{' '}
              {categoryName
                ? `Gastos da categoria ${categoryName} (compras menos estornos nos cartões, despesas na conta). `
                : ''}
              Meses sem fatura aceita ou sem extrato aparecem como lacunas, nunca como zero.
            </p>
            <div className="chart">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="month" />
                  <YAxis tickFormatter={money} width={90} />
                  <Tooltip
                    formatter={(value) =>
                      typeof value === 'number' ? money(value) : 'Sem dados'
                    }
                  />
                  <Legend />
                  {series.map((s) => (
                    <Line
                      key={s.key}
                      name={s.name}
                      type="linear"
                      dataKey={s.key}
                      stroke={s.color}
                      strokeWidth={s.width}
                      connectNulls={false}
                      dot={{ r: 4 }}
                    />
                  ))}
                </LineChart>
              </ResponsiveContainer>
            </div>
          </section>

          <section aria-label="Meses do período">
            <h2>Meses do período{categoryName ? ` · ${categoryName}` : ''}</h2>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Mês</th>
                    {columns.map((column) => (
                      <th key={column.header} scope="col">{column.header}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {months.map((point) => (
                    <tr key={point.month}>
                      <th scope="row">
                        {point.combined_status === 'missing' ? (
                          monthLabel(point.month)
                        ) : (
                          <button
                            type="button"
                            className="text-button"
                            aria-pressed={activePoint?.month === point.month}
                            aria-label={`Resumo de ${monthLabel(point.month)}`}
                            onClick={() => setInspectedMonth(point.month)}
                          >
                            {monthLabel(point.month)}
                          </button>
                        )}
                      </th>
                      {columns.map((column) => (
                        <td key={column.header}>{column.cell(point)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {activePoint && (
            <>
              <div className="history-breakdown-header">
                <h2>Resumo de {monthLabel(activePoint.month)}</h2>
                <button
                  type="button"
                  className="text-button"
                  onClick={() => openOverview(activePoint.month)}
                >
                  Abrir visão geral do mês →
                </button>
              </div>
              {sourcesNote(activePoint) && (
                <p className="muted">{sourcesNote(activePoint)}</p>
              )}
              <div className="tiles">
                <section aria-label="Gasto total do mês">
                  <span>Gasto total</span>
                  <strong>{money(activePoint.combined_spending_centavos!)}</strong>
                  <small>Cartões + despesas da conta.</small>
                </section>
                <section aria-label="Entradas do mês">
                  <span>Entradas</span>
                  <strong className="credit">{money(activePoint.income_centavos!)}</strong>
                  <small>
                    {activePoint.bank_status === 'available'
                      ? 'Receitas da conta.'
                      : 'Sem extrato neste mês.'}
                  </small>
                </section>
                <section aria-label="Saldo do mês">
                  <span>Saldo</span>
                  <strong className={activePoint.net_centavos! >= 0 ? 'credit' : 'debit'}>
                    {money(activePoint.net_centavos!)}
                  </strong>
                  <small>Entradas menos gasto total.</small>
                </section>
              </div>
              <div className="breakdowns">
                <BreakdownList
                  title="Por categoria (cartões e conta)"
                  items={activePoint.combined_categories}
                  emptyMessage="Nenhum gasto neste mês."
                />
                <BreakdownList
                  title="Por cartão"
                  items={activePoint.cards}
                  emptyMessage="Sem fatura aceita neste mês."
                />
              </div>
            </>
          )}
        </>
      )}
    </>
  );
}
