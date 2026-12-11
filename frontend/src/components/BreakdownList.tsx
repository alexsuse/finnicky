import type { Breakdown } from '../api/client';
import { money } from './format';

interface BreakdownListProps {
  title: string;
  items: Breakdown[];
  emptyMessage?: string;
  onSelect?: (id: string) => void;
}

export function BreakdownList({
  title,
  items,
  emptyMessage = 'Nenhum dado disponível.',
  onSelect,
}: BreakdownListProps) {
  return (
    <section aria-label={title}>
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p className="muted">{emptyMessage}</p>
      ) : (
        items.map((item) => {
          const id = item.id;
          return (
            <div className="amount-row" key={id ?? 'unassigned'}>
              {onSelect && id
                ? <button type="button" onClick={() => onSelect(id)}>{item.label}</button>
                : <span>{item.label}</span>}
              <b>{money(item.amount_centavos)}</b>
            </div>
          );
        })
      )}
    </section>
  );
}
