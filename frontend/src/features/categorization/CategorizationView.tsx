import { useEffect, useId, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, get, post } from '../../api/client';
import type { components } from '../../api/schema';
import { money } from '../../components/format';
import { type OwnerTreatment, ownerTreatments, treatmentLabels } from '../bank/labels';
import { MerchantPreview } from './MerchantPreview';
import { SimilarMerchantsField, useSimilarMerchants } from './SimilarMerchants';

type CategorizationQueue = components['schemas']['CategorizationQueue'];
type CategoriesResponse = components['schemas']['CategoriesResponse'];
type CategoryView = components['schemas']['CategoryView'];
type MerchantSummary = components['schemas']['MerchantSummary'];
type ClassificationRequest = components['schemas']['MerchantClassificationRequest'];
type ClassificationResult = components['schemas']['MerchantClassificationResult'];
type QueueStatus = 'pending' | 'all';

const QUEUE_LIMIT = 200;
const sourceLabels = { card: 'Cartão', bank: 'Conta' } as const;

function rows(count: number) {
  return count === 1 ? '1 lançamento' : `${count} lançamentos`;
}

export function classificationAnnouncement(result: ClassificationResult): string {
  const card = result.affected_card_transactions;
  const bank = result.affected_bank_transactions;
  const merchants = result.merchants_updated ?? 1;
  const where = merchants > 1 ? ` em ${merchants} estabelecimentos` : '';
  if (card > 0 && bank > 0) return `Aplicado a ${rows(card)} do cartão e ${bank} da conta${where}.`;
  if (card > 0) return `Aplicado a ${rows(card)} do cartão${where}.`;
  if (bank > 0) return `Aplicado a ${rows(bank)} da conta${where}.`;
  return 'Classificação salva; nenhum lançamento foi alterado.';
}

// Same identity the API uses for duplicate names: case, accents and spacing are ignored.
function sameName(a: string, b: string) {
  const key = (value: string) => value.normalize('NFKD').replace(/\p{M}/gu, '')
    .toLocaleLowerCase('pt-BR').split(/\s+/).filter(Boolean).join(' ');
  return key(a) === key(b);
}

function NewCategory({ categories, disabled, onCreated }: {
  categories: CategoryView[];
  disabled: boolean;
  onCreated: (category: CategoryView) => void;
}) {
  const inputId = useId();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [message, setMessage] = useState('');
  const create = useMutation({
    mutationFn: (value: string) => post<CategoryView>('/api/categories', { name: value }),
    onSuccess: (category) => {
      client.setQueryData<CategoriesResponse>(['categories'], (current) => current && {
        categories: [...current.categories, category]
          .sort((a, b) => a.name.localeCompare(b.name, 'pt-BR')),
      });
      void client.invalidateQueries({ queryKey: ['categories'] });
      onCreated(category);
      setMessage(`Categoria “${category.name}” criada e selecionada.`);
      setName('');
      setOpen(false);
    },
    onError: (error) => setMessage(error instanceof ApiError && error.status === 409
      ? 'Já existe uma categoria com esse nome.'
      : 'Não foi possível criar a categoria.'),
  });

  const submit = () => {
    const value = name.trim();
    if (!value || create.isPending) return;
    const existing = categories.find((item) => sameName(item.name, value));
    if (existing) {
      onCreated(existing);
      setMessage(`A categoria “${existing.name}” já existe e foi selecionada.`);
      setName('');
      setOpen(false);
      return;
    }
    create.mutate(value);
  };

  return (
    <div className="new-category">
      {open ? (
        <>
          <label htmlFor={inputId}>Nome da nova categoria</label>
          <div className="new-category-row">
            <input id={inputId} value={name} maxLength={100} autoFocus
              disabled={disabled || create.isPending}
              onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') { event.preventDefault(); submit(); }
                if (event.key === 'Escape') { event.preventDefault(); setOpen(false); }
              }} />
            <button type="button" disabled={disabled || create.isPending || !name.trim()}
              onClick={submit}>
              {create.isPending ? 'Criando…' : 'Criar categoria'}
            </button>
            <button type="button" disabled={create.isPending}
              onClick={() => { setOpen(false); setName(''); }}>
              Cancelar
            </button>
          </div>
        </>
      ) : (
        <button type="button" className="link-button" disabled={disabled}
          onClick={() => { setOpen(true); setMessage(''); }}>
          + Nova categoria
        </button>
      )}
      <p role="status" className="hint">{message}</p>
    </div>
  );
}

