import { useQuery } from '@tanstack/react-query';
import { post } from '../../api/client';
import type { components } from '../../api/schema';
import { money, monthLabel } from '../../components/format';
import { formatDate, treatmentLabels } from '../bank/labels';

type MerchantTransactions = components['schemas']['MerchantTransactions'];
type Row = MerchantTransactions['transactions'][number];

const PREVIEW_LIMIT = 50;

/** Money leaving is negative for both sources: card amounts are spending, so flip them. */
function signedAmount(row: Row): number {
  return row.source === 'card' ? -row.amount_centavos : row.amount_centavos;
}

function when(row: Row): string {
  if (row.occurred_on) return formatDate(row.occurred_on);
  return `${row.raw_date} (fatura de ${monthLabel(row.report_month)})`;
}

function origin(row: Row): string {
  const base = row.source === 'card' ? 'Cartão' : 'Conta';
  return row.last4 ? `${base} ••${row.last4}` : base;
}

function notes(row: Row): string {
  const parts: string[] = [];
  if (row.installment_current && row.installment_total) {
    parts.push(`parcela ${row.installment_current}/${row.installment_total}`);
  }
  if (row.treatment) parts.push(treatmentLabels[row.treatment]);
  if (!row.in_reports) parts.push('em revisão');
  return parts.join(' · ');
}

/** The rows a merchant-wide classification will change, with dates for context. */
export function MerchantPreview({ merchantKey }: { merchantKey: string }) {
  const preview = useQuery({
    queryKey: ['merchant-transactions', merchantKey],
    queryFn: () => post<MerchantTransactions>(
      '/api/merchant-transactions', { merchant_key: merchantKey, limit: PREVIEW_LIMIT },
    ),
  });

  if (preview.isPending) return <p className="hint">Carregando lançamentos…</p>;
  if (preview.isError) {
    return <p role="alert">Não foi possível carregar os lançamentos deste estabelecimento.</p>;
  }
  const { transactions, total_count: total } = preview.data;
  return (
    <details className="merchant-preview" open>
      <summary>
        {total === 1 ? 'O lançamento afetado' : `Os ${total} lançamentos afetados`}
      </summary>
      <div className="table-scroll">
        <table>
          <caption className="visually-hidden">Lançamentos deste estabelecimento</caption>
          <thead>
            <tr>
              <th scope="col">Data</th>
              <th scope="col">Descrição</th>
              <th scope="col">Origem</th>
              <th scope="col">Categoria atual</th>
              <th scope="col" className="amount">Valor</th>
            </tr>
          </thead>
          <tbody>
            {transactions.map((row) => (
              <tr key={`${row.source}-${row.id}`}>
                <td>{when(row)}</td>
                <td>
                  {row.description}
                  {notes(row) && <small className="row-notes">{notes(row)}</small>}
                </td>
                <td>{origin(row)}</td>
                <td>{row.category}</td>
                <td className="amount">{money(signedAmount(row))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {total > transactions.length && (
        <p className="hint">Mostrando os {transactions.length} mais recentes de {total}.</p>
      )}
    </details>
  );
}
