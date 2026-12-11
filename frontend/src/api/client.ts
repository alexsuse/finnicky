import type { components } from './schema';

export type Breakdown = components['schemas']['Breakdown'];
export type MonthPoint = components['schemas']['MonthPoint'];
export type MonthlyDetail = components['schemas']['MonthlyDetail'];
export type MonthlyHistory = components['schemas']['MonthlyHistory'];
export type TransactionView = components['schemas']['TransactionView'];

export async function get<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) {
    throw new Error(response.status === 404
      ? 'Nenhuma fatura disponível para este mês.'
      : 'Não foi possível carregar os dados. Verifique o servidor e tente novamente.');
  }
  return response.json() as Promise<T>;
}
