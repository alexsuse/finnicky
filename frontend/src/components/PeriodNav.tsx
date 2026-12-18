import { type MonthRange, monthCount, presets, shiftMonth, shiftPeriod } from './period';

export type SelectionMode = 'month' | 'period';

interface PeriodNavProps {
  monthLabel: string;
  /** Views that support periods show the Mês | Período toggle. */
  allowPeriod: boolean;
  mode: SelectionMode;
  setMode: (mode: SelectionMode) => void;
  month: string;
  setMonth: (month: string) => void;
  range: MonthRange;
  setRange: (range: MonthRange) => void;
  /** Latest month with data; presets count back from it. */
  anchor: string;
}

export function PeriodNav({
  monthLabel,
  allowPeriod,
  mode,
  setMode,
  month,
  setMonth,
  range,
  setRange,
  anchor,
}: PeriodNavProps) {
  const periodMode = allowPeriod && mode === 'period';
  const length = monthCount(range);

  return (
    <div className="period-nav">
      {allowPeriod && (
        <div className="mode-toggle" role="group" aria-label="Mês ou período">
          <button type="button" aria-pressed={!periodMode} onClick={() => setMode('month')}>
            Mês
          </button>
          <button type="button" aria-pressed={periodMode} onClick={() => setMode('period')}>
            Período
          </button>
        </div>
      )}

      {periodMode ? (
        <>
          <div className="month-nav" role="group" aria-label="Navegação entre períodos">
            <button type="button" aria-label="Período anterior"
              onClick={() => setRange(shiftPeriod(range, -1))}>
              ‹
            </button>
            <label>
              De
              <input type="month" value={range.from} max={range.to}
                onChange={(e) => {
                  const from = e.target.value;
                  if (from) setRange({ from, to: from > range.to ? from : range.to });
                }} />
            </label>
            <label>
              Até
              <input type="month" value={range.to} min={range.from}
                onChange={(e) => {
                  const to = e.target.value;
                  if (to) setRange({ from: to < range.from ? to : range.from, to });
                }} />
            </label>
            <button type="button" aria-label="Próximo período"
              onClick={() => setRange(shiftPeriod(range, 1))}>
              ›
            </button>
          </div>
          <div className="preset-chips" role="group" aria-label="Períodos sugeridos">
            {presets(anchor).map((preset) => (
              <button key={preset.id} type="button" className="chip"
                aria-pressed={preset.from === range.from && preset.to === range.to}
                onClick={() => setRange({ from: preset.from, to: preset.to })}>
                {preset.label}
              </button>
            ))}
            <span className="muted" aria-live="polite">
              {length === 1 ? '1 mês' : `${length} meses`}
            </span>
          </div>
        </>
      ) : (
        <div className="month-nav" role="group" aria-label="Navegação entre meses">
          <button type="button" aria-label="Mês anterior" disabled={!month}
            onClick={() => setMonth(shiftMonth(month, -1))}>
            ‹
          </button>
          <label>
            {monthLabel}
            <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} />
          </label>
          <button type="button" aria-label="Próximo mês" disabled={!month}
            onClick={() => setMonth(shiftMonth(month, 1))}>
            ›
          </button>
        </div>
      )}
    </div>
  );
}