function MerchantForm({ merchant, categories, onSaved, onSkip }: {
  merchant: MerchantSummary;
  categories: CategoriesResponse['categories'];
  onSaved: (result: ClassificationResult) => Promise<void>;
  onSkip: () => void;
}) {
  const formId = useId();
  const hasBank = merchant.sources.includes('bank');
  const known = (id: string) => categories.some((item) => item.id === id);
  const [category, setCategory] = useState(known(merchant.category_id) ? merchant.category_id : '');
  const [treatment, setTreatment] = useState<OwnerTreatment | null>(merchant.treatment);
  const similar = useSimilarMerchants(merchant.merchant_key);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [suggested, setSuggested] = useState(false);
  const initialized = useRef(false);
  // Once per merchant: tick exact variants, and pre-fill the suggestion for a pending
  // merchant the owner has not touched yet.
  useEffect(() => {
    if (initialized.current || !similar.data) return;
    initialized.current = true;
    setSelected(new Set(similar.data.merchants
      .filter((item) => item.preselected).map((item) => item.merchant_key)));
    const suggestion = similar.data.suggestion;
    if (!merchant.reviewed && suggestion && known(suggestion.category_id)) {
      setCategory((current) => current || suggestion.category_id);
      if (hasBank && suggestion.treatment) setTreatment(suggestion.treatment);
      setSuggested(true);
    }
  });
  const save = useMutation({
    mutationFn: () => {
      const body: ClassificationRequest = { merchant_key: merchant.merchant_key };
      if (category) body.category_id = category;
      if (hasBank && treatment) body.treatment = treatment;
      if (selected.size > 0) body.also_merchant_keys = [...selected];
      return post<ClassificationResult>('/api/merchant-classifications', body);
    },
    onSuccess: onSaved,
  });

  return (
    <section aria-labelledby={`${formId}-title`} className="merchant-card">
      <h2 id={`${formId}-title`}>{merchant.description}</h2>
      <dl className="merchant-facts">
        <div>
          <dt>Origem</dt>
          <dd>{merchant.sources.map((source) => sourceLabels[source]).join(' e ')}</dd>
        </div>
        <div>
          <dt>Lançamentos</dt>
          <dd>{merchant.transaction_count}</dd>
        </div>
        <div>
          <dt>Total</dt>
          <dd>{money(merchant.total_centavos)}</dd>
        </div>
        <div>
          <dt>Categoria atual</dt>
          <dd>{merchant.category}</dd>
        </div>
        <div>
          <dt>Situação</dt>
          <dd>{merchant.reviewed ? 'Já categorizado' : 'Pendente'}</dd>
        </div>
      </dl>
      <MerchantPreview merchantKey={merchant.merchant_key} />
      {suggested && similar.data?.suggestion && (
        <p className="suggestion" role="note">
          Sugestão: <strong>{similar.data.suggestion.category}</strong>
          {similar.data.suggestion.treatment && hasBank
            ? ` (${treatmentLabels[similar.data.suggestion.treatment]})` : ''}
          , como você categorizou “{similar.data.suggestion.based_on_description}”.
        </p>
      )}
      <form className="merchant-form" onSubmit={(event) => {
        event.preventDefault();
        if (!save.isPending && (category || (hasBank && treatment))) save.mutate();
      }}>
        <label>
          Categoria
          <select value={category} disabled={save.isPending}
            onChange={(event) => setCategory(event.target.value)}>
            {!category && <option value="">Escolha uma categoria</option>}
            {categories.map((item) => (
              <option key={item.id} value={item.id}>{item.name}</option>
            ))}
          </select>
        </label>
        <NewCategory categories={categories} disabled={save.isPending}
          onCreated={(created) => setCategory(created.id)} />
        {hasBank && (
          <fieldset className="treatment-choice" disabled={save.isPending}>
            <legend>Tratamento na conta</legend>
            {ownerTreatments.map((value) => (
              <label key={value} className="radio">
                <input type="radio" name={`${formId}-treatment`} value={value}
                  checked={treatment === value} onChange={() => setTreatment(value)} />
                {treatmentLabels[value]}
              </label>
            ))}
            <small>
              Pagamentos de fatura são identificados automaticamente e não mudam.
            </small>
          </fieldset>
        )}
        {similar.data && (
          <SimilarMerchantsField data={similar.data} selected={selected}
            disabled={save.isPending}
            onToggle={(key, checked) => setSelected((current) => {
              const next = new Set(current);
              if (checked) next.add(key); else next.delete(key);
              return next;
            })} />
        )}
        <div className="form-actions">
          <button type="submit" className="primary-button"
            disabled={save.isPending || (!category && !(hasBank && treatment))}>
            {save.isPending ? 'Salvando…' : 'Salvar e avançar'}
          </button>
          <button type="button" disabled={save.isPending} onClick={onSkip}>Pular</button>
        </div>
        {save.isError && <p role="alert">{save.error.message}</p>}
      </form>
    </section>
  );
}

