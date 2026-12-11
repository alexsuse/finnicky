import { useState } from 'react';
import { useSession } from './SessionContext';

export function LogoutButton() {
  const { logout } = useSession();
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleLogout() {
    if (isLoggingOut) return;
    setError(null);
    setIsLoggingOut(true);
    try {
      await logout();
    } catch {
      setError('Não foi possível encerrar a sessão.');
    } finally {
      setIsLoggingOut(false);
    }
  }

  return (
    <div className="logout-control">
      <button
        type="button"
        onClick={() => void handleLogout()}
        disabled={isLoggingOut}
      >
        {isLoggingOut ? 'Saindo…' : 'Sair'}
      </button>
      {error && (
        <span className="auth-error" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
