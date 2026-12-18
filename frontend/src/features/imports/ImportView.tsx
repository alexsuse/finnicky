import { useEffect, useId, useState } from 'react';
import { type QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, get, post, postRaw } from '../../api/client';
import type { components } from '../../api/schema';

const labels = {
  accepted: 'Aceita',
  needs_review: 'Requer revisão',
  duplicate: 'Duplicada',
  failed: 'Falhou',
};

type ImportFile = components['schemas']['ImportFile'];
type ImportResult = components['schemas']['ImportResult'];
type ImportCapabilities = components['schemas']['ImportCapabilities'];
type DocumentKind = NonNullable<ImportFile['document_kind']>;

/** Open a month in the view matching the document: Extrato for bank statements. */
export type OpenImportedMonth = (month: string, kind: DocumentKind) => void;

const kindLabels: Record<DocumentKind, string> = {
  card_bill: 'Fatura do cartão',
  bank_statement: 'Extrato da conta',
};

function isOfx(file: File): boolean {
  return /\.ofx$/i.test(file.name) || /ofx/i.test(file.type);
}

interface UploadOutcome {
  name: string;
  result?: ImportResult;
  error?: string;
}

function megabytes(bytes: number): string {
  return `${Math.floor(bytes / (1024 * 1024))} MB`;
}

function uploadErrorMessage(error: unknown, maxBytes: number): string {
  if (error instanceof ApiError) {
    if (error.status === 409) {
      return 'Outra importação está em andamento. Tente novamente em instantes.';
    }
    if (error.status === 413) return `O arquivo excede o limite de ${megabytes(maxBytes)}.`;
    if (error.status === 415) return 'Envie apenas faturas em PDF ou extratos em OFX.';
    if (error.status === 401) return error.message;
    if (error.status === 403) return 'Sessão inválida. Recarregue a página e tente novamente.';
  }
  return 'Não foi possível enviar o arquivo. Verifique o servidor e tente novamente.';
}

