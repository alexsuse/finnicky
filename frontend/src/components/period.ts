/** Month keys (YYYY-MM) and periods of months (D23). */

export interface MonthRange {
  from: string;
  to: string;
}

/** Same bound as the API: a period has at most 120 months. */
export const MAX_PERIOD_MONTHS = 120;

function index(month: string): number {
  const [year, monthNumber] = month.split('-').map(Number);
  return year * 12 + (monthNumber - 1);
}

function key(value: number): string {
  return `${String(Math.floor(value / 12)).padStart(4, '0')}-${String((value % 12) + 1).padStart(2, '0')}`;
}

/** Move a YYYY-MM month key by whole months, across year boundaries. */
export function shiftMonth(month: string, delta: number): string {
  return key(index(month) + delta);
}

/** Number of months in an inclusive range. */
export function monthCount({ from, to }: MonthRange): number {
  return index(to) - index(from) + 1;
}

/** Shift a period by its own length (‹ › in period mode). */
export function shiftPeriod(range: MonthRange, direction: -1 | 1): MonthRange {
  const length = monthCount(range) * direction;
  return { from: shiftMonth(range.from, length), to: shiftMonth(range.to, length) };
}

export interface Preset extends MonthRange {
  id: string;
  label: string;
}

/** Presets anchored to the latest month with data, not today's date. */
export function presets(anchor: string): Preset[] {
  const year = anchor.slice(0, 4);
  const lastYear = String(Number(year) - 1).padStart(4, '0');
  return [
    { id: '3m', label: 'Últimos 3 meses', from: shiftMonth(anchor, -2), to: anchor },
    { id: '6m', label: 'Últimos 6 meses', from: shiftMonth(anchor, -5), to: anchor },
    { id: '12m', label: 'Últimos 12 meses', from: shiftMonth(anchor, -11), to: anchor },
    { id: 'ytd', label: 'Este ano', from: `${year}-01`, to: anchor },
    { id: 'last-year', label: 'Ano passado', from: `${lastYear}-01`, to: `${lastYear}-12` },
  ];
}

const shortMonth = new Intl.DateTimeFormat('pt-BR', {
  month: 'short',
  year: 'numeric',
  timeZone: 'UTC',
});

export function shortMonthLabel(month: string): string {
  return shortMonth.format(new Date(`${month}-01T12:00:00Z`)).replace('.', '');
}

export function periodLabel(range: MonthRange): string {
  return range.from === range.to
    ? shortMonthLabel(range.from)
    : `${shortMonthLabel(range.from)} a ${shortMonthLabel(range.to)}`;
}
