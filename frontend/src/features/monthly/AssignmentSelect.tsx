import { useMutation, useQueryClient } from '@tanstack/react-query';
import { request } from '../../api/client';

export const VIRTUAL_CARD_OPTION = '__virtual_card__';
export const PRINTED_HOLDER_PREFIX = 'printed:';

function assignmentBody(field: Props['field'], id: string) {
  if (field === 'holder_id') {
    if (id === VIRTUAL_CARD_OPTION) return { holder_id: null, is_virtual: true };
    if (id.startsWith(PRINTED_HOLDER_PREFIX)) {
      return { holder_id: null, printed_holder_card_id: id.slice(PRINTED_HOLDER_PREFIX.length) };
    }
  }
  return { [field]: id || null };
}

interface Props {
  label: string;
  value: string;
  choices: { id: string; label: string }[];
  path: string;
  field: 'category_id' | 'holder_id';
  /** Called with the PATCH response once month/history data has been refreshed. */
  onSaved?: (result: unknown) => void;
}

export function AssignmentSelect({ label, value, choices, path, field, onSaved }: Props) {
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (id: string) => request<unknown>(path, {
      method: 'PATCH',
      body: assignmentBody(field, id),
    }),
    onSuccess: async (result) => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ['month'] }),
        client.invalidateQueries({ queryKey: ['history'] }),
        client.invalidateQueries({ queryKey: ['cardholders'] }),
      ]);
      onSaved?.(result);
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
