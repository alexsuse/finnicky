import { lazy, StrictMode, Suspense, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ApiError } from './api/client';
import { LoginForm } from './features/auth/LoginForm';
import { LogoutButton } from './features/auth/LogoutButton';
import { SessionProvider, useSession } from './features/auth/SessionContext';
import './style.css';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // A 4xx (e.g. a month without a bill, an expired session) will not change on retry;
      // retry only network and server failures, so missing months show at once.
      retry: (failureCount, error) =>
        !(error instanceof ApiError && error.status < 500) && failureCount < 3,
    },
  },
});

// Route-level views are code-split so heavy dependencies (e.g. the history
// charts) are only downloaded when the view is opened.
const HistoryView = lazy(() =>
  import('./features/history/HistoryView').then((m) => ({ default: m.HistoryView })),
);
const ImportView = lazy(() =>
  import('./features/imports/ImportView').then((m) => ({ default: m.ImportView })),
);
const MonthlyView = lazy(() =>
  import('./features/monthly/MonthlyView').then((m) => ({ default: m.MonthlyView })),
);

/** Move a YYYY-MM month key by whole months, across year boundaries. */
function shiftMonth(month: string, delta: number): string {
  const [year, monthNumber] = month.split('-').map(Number);
  const index = year * 12 + (monthNumber - 1) + delta;
  return `${String(Math.floor(index / 12)).padStart(4, '0')}-${String((index % 12) + 1).padStart(2, '0')}`;
}

function AuthenticatedApp() {
  const [view, setView] = useState<'monthly' | 'cards' | 'history' | 'imports'>('monthly');
  const [month, setMonth] = useState('2026-12');
  const [card, setCard] = useState('');
  function changeMonth(value: string) {
    setMonth(value);
    setCard('');
  }
  function openMonth(value: string) {
    setMonth(value);
    setView('monthly');
  }
  function openCard(id: string) {
    setCard(id);
    setView('cards');
  }

  const monthlyView = view === 'monthly' || view === 'cards';

  return (
    <>
      <nav aria-label="Visualização">
        <button
          type="button"
          aria-pressed={view === 'monthly'}
          onClick={() => setView('monthly')}
        >
          Mês em detalhe
        </button>
        <button type="button" aria-pressed={view === 'cards'} onClick={() => setView('cards')}>
          Cartões
        </button>
        <button
          type="button"
          aria-pressed={view === 'history'}
          onClick={() => setView('history')}
        >
          Histórico mensal
        </button>
        <button type="button" aria-pressed={view === 'imports'} onClick={() => setView('imports')}>
          Importar faturas
        </button>
      </nav>

      <div className="title">
        <h1>
          {view === 'monthly' && 'Seu mês em detalhe'}
          {view === 'cards' && 'Detalhe por cartão'}
          {view === 'history' && 'Uma visão ao longo do tempo'}
          {view === 'imports' && 'Importar faturas'}
        </h1>
        {monthlyView && (
          <div className="month-nav" role="group" aria-label="Navegação entre meses">
            <button
              type="button"
              aria-label="Mês anterior"
              disabled={!month}
              onClick={() => changeMonth(shiftMonth(month, -1))}
            >
              ‹
            </button>
            <label>
              Mês de vencimento
              <input
                type="month"
                value={month}
                onChange={(e) => changeMonth(e.target.value)}
              />
            </label>
            <button
              type="button"
              aria-label="Próximo mês"
              disabled={!month}
              onClick={() => changeMonth(shiftMonth(month, 1))}
            >
              ›
            </button>
          </div>
        )}
      </div>

      <Suspense fallback={<p role="status">Carregando visualização…</p>}>
        {view === 'imports' ? <ImportView openMonth={openMonth} /> : monthlyView ? (
          month ? (
            <MonthlyView key={`${view}-${month}`} month={month} openCard={openCard}
              cardView={view === 'cards' ? { id: card, select: setCard } : undefined} />
          ) : (
            <p role="status">Selecione um mês.</p>
          )
        ) : (
          <HistoryView openMonth={openMonth} />
        )}
      </Suspense>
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