function ImportFiles({ files, openMonth }: {
  files: ImportFile[];
  openMonth: OpenImportedMonth;
}) {
  return (
    <ul className="import-files">
      {files.map((file, index) => {
        const kind = file.document_kind ?? null;
        const bank = kind === 'bank_statement';
        const months = file.report_months.length > 0
          ? file.report_months
          : file.report_month ? [file.report_month] : [];
        return (
          <li key={`${file.source_document_id ?? file.filename}-${index}`}>
            <strong>{file.filename}</strong>{' '}
            <span className={`import-status import-status-${file.status}`}>
              {labels[file.status]}
            </span>
            {kind && <> · {kindLabels[kind]}</>}
            {months.length > 0 && (
              <span className="month-links">
                {months.map((month) => (
                  <button key={month} type="button"
                    onClick={() => openMonth(month, kind ?? 'card_bill')}>
                    {bank ? `Ver extrato ${month}` : `Ver mês ${month}`}
                  </button>
                ))}
              </span>
            )}
            {file.source_document_id && (
              <p><a href={`/api/source-documents/${file.source_document_id}/download`}>
                {bank ? 'Baixar OFX original' : 'Baixar PDF original'}
              </a></p>
            )}
            {file.warnings.length > 0 && (
              <ul className="import-warnings" aria-label="Avisos">{file.warnings.map((warning, index) => (
                <li key={index}>
                  {warning.source_page && `Página ${warning.source_page} · `}
                  {warning.message}
                </li>
              ))}</ul>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function UploadSection({ capabilities, openMonth, onImported }: {
  capabilities: ImportCapabilities;
  openMonth: OpenImportedMonth;
  onImported: () => void;
}) {
  const inputId = useId();
  const [selected, setSelected] = useState<File[]>([]);
  const [inputKey, setInputKey] = useState(0);
  const [outcomes, setOutcomes] = useState<UploadOutcome[]>([]);
  const [progress, setProgress] = useState<{ current: number; total: number } | null>(null);

  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      const results: UploadOutcome[] = [];
      setOutcomes([]);
      for (const [index, file] of files.entries()) {
        setProgress({ current: index + 1, total: files.length });
        let outcome: UploadOutcome;
        if (file.size > capabilities.max_file_bytes) {
          outcome = {
            name: file.name,
            error: `O arquivo excede o limite de ${megabytes(capabilities.max_file_bytes)}.`,
          };
        } else {
          try {
            const result = await postRaw<ImportResult>('/api/import-uploads', file, {
              'Content-Type': isOfx(file) ? 'application/x-ofx' : 'application/pdf',
              'X-Upload-Filename': encodeURIComponent(file.name),
            });
            outcome = { name: file.name, result };
          } catch (error) {
            outcome = {
              name: file.name,
              error: uploadErrorMessage(error, capabilities.max_file_bytes),
            };
            if (error instanceof ApiError && error.status === 401) {
              results.push(outcome);
              setOutcomes([...results]);
              break;
            }
          }
        }
        results.push(outcome);
        setOutcomes([...results]);
      }
      return results;
    },
    onSettled: () => {
      setProgress(null);
      setSelected([]);
      setInputKey((key) => key + 1);
      onImported();
    },
  });

  const files = outcomes.flatMap((outcome) => outcome.result?.files ?? []);
  const failures = outcomes.filter((outcome) => outcome.error
    || (outcome.result && outcome.result.status !== 'completed'));

  return (
    <section aria-labelledby={`${inputId}-heading`}>
      <h2 id={`${inputId}-heading`}>Enviar faturas (PDF) e extratos (OFX)</h2>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (selected.length > 0 && !upload.isPending) upload.mutate(selected);
        }}
      >
        <label htmlFor={inputId}>Arquivos PDF das faturas ou OFX dos extratos</label>{' '}
        <input
          key={inputKey}
          id={inputId}
          type="file"
          accept="application/pdf,.pdf,application/x-ofx,.ofx"
          multiple
          disabled={upload.isPending}
          aria-describedby={`${inputId}-hint`}
          onChange={(event) => setSelected(Array.from(event.currentTarget.files ?? []))}
        />
        <p id={`${inputId}-hint`} className="muted">
          Até {megabytes(capabilities.max_file_bytes)} e {capabilities.max_pages} páginas por arquivo.
          Extratos da conta corrente em OFX exportados pelo banco também são aceitos.
          Os arquivos ficam guardados no arquivo local.
        </p>
        {/* The upload is the next step once files are chosen: show it as the primary action. */}
        <button
          type="submit"
          className={selected.length > 0 ? 'primary-button' : undefined}
          disabled={selected.length === 0 || upload.isPending}
        >
          {upload.isPending
            ? 'Importando…'
            : selected.length > 1
              ? `Importar ${selected.length} arquivos selecionados`
              : selected.length === 1 && isOfx(selected[0])
                ? 'Importar extrato selecionado'
                : 'Importar PDF selecionado'}
        </button>
      </form>
      {progress && (
        <p role="status">Importando arquivo {progress.current} de {progress.total}…</p>
      )}
      {failures.length > 0 && (
        <ul role="alert" aria-label="Erros de envio" className="import-errors">
          {failures.map((outcome, index) => (
            <li key={`${outcome.name}-${index}`}>
              <strong>{outcome.name}</strong>: {outcome.error
                ?? 'A importação foi interrompida. Confira os resultados e tente novamente.'}
            </li>
          ))}
        </ul>
      )}
      {files.length > 0 && (
        <section aria-label="Resultado do envio">
          <ImportFiles files={files} openMonth={openMonth} />
        </section>
      )}
    </section>
  );
}

/** Imports can add card bills and bank statements: refresh every report built from them. */
function refreshReports(client: QueryClient) {
  for (const key of ['month', 'history', 'import-review', 'bank-month', 'overview', 'categorization']) {
    void client.invalidateQueries({ queryKey: [key] });
  }
}

export function ImportView({ openMonth }: { openMonth: OpenImportedMonth }) {
  const client = useQueryClient();
  const config = useQuery({
    queryKey: ['import-config'],
    queryFn: () => get<ImportCapabilities>('/api/import-config'),
  });
  const scan = useMutation({
    mutationFn: () => post<components['schemas']['ImportStarted']>('/api/import-runs'),
  });
  const runId = scan.data?.id;
  const result = useQuery({
    queryKey: ['import-run', runId],
    queryFn: () => get<ImportResult>(`/api/import-runs/${runId}`),
    enabled: Boolean(runId),
    refetchInterval: (query) => query.state.data?.status === 'running' ? 1000 : false,
  });
  const status = result.data?.status;
  const review = useQuery({
    queryKey: ['import-review'],
    queryFn: () => get<ImportFile[]>('/api/source-documents/review'),
  });
  useEffect(() => {
    if (status && status !== 'running') refreshReports(client);
  }, [client, runId, status]);
  const pending = scan.isPending || (Boolean(runId) && !result.isError && !status)
    || status === 'running';
  return (
    <section>
      {config.isPending && <p role="status">Carregando opções de importação…</p>}
      {config.isError && (
        <p role="alert">Não foi possível carregar as opções de importação.</p>
      )}
      {config.data && !config.data.upload && !config.data.folder_scan && (
        <p role="status">A importação de faturas não está configurada neste servidor.</p>
      )}
      {config.data?.upload && (
        <UploadSection
          capabilities={config.data}
          openMonth={openMonth}
          onImported={() => refreshReports(client)}
        />
      )}
      {config.data?.folder_scan && (
        <section aria-label="Pasta de faturas">
          <h2>Pasta de faturas</h2>
          <button type="button" disabled={pending} onClick={() => scan.mutate()}>
            {pending ? 'Verificando pasta…' : 'Verificar pasta de faturas'}
          </button>
          {scan.isError && <p role="alert">{scan.error.message}</p>}
          {result.isError && <p role="alert">{result.error.message}</p>}
          {(status === 'failed' || status === 'interrupted') && (
            <p role="alert">
              A verificação foi interrompida. Confira os resultados e tente novamente.
            </p>
          )}
          {status === 'completed' && result.data?.files.length === 0 && (
            <p role="status">Nenhum PDF encontrado.</p>
          )}
          {result.data && <ImportFiles files={result.data.files} openMonth={openMonth} />}
        </section>
      )}
      {review.isError && <p role="alert">Não foi possível carregar as faturas para revisão.</p>}
      {review.data && review.data.length > 0 && (
        <section aria-label="Faturas para revisão">
          <h2>Faturas para revisão</h2>
          <ImportFiles files={review.data} openMonth={openMonth} />
        </section>
      )}
    </section>
  );
}
