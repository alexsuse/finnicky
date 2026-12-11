import type { Breakdown } from '../api/client';
import { money } from './format';

interface BreakdownListProps {
  title: string;
  items: Breakdown[];
  emptyMessage?: string;
}

export function BreakdownList({
  title,
  items,
  emptyMessage = 'Nenhum dado disponível.',
}: BreakdownListProps) {
  return (
    <section aria-label={title}>
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p className="muted">{emptyMessage}</p>
      ) : (
        items.map((item) => (
          <div className="amount-row" key={item.id ?? 'unassigned'}>
            <span>{item.label}</span>
            <b>{money(item.amount_centavos)}</b>
          </div>
        ))
      )}
    </section>
  );
}
