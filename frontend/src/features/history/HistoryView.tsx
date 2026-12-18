import { useState } from 'react';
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
import { BreakdownList } from '../../components/BreakdownList';
import { money, monthLabel } from '../../components/format';

interface HistoryViewProps {
  openCardMonth: (month: string) => void;
  openBankMonth: (month: string) => void;
  openOverview: (month: string) => void;
}

// All totals come from GET /api/months; they use the same definitions as the Visão geral
// (card spending by due month + account expenses by posting month). Nothing is summed here.
const SERIES = [
  { key: 'combined_spending_centavos', name: 'Gasto total', color: '#163f38', width: 3 },
  { key: 'spending_centavos', name: 'Cartões', color: '#b68531', width: 2 },
  { key: 'bank_expense_centavos', name: 'Despesas da conta', color: '#7d5ba6', width: 2 },
  { key: 'income_centavos', name: 'Entradas', color: '#167048', width: 2 },
] as const;

function sourcesNote(point: MonthPoint): string | null {
  if (point.combined_status !== 'partial') return null;
  return point.status === 'available'
    ? 'Parcial: sem extrato da conta neste mês.'
    : 'Parcial: sem fatura aceita neste mês.';
}

function Missing({ children }: { children: string }) {
  return <span className="missing-label">{children}</span>;
}

export function HistoryView({ openCardMonth, openBankMonth, openOverview }: HistoryViewProps) {
  const [from, setFrom] = useState('2026-10');
  const [to, setTo] = useState('2026-12');
  const [inspectedMonth, setInspectedMonth] = useState<string | null>(null);

  const invalidRange = Boolean(from && to && from > to);

  const query = useQuery({
    queryKey: ['history', from, to],
    queryFn: () => get<MonthlyHistory>(`/api/months?from_month=${from}&to_month=${to}`),
    enabled: Boolean(from && to && !invalidRange),
  });

  const months = query.data?.months ?? [];
  const availableMonths = months.filter((m) => m.combined_status !== 'missing');
  const activePoint: MonthPoint | undefined =
    availableMonths.find((m) => m.month === inspectedMonth) ??
    availableMonths[availableMonths.length - 1];
  // Income is shown on the chart only where a statement exists; a bill-only month has no
  // known income, so its point is a gap rather than zero.
  const chartData = months.map((m) => ({
    ...m,
    income_centavos: m.bank_status === 'available' ? m.income_centavos : null,
  }));

  return (
    <>
      <div className="filters" role="region" aria-label="Período do histórico">
        <label>
          De
          <input type="month" value={from} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label>
          Até
          <input type="month" value={to} onChange={(e) => setTo(e.target.value)} />
        </label>
      </div>

      {invalidRange && (
        <p role="alert">O mês inicial deve ser anterior ou igual ao mês final.</p>
      )}
      {!invalidRange && query.isPending && (
        <p role="status">Carregando histórico mensal…</p>
      )}
      {!invalidRange && query.isError && <p role="alert">{query.error.message}</p>}

      {!invalidRange && query.data && (
        <>
          <section aria-label="Evolução dos gastos">
            <h2>Evolução dos gastos</h2>
            <p className="muted">
              Cartões pelo mês de vencimento da fatura, conta pelo mês do lançamento.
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
                  {SERIES.map((series) => (
                    <Line
                      key={series.key}
                      name={series.name}
                      type="linear"
                      dataKey={series.key}
                      stroke={series.color}
                      strokeWidth={series.width}
                      connectNulls={false}
                      dot={{ r: 4 }}
                    />
                  ))}
                </LineChart>
              </ResponsiveContainer>
            </div>
          </section>

          <section aria-label="Meses do período">
            <h2>Meses do período</h2>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Mês</th>
                    <th scope="col">Cartões</th>
                    <th scope="col">Despesas da conta</th>
                    <th scope="col">Gasto total</th>
                    <th scope="col">Entradas</th>
                    <th scope="col">Saldo</th>
                  </tr>
                </thead>
                <tbody>
                  {months.map((point) => {
                    const missing = point.combined_status === 'missing';
                    const note = sourcesNote(point);
                    return (
                      <tr key={point.month}>
                        <th scope="row">
                          {missing ? (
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
                        <td>
                          {point.spending_centavos === null ? (
                            <Missing>Sem fatura aceita</Missing>
                          ) : (
                            <button
                              type="button"
                              className="text-button"
                              aria-label={`Cartões em ${monthLabel(point.month)}: ${money(point.spending_centavos)}. Abrir mês em detalhe`}
                              onClick={() => openCardMonth(point.month)}
                            >
                              {money(point.spending_centavos)}
                            </button>
                          )}
                        </td>
                        <td>
                          {point.bank_expense_centavos === null ? (
                            <Missing>Sem extrato</Missing>
                          ) : (
                            <button
                              type="button"
                              className="text-button"
                              aria-label={`Despesas da conta em ${monthLabel(point.month)}: ${money(point.bank_expense_centavos)}. Abrir extrato`}
                              onClick={() => openBankMonth(point.month)}
                            >
                              {money(point.bank_expense_centavos)}
                            </button>
                          )}
                        </td>
                        <td>
                          {point.combined_spending_centavos === null ? (
                            <Missing>Sem fatura nem extrato</Missing>
                          ) : (
                            <>
                              <b>{money(point.combined_spending_centavos)}</b>
                              {note && <small>{note}</small>}
                            </>
                          )}
                        </td>
                        <td>
                          {point.bank_income_centavos === null ? (
                            <Missing>Sem extrato</Missing>
                          ) : (
                            <span className="credit">{money(point.bank_income_centavos)}</span>
                          )}
                        </td>
                        <td>
                          {point.net_centavos === null ? (
                            <Missing>—</Missing>
                          ) : (
                            <span className={point.net_centavos >= 0 ? 'credit' : 'debit'}>
                              {money(point.net_centavos)}
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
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
