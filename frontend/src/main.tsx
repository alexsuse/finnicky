import { StrictMode, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { LoginForm } from './features/auth/LoginForm';
import { LogoutButton } from './features/auth/LogoutButton';
import { SessionProvider, useSession } from './features/auth/SessionContext';
import { HistoryView } from './features/history/HistoryView';
import { MonthlyView } from './features/monthly/MonthlyView';
import './style.css';

const queryClient = new QueryClient();

function AuthenticatedApp() {
  const [view, setView] = useState<'monthly' | 'history'>('monthly');
  const [month, setMonth] = useState('2026-12');

  return (
    <>
      <aside>
        Uso local · importação de PDFs e edição de lançamentos ainda não implementadas.
      </aside>

      <nav aria-label="Visualização">
        <button
          type="button"
          aria-pressed={view === 'monthly'}
          onClick={() => setView('monthly')}
        >
          Mês em detalhe
        </button>
        <button
          type="button"
          aria-pressed={view === 'history'}
          onClick={() => setView('history')}
        >
          Histórico mensal
        </button>
      </nav>

      <div className="title">
        <h1>
          {view === 'monthly' ? 'Seu mês em detalhe' : 'Uma visão ao longo do tempo'}
        </h1>
        {view === 'monthly' && (
          <label>
            Mês de vencimento
            <input
              type="month"
              value={month}
              onChange={(e) => setMonth(e.target.value)}
            />
          </label>
        )}
      </div>

      {view === 'monthly' ? (
        month ? (
          <MonthlyView key={month} month={month} />
        ) : (
          <p role="status">Selecione um mês.</p>
        )
      ) : (
        <HistoryView
          openMonth={(value) => {
            setMonth(value);
            setView('monthly');
          }}
        />
      )}
    </>
  );
}

function App() {
  const { status } = useSession();

  return (
    <main>
      <header>
        <div className="brand">
          finnicky<span>Seu dinheiro, em perspectiva.</span>
        </div>
        {status === 'authenticated' && (
          <div className="header-actions">
            <LogoutButton />
          </div>
        )}
      </header>

      {status === 'loading' && <p role="status">Verificando sessão…</p>}
      {status === 'unauthenticated' && <LoginForm />}
      {status === 'authenticated' && <AuthenticatedApp />}

      <footer>Valores em reais. O mês corresponde ao vencimento da fatura.</footer>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <SessionProvider>
        <App />
      </SessionProvider>
    </QueryClientProvider>
  </StrictMode>,
);
