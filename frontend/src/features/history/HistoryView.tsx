import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  CartesianGrid,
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
  openMonth: (month: string) => void;
}

export function HistoryView({ openMonth }: HistoryViewProps) {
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
  const availableMonths = months.filter(
    (m) => m.status === 'available' && m.spending_centavos !== null,
  );
  const activePoint: MonthPoint | undefined =
    availableMonths.find((m) => m.month === inspectedMonth) ??
    availableMonths[availableMonths.length - 1];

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
            <p className="muted">Meses sem fatura aceita aparecem como lacunas.</p>
            <div className="chart">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={months}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="month" />
                  <YAxis tickFormatter={money} width={90} />
                  <Tooltip
                    formatter={(value) =>
                      typeof value === 'number' ? money(value) : 'Sem fatura aceita'
                    }
                  />
                  <Line
                    name="Gastos"
                    type="linear"
                    dataKey="spending_centavos"
                    stroke="#176b58"
                    strokeWidth={3}
                    connectNulls={false}
                    dot={{ r: 5 }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>

            {months.map((point) => {
              const isMissing =
                point.status === 'missing' || point.spending_centavos === null;
              return (
                <div className="amount-row" key={point.month}>
                  <span>{monthLabel(point.month)}</span>
                  {isMissing ? (
                    <span className="missing-label">Sem fatura aceita</span>
                  ) : (
                    <div className="history-actions">
                      <button
                        type="button"
                        className="text-button"
                        aria-pressed={activePoint?.month === point.month}
                        onClick={() => setInspectedMonth(point.month)}
                      >
                        Resumo
                      </button>
                      <button
                        type="button"
                        className="text-button"
                        onClick={() => openMonth(point.month)}
                      >
                        {money(point.spending_centavos!)} →
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </section>

          {activePoint && (
            <>
              <div className="history-breakdown-header">
                <h2>Resumo de {monthLabel(activePoint.month)}</h2>
                <button
                  type="button"
                  className="text-button"
                  onClick={() => openMonth(activePoint.month)}
                >
                  Abrir mês em detalhe →
                </button>
              </div>
              <div className="breakdowns">
                <BreakdownList title="Por categoria" items={activePoint.categories} />
                <BreakdownList title="Por titular" items={activePoint.cardholders} />
              </div>
            </>
          )}
        </>
      )}
    </>
  );
}
