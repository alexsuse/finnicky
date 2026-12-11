import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  ApiError,
  post,
  request,
  setCsrfToken,
  setUnauthorizedHandler,
  type LoginRequest,
  type LogoutResponse,
  type SessionResponse,
} from '../../api/client';

export type SessionStatus = 'loading' | 'authenticated' | 'unauthenticated';

interface SessionContextValue {
  status: SessionStatus;
  session: SessionResponse | null;
  sessionExpired: boolean;
  sessionError: string | null;
  login: (password: string) => Promise<void>;
  logout: () => Promise<void>;
  retrySessionCheck: () => Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<SessionStatus>('loading');
  const [session, setSession] = useState<SessionResponse | null>(null);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const statusRef = useRef<SessionStatus>('loading');
  const checkId = useRef(0);

  const clearSessionState = useCallback(
    (expired: boolean) => {
      checkId.current += 1;
      setCsrfToken(null);
      setSession(null);
      setSessionExpired(expired);
      setSessionError(null);
      queryClient.clear();
      statusRef.current = 'unauthenticated';
      setStatus('unauthenticated');
    },
    [queryClient],
  );

  useEffect(() => {
    setUnauthorizedHandler(() => {
      const wasAuthenticated = statusRef.current === 'authenticated';
      clearSessionState(wasAuthenticated);
    });
    return () => {
      setUnauthorizedHandler(null);
    };
  }, [clearSessionState]);

  const checkSession = useCallback(async () => {
    const currentCheck = ++checkId.current;
    statusRef.current = 'loading';
    setStatus('loading');
    setSessionError(null);
    try {
      const data = await request<SessionResponse>('/api/auth/session', {
        method: 'GET',
        skipAuthHandler: true,
      });
      if (currentCheck !== checkId.current) return;
      if (data.authenticated) {
        setCsrfToken(data.csrf_token);
        setSession(data);
        setSessionExpired(false);
        statusRef.current = 'authenticated';
        setStatus('authenticated');
      } else {
        clearSessionState(false);
      }
    } catch (error) {
      if (currentCheck !== checkId.current) return;
      if (error instanceof ApiError && error.status === 401) {
        clearSessionState(false);
        return;
      }
      setCsrfToken(null);
      setSession(null);
      setSessionExpired(false);
      setSessionError(
        error instanceof Error
          ? error.message
          : 'Não foi possível verificar a sessão. Verifique o servidor e tente novamente.',
      );
      statusRef.current = 'unauthenticated';
      setStatus('unauthenticated');
    }
  }, [clearSessionState]);

  useEffect(() => {
    void checkSession();
    return () => {
      checkId.current += 1;
    };
  }, [checkSession]);

  const login = useCallback(
    async (password: string) => {
      try {
        const payload: LoginRequest = { password };
        const data = await post<SessionResponse>('/api/auth/login', payload, {
          skipAuthHandler: true,
          skipCsrf: true,
        });
        checkId.current += 1;
        setCsrfToken(data.csrf_token);
        setSession(data);
        setSessionExpired(false);
        setSessionError(null);
        queryClient.clear();
        statusRef.current = 'authenticated';
        setStatus('authenticated');
      } catch (error) {
        if (error instanceof ApiError) {
          if (error.status === 401) {
            throw new Error('Senha incorreta. Tente novamente.');
          }
          if (error.status === 429) {
            throw new Error(
              'Muitas tentativas de login. Aguarde alguns instantes e tente novamente.',
            );
          }
        }
        throw new Error('Não foi possível entrar. Verifique o servidor e tente novamente.');
      }
    },
    [queryClient],
  );

  const logout = useCallback(async () => {
    try {
      await post<LogoutResponse>('/api/auth/logout', undefined, {
        skipAuthHandler: true,
      });
      clearSessionState(false);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        clearSessionState(false);
        return;
      }
      throw error;
    }
  }, [clearSessionState]);

  const value = useMemo<SessionContextValue>(
    () => ({
      status,
      session,
      sessionExpired,
      sessionError,
      login,
      logout,
      retrySessionCheck: checkSession,
    }),
    [status, session, sessionExpired, sessionError, login, logout, checkSession],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) {
    throw new Error('useSession deve ser usado dentro de SessionProvider.');
  }
  return ctx;
}
