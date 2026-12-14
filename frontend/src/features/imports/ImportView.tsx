import { useEffect, useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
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
    if (error.status === 415) return 'Envie apenas arquivos PDF.';
    if (error.status === 401) return error.message;
    if (error.status === 403) return 'Sessão inválida. Recarregue a página e tente novamente.';
  }
  return 'Não foi possível enviar o arquivo. Verifique o servidor e tente novamente.';
}

function ImportFiles({ files, openMonth }: {
  files: ImportFile[];
  openMonth: (month: string) => void;
}) {
  return (
    <ul>
      {files.map((file, index) => {
        const month = file.report_month;
        return (
          <li key={`${file.source_document_id ?? file.filename}-${index}`}>
            <strong>{file.filename}</strong> · {labels[file.status]}
            {month && <button type="button" onClick={() => openMonth(month)}>
              Ver mês {month}
            </button>}
            {file.source_document_id && (
              <p><a href={`/api/source-documents/${file.source_document_id}/download`}>
                Baixar PDF original
              </a></p>
            )}
            {file.warnings.length > 0 && (
              <ul>{file.warnings.map((warning, index) => (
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
  openMonth: (month: string) => void;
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
              'Content-Type': 'application/pdf',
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
      <h2 id={`${inputId}-heading`}>Enviar faturas em PDF</h2>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (selected.length > 0 && !upload.isPending) upload.mutate(selected);
        }}
      >
        <label htmlFor={inputId}>Arquivos PDF das faturas</label>{' '}
        <input
          key={inputKey}
          id={inputId}
          type="file"
          accept="application/pdf,.pdf"
          multiple
          disabled={upload.isPending}
          aria-describedby={`${inputId}-hint`}
          onChange={(event) => setSelected(Array.from(event.currentTarget.files ?? []))}
        />
        <p id={`${inputId}-hint`}>
          Até {megabytes(capabilities.max_file_bytes)} e {capabilities.max_pages} páginas por arquivo.
          Os PDFs ficam guardados no arquivo local.
        </p>
        <button type="submit" disabled={selected.length === 0 || upload.isPending}>
          {upload.isPending
            ? 'Importando…'
            : selected.length > 1
              ? `Importar ${selected.length} PDFs selecionados`
              : 'Importar PDF selecionado'}
        </button>
      </form>
      {progress && (
        <p role="status">Importando arquivo {progress.current} de {progress.total}…</p>
      )}
      {failures.length > 0 && (
        <ul role="alert" aria-label="Erros de envio">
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

export function ImportView({ openMonth }: { openMonth: (month: string) => void }) {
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
  const refreshReports = () => {
    void client.invalidateQueries({ queryKey: ['month'] });
    void client.invalidateQueries({ queryKey: ['history'] });
    void client.invalidateQueries({ queryKey: ['import-review'] });
  };
  useEffect(() => {
    if (status && status !== 'running') {
      void client.invalidateQueries({ queryKey: ['month'] });
      void client.invalidateQueries({ queryKey: ['history'] });
      void client.invalidateQueries({ queryKey: ['import-review'] });
    }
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
          onImported={refreshReports}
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
