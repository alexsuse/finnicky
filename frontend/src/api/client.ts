import type { components } from './schema';

export type Breakdown = components['schemas']['Breakdown'];
export type ErrorResponse = components['schemas']['ErrorResponse'];
export type LoginRequest = components['schemas']['LoginRequest'];
export type LogoutResponse = components['schemas']['LogoutResponse'];
export type MonthPoint = components['schemas']['MonthPoint'];
export type MonthlyDetail = components['schemas']['MonthlyDetail'];
export type MonthlyHistory = components['schemas']['MonthlyHistory'];
export type SessionResponse = components['schemas']['SessionResponse'];
export type TransactionView = components['schemas']['TransactionView'];

const CSRF_HEADER = 'X-CSRF-Token';
const MUTATING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

let csrfToken: string | null = null;
let authGeneration = 0;
let onUnauthorized: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  if (csrfToken !== token) authGeneration += 1;
  csrfToken = token;
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

export class ApiError extends Error {
  status: number;
  code?: string;
  details?: string[];

  constructor(status: number, message: string, code?: string, details?: string[]) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  /** Sent as-is (no JSON encoding); the caller supplies the Content-Type in `headers`. */
  rawBody?: BodyInit;
  headers?: Record<string, string>;
  skipAuthHandler?: boolean;
  skipCsrf?: boolean;
}

async function parseErrorResponse(response: Response): Promise<ErrorResponse | null> {
  try {
    return (await response.json()) as ErrorResponse;
  } catch {
    return null;
  }
}

function defaultErrorMessage(status: number, fallback?: string): string {
  if (status === 404) {
    return 'Nenhuma fatura disponível para este mês.';
  }
  if (status === 401) {
    return 'Sua sessão expirou. Faça login novamente.';
  }
  if (status === 429) {
    return 'Muitas tentativas. Aguarde alguns instantes e tente novamente.';
  }
  return fallback || 'Não foi possível carregar os dados. Verifique o servidor e tente novamente.';
}

async function ensureCsrfToken(skipAuthHandler?: boolean): Promise<string | null> {
  if (csrfToken) {
    return csrfToken;
  }
  const session = await request<SessionResponse>('/api/auth/session', {
    method: 'GET',
    skipAuthHandler,
    skipCsrf: true,
  });
  setCsrfToken(session.csrf_token);
  return csrfToken;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = { ...options.headers };

  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  if (MUTATING_METHODS.has(method) && !options.skipCsrf) {
    const token = await ensureCsrfToken(options.skipAuthHandler);
    if (token) {
      headers[CSRF_HEADER] = token;
    }
  }

  const requestGeneration = authGeneration;
  const response = await fetch(path, {
    method,
    credentials: 'include',
    headers,
    body: options.rawBody !== undefined
      ? options.rawBody
      : options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });

  if (!response.ok) {
    if (response.status === 401 && !options.skipAuthHandler && requestGeneration === authGeneration) {
      setCsrfToken(null);
      onUnauthorized?.();
    }
    const errorBody = await parseErrorResponse(response);
    const detail = errorBody?.error;
    throw new ApiError(
      response.status,
      defaultErrorMessage(response.status, detail?.message),
      detail?.code,
      detail?.details,
    );
  }

  return response.json() as Promise<T>;
}

export async function get<T>(path: string): Promise<T> {
  return request<T>(path, { method: 'GET' });
}

export async function post<T>(
  path: string,
  body?: unknown,
  options: Omit<RequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return request<T>(path, { ...options, method: 'POST', body });
}

/** POST a raw body (for example a PDF) with the same session and CSRF handling as `post`. */
export async function postRaw<T>(
  path: string,
  body: BodyInit,
  headers: Record<string, string>,
  options: Omit<RequestOptions, 'method' | 'body' | 'rawBody' | 'headers'> = {},
): Promise<T> {
  return request<T>(path, { ...options, method: 'POST', rawBody: body, headers });
}
