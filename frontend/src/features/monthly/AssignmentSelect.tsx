import { useMutation, useQueryClient } from '@tanstack/react-query';
import { request } from '../../api/client';

interface Props {
  label: string;
  value: string;
  choices: { id: string; label: string }[];
  path: string;
  field: 'category_id' | 'holder_id';
}

export function AssignmentSelect({ label, value, choices, path, field }: Props) {
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (id: string) => request(path, {
      method: 'PATCH',
      body: { [field]: id || null },
    }),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ['month'] }),
        client.invalidateQueries({ queryKey: ['history'] }),
      ]);
    },
  });
  return (
    <>
      <select aria-label={label} value={save.isPending ? save.variables : value}
        disabled={save.isPending} onChange={(event) => save.mutate(event.target.value)}>
        {choices.map((choice) => (
          <option key={choice.id} value={choice.id}>{choice.label}</option>
        ))}
      </select>
      {save.isError && <small role="alert">{save.error.message}</small>}
    </>
  );
}
