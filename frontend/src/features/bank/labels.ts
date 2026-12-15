import { ApiError } from '../../api/client';
import type { components } from '../../api/schema';

export type BankTreatment = components['schemas']['BankTransactionView']['treatment'];
/** Treatments the owner may set; card payments are detected, never chosen (D15). */
export type OwnerTreatment = Exclude<BankTreatment, 'card_payment'>;

export const treatmentLabels: Record<BankTreatment, string> = {
  expense: 'Despesa',
  income: 'Receita',
  transfer: 'Transferência',
  card_payment: 'Pagamento de fatura',
};

export const ownerTreatments: OwnerTreatment[] = ['expense', 'income', 'transfer'];

/** Format an ISO date (YYYY-MM-DD, optionally with a time) as pt-BR without timezone shifts. */
export function formatDate(value: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : value;
}

/** A 404 means the month has no data; replace the client's card-bill wording. */
export function missingMonthMessage(error: Error, notFound: string): string {
  return error instanceof ApiError && error.status === 404 ? notFound : error.message;
}
