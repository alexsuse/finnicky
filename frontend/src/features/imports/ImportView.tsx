import { useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { get, post } from '../../api/client';
import type { components } from '../../api/schema';

const labels = {
  accepted: 'Aceita',
  needs_review: 'Requer revisão',
  duplicate: 'Duplicada',
  failed: 'Falhou',
};

type ImportFile = components['schemas']['ImportFile'];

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

export function ImportView({ openMonth }: { openMonth: (month: string) => void }) {
  const client = useQueryClient();
  const scan = useMutation({
    mutationFn: () => post<components['schemas']['ImportStarted']>('/api/import-runs'),
  });
  const runId = scan.data?.id;
  const result = useQuery({
    queryKey: ['import-run', runId],
    queryFn: () => get<components['schemas']['ImportResult']>(`/api/import-runs/${runId}`),
    enabled: Boolean(runId),
    refetchInterval: (query) => query.state.data?.status === 'running' ? 1000 : false,
  });
  const status = result.data?.status;
  const review = useQuery({
    queryKey: ['import-review'],
    queryFn: () => get<ImportFile[]>('/api/source-documents/review'),
  });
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
      <button type="button" disabled={pending} onClick={() => scan.mutate()}>
        {pending ? 'Verificando pasta…' : 'Verificar pasta de faturas'}
      </button>
      {scan.isError && <p role="alert">{scan.error.message}</p>}
      {result.isError && <p role="alert">{result.error.message}</p>}
      {(status === 'failed' || status === 'interrupted') && (
        <p role="alert">A verificação foi interrompida. Confira os resultados e tente novamente.</p>
      )}
      {status === 'completed' && result.data?.files.length === 0 && (
        <p role="status">Nenhum PDF encontrado.</p>
      )}
      {result.data && <ImportFiles files={result.data.files} openMonth={openMonth} />}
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
