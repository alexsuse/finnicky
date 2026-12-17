import { useQuery } from '@tanstack/react-query';
import { post } from '../../api/client';
import type { components } from '../../api/schema';
import { money } from '../../components/format';

export type SimilarMerchantsResponse = components['schemas']['SimilarMerchants'];

const sourceLabels = { card: 'Cartão', bank: 'Conta' } as const;

export function useSimilarMerchants(merchantKey: string) {
  return useQuery({
    queryKey: ['merchant-similar', merchantKey],
    queryFn: () => post<SimilarMerchantsResponse>(
      '/api/merchant-similar', { merchant_key: merchantKey, limit: 100 },
    ),
  });
}

function match(score: number): string {
  if (score >= 1) return 'mesmo nome';
  if (score >= 0.95) return 'nome contido';
  return 'nome parecido';
}

/** Similar merchants the owner can include in the same choice; nothing is applied unticked. */
export function SimilarMerchantsField({ data, selected, onToggle, disabled }: {
  data: SimilarMerchantsResponse;
  selected: ReadonlySet<string>;
  onToggle: (key: string, checked: boolean) => void;
  disabled: boolean;
}) {
  if (data.merchants.length === 0) return null;
  return (
    <fieldset className="similar-merchants" disabled={disabled}>
      <legend>Aplicar também a estabelecimentos semelhantes</legend>
      <small>
        Variações do mesmo nome já vêm marcadas. Confira e desmarque o que não for o mesmo
        lugar ou a mesma pessoa.
      </small>
      <ul>
        {data.merchants.map((item) => (
          <li key={item.merchant_key}>
            <label className="checkbox">
              <input type="checkbox" checked={selected.has(item.merchant_key)}
                onChange={(event) => onToggle(item.merchant_key, event.target.checked)} />
              <span>
                <strong>{item.description}</strong>
                <small className="row-notes">
                  {[
                    match(item.score),
                    item.sources.map((source) => sourceLabels[source]).join(' e '),
                    item.transaction_count === 1 ? '1 lançamento' : `${item.transaction_count} lançamentos`,
                    money(item.total_centavos),
                    item.reviewed ? `já em ${item.category}` : 'pendente',
                  ].join(' · ')}
                </small>
              </span>
            </label>
          </li>
        ))}
      </ul>
    </fieldset>
  );
}
