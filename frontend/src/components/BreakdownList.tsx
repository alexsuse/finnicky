import type { Breakdown } from '../api/client';
import { money } from './format';

interface BreakdownListProps {
  title: string;
  items: Breakdown[];
  emptyMessage?: string;
  onSelect?: (id: string) => void;
}

/** The rows of a breakdown, without their surrounding section. */
export function BreakdownRows({
  items,
  emptyMessage = 'Nenhum dado disponível.',
  onSelect,
}: Omit<BreakdownListProps, 'title'>) {
  if (items.length === 0) return <p className="muted">{emptyMessage}</p>;
  return (
    <>
      {items.map((item) => {
        const id = item.id;
        return (
          <div className="amount-row" key={id ?? 'unassigned'}>
            {onSelect && id
              ? <button type="button" onClick={() => onSelect(id)}>{item.label}</button>
              : <span>{item.label}</span>}
            <b>{money(item.amount_centavos)}</b>
          </div>
        );
      })}
    </>
  );
}

export function BreakdownList({ title, ...rows }: BreakdownListProps) {
  return (
    <section aria-label={title}>
      <h2>{title}</h2>
      <BreakdownRows {...rows} />
    </section>
  );
}