export function CategorizationView() {
  const client = useQueryClient();
  const [status, setStatus] = useState<QueueStatus>('pending');
  // Merchants skipped or saved in this pass; the current one is the first not passed.
  const [passed, setPassed] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState('');
  const categories = useQuery({
    queryKey: ['categories'],
    queryFn: () => get<CategoriesResponse>('/api/categories'),
  });
  const queue = useQuery({
    queryKey: ['categorization', status],
    queryFn: () => get<CategorizationQueue>(
      `/api/categorization/merchants?status=${status}&limit=${QUEUE_LIMIT}`,
    ),
  });

  function switchStatus(value: QueueStatus) {
    setStatus(value);
    setPassed([]);
    setSelected(null);
  }

  function pass(key: string) {
    setPassed((keys) => keys.includes(key) ? keys : [...keys, key]);
    setSelected(null);
  }

  async function saved(merchant: MerchantSummary, result: ClassificationResult) {
    setAnnouncement(classificationAnnouncement(result));
    pass(merchant.merchant_key);
    await Promise.all([
      client.invalidateQueries({ queryKey: ['categorization'] }),
      client.invalidateQueries({ queryKey: ['merchant-transactions'] }),
      client.invalidateQueries({ queryKey: ['merchant-similar'] }),
      client.invalidateQueries({ queryKey: ['month'] }),
      client.invalidateQueries({ queryKey: ['history'] }),
      client.invalidateQueries({ queryKey: ['overview'] }),
      client.invalidateQueries({ queryKey: ['bank-month'] }),
    ]);
  }

  const merchants = queue.data?.merchants ?? [];
  const current = (selected && merchants.find((item) => item.merchant_key === selected))
    || merchants.find((item) => !passed.includes(item.merchant_key));
  const total = queue.data ? queue.data.pending_count + queue.data.reviewed_count : 0;

  return (
    <>
      <div className="filters" role="group" aria-label="Estabelecimentos exibidos">
        <button type="button" aria-pressed={status === 'pending'}
          onClick={() => switchStatus('pending')}>
          Pendentes
        </button>
        <button type="button" aria-pressed={status === 'all'}
          onClick={() => switchStatus('all')}>
          Todos
        </button>
      </div>

      <p role="status" aria-live="polite" className="announcement">{announcement}</p>

      {queue.isPending && <p role="status">Carregando estabelecimentos…</p>}
      {queue.isError && <p role="alert">{queue.error.message}</p>}
      {categories.isError && <p role="alert">Não foi possível carregar as categorias.</p>}

      {queue.data && (
        <>
          <section aria-label="Progresso da categorização">
            <label className="progress-label">
              {queue.data.reviewed_count} de {total} estabelecimentos categorizados
              <progress max={Math.max(total, 1)} value={queue.data.reviewed_count} />
            </label>
            {queue.data.merchants.length < (status === 'pending'
              ? queue.data.pending_count
              : total) && (
              <small>
                Mostrando os {queue.data.merchants.length} de maior valor.
              </small>
            )}
          </section>

          {current && categories.data ? (
            <MerchantForm key={`${status}-${current.merchant_key}`} merchant={current}
              categories={categories.data.categories}
              onSaved={(result) => saved(current, result)}
              onSkip={() => pass(current.merchant_key)} />
          ) : !current && (
            <section aria-label="Fila concluída">
              <p className="muted">
                {merchants.length === 0
                  ? status === 'pending'
                    ? 'Todos os estabelecimentos já foram categorizados.'
                    : 'Nenhum estabelecimento encontrado.'
                  : 'Você passou por todos os estabelecimentos desta lista.'}
              </p>
              {passed.length > 0 && merchants.length > 0 && (
                <button type="button" onClick={() => setPassed([])}>
                  Recomeçar a lista
                </button>
              )}
            </section>
          )}

          {merchants.length > 0 && (
            <section aria-label="Fila de estabelecimentos">
              <h2>{status === 'pending' ? 'Pendentes' : 'Todos'} por valor total</h2>
              <ol className="merchant-queue">
                {merchants.map((item) => (
                  <li key={item.merchant_key} className="amount-row">
                    <button type="button" className="text-button"
                      aria-current={item.merchant_key === current?.merchant_key ? 'true' : undefined}
                      onClick={() => setSelected(item.merchant_key)}>
                      {item.description}
                    </button>
                    <span>
                      <b>{money(item.total_centavos)}</b>
                      <small>
                        {item.sources.map((source) => sourceLabels[source]).join(' e ')}
                        {' · '}{rows(item.transaction_count)}
                        {passed.includes(item.merchant_key) ? ' · visto' : ''}
                      </small>
                    </span>
                  </li>
                ))}
              </ol>
            </section>
          )}
        </>
      )}
    </>
  );
}
