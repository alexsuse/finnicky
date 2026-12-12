import { lazy, StrictMode, Suspense, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { LoginForm } from './features/auth/LoginForm';
import { LogoutButton } from './features/auth/LogoutButton';
import { SessionProvider, useSession } from './features/auth/SessionContext';
import './style.css';

const queryClient = new QueryClient();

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

function AuthenticatedApp() {
  const [view, setView] = useState<'monthly' | 'cards' | 'history' | 'imports'>('monthly');
  const [month, setMonth] = useState('2026-12');
  const [card, setCard] = useState('');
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
          <label>
            Mês de vencimento
            <input
              type="month"
              value={month}
              onChange={(e) => {
                setMonth(e.target.value);
                setCard('');
              }}
            />
          </label>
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
