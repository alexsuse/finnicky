import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { post } from '../../api/client';

export function CatalogForm() {
  const [catalog, setCatalog] = useState('categories');
  const [name, setName] = useState('');
  const client = useQueryClient();
  const create = useMutation({
    mutationFn: () => post(`/api/${catalog}`, { name }),
    onSuccess: async () => {
      setName('');
      await client.invalidateQueries({ queryKey: [catalog] });
    },
  });
  return (
    <form className="filters" onSubmit={(event) => {
      event.preventDefault();
      create.mutate();
    }}>
      <label>Novo cadastro
        <select value={catalog} disabled={create.isPending}
          onChange={(event) => setCatalog(event.target.value)}>
          <option value="categories">Categoria</option>
          <option value="cardholders">Titular</option>
        </select>
      </label>
      <label>Nome
        <input value={name} required maxLength={100} disabled={create.isPending}
          onChange={(event) => setName(event.target.value)} />
      </label>
      <button disabled={create.isPending || !name.trim()}>Adicionar</button>
      {create.isError && <span role="alert">{create.error.message}</span>}
    </form>
  );
}
