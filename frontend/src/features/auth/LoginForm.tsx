import { useState, type FormEvent } from 'react';
import { useSession } from './SessionContext';

export function LoginForm() {
  const { login, sessionExpired, sessionError, retrySessionCheck } = useSession();
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (password.length === 0 || isSubmitting) {
      return;
    }

    setError(null);
    setIsSubmitting(true);
    try {
      await login(password);
      setPassword('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Não foi possível entrar.');
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <section className="auth-card" aria-labelledby="login-heading">
      <h1 id="login-heading">Entrar</h1>
      <p className="muted">Informe a senha do proprietário para acessar suas faturas.</p>

      {sessionExpired && (
        <aside className="auth-notice" role="status">
          Sua sessão expirou. Faça login novamente para continuar.
        </aside>
      )}

      {sessionError && (
        <div className="auth-error-box" role="alert">
          <p>{sessionError}</p>
          <button type="button" onClick={() => void retrySessionCheck()}>
            Tentar novamente
          </button>
        </div>
      )}

      <form className="auth-form" onSubmit={handleSubmit}>
        <label htmlFor="owner-password">
          Senha
          <input
            id="owner-password"
            type="password"
            value={password}
            onChange={(e) => {
              setPassword(e.target.value);
              if (error) setError(null);
            }}
            autoComplete="current-password"
            required
            disabled={isSubmitting}
            aria-invalid={error ? 'true' : undefined}
            aria-describedby={error ? 'login-error' : undefined}
          />
        </label>

        {error && (
          <p id="login-error" className="auth-error" role="alert">
            {error}
          </p>
        )}

        <div className="auth-actions">
          <button
            type="submit"
            className="primary-button"
            disabled={isSubmitting || password.length === 0}
          >
            {isSubmitting ? 'Entrando…' : 'Entrar'}
          </button>
        </div>
      </form>
    </section>
  );
}
