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
const BankView = lazy(() =>
  import('./features/bank/BankView').then((m) => ({ default: m.BankView })),
);
const CategorizationView = lazy(() =>
  import('./features/categorization/CategorizationView')
    .then((m) => ({ default: m.CategorizationView })),
);
const HistoryView = lazy(() =>
  import('./features/history/HistoryView').then((m) => ({ default: m.HistoryView })),
);
const ImportView = lazy(() =>
  import('./features/imports/ImportView').then((m) => ({ default: m.ImportView })),
);
const MonthlyView = lazy(() =>
  import('./features/monthly/MonthlyView').then((m) => ({ default: m.MonthlyView })),
);
const OverviewView = lazy(() =>
  import('./features/overview/OverviewView').then((m) => ({ default: m.OverviewView })),
);

/** Move a YYYY-MM month key by whole months, across year boundaries. */
function shiftMonth(month: string, delta: number): string {
  const [year, monthNumber] = month.split('-').map(Number);
  const index = year * 12 + (monthNumber - 1) + delta;
  return `${String(Math.floor(index / 12)).padStart(4, '0')}-${String((index % 12) + 1).padStart(2, '0')}`;
}

type View = 'overview' | 'monthly' | 'cards' | 'bank' | 'categorize' | 'history' | 'imports';

const views: { id: View; label: string; title: string; monthLabel?: string }[] = [
  { id: 'overview', label: 'Visão geral', title: 'Seu mês, cartões e conta',
    monthLabel: 'Mês de referência' },
  { id: 'monthly', label: 'Mês em detalhe', title: 'Seu mês em detalhe',
    monthLabel: 'Mês de vencimento' },
  { id: 'cards', label: 'Cartões', title: 'Detalhe por cartão', monthLabel: 'Mês de vencimento' },
  { id: 'bank', label: 'Extrato', title: 'Extrato da conta', monthLabel: 'Mês do lançamento' },
  { id: 'categorize', label: 'Categorizar', title: 'Categorizar estabelecimentos' },
  { id: 'history', label: 'Histórico mensal', title: 'Uma visão ao longo do tempo' },
  { id: 'imports', label: 'Importar faturas e extratos', title: 'Importar faturas e extratos' },
];

function AuthenticatedApp() {
  const [view, setView] = useState<View>('overview');
  const [month, setMonth] = useState('2026-12');
  const [card, setCard] = useState('');
  const current = views.find((item) => item.id === view)!;
  function changeMonth(value: string) {
    setMonth(value);
    setCard('');
  }
  function openMonthIn(target: View) {
    return (value: string) => {
      changeMonth(value);
      setView(target);
    };
  }
  const openMonth = openMonthIn('monthly');
  const openBankMonth = openMonthIn('bank');
  function openCard(id: string) {
    setCard(id);
    setView('cards');
  }

  function renderView() {
    if (view === 'imports') {
      return <ImportView openMonth={(value, kind) =>
        (kind === 'bank_statement' ? openBankMonth : openMonth)(value)} />;
    }
    if (view === 'history') {
      return <HistoryView openCardMonth={openMonth} openBankMonth={openBankMonth}
        openOverview={openMonthIn('overview')} />;
    }
    if (view === 'categorize') return <CategorizationView />;
    if (!month) return <p role="status">Selecione um mês.</p>;
    if (view === 'overview') {
      return <OverviewView key={month} month={month} openCardMonth={openMonth}
        openBankMonth={openBankMonth} openCategorization={() => setView('categorize')} />;
    }
    if (view === 'bank') {
      return <BankView key={month} month={month} openCardMonth={openMonth} />;
    }
    return (
      <MonthlyView key={`${view}-${month}`} month={month} openCard={openCard}
        cardView={view === 'cards' ? { id: card, select: setCard } : undefined} />
    );
  }

  return (
    <>
      <nav aria-label="Visualização">
        {views.map((item) => (
          <button key={item.id} type="button" aria-pressed={view === item.id}
            onClick={() => setView(item.id)}>
            {item.label}
          </button>
        ))}
      </nav>

      <div className="title">
        <h1>{current.title}</h1>
        {current.monthLabel && (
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
              {current.monthLabel}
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
        {renderView()}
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

      <footer>
        Valores em reais. Faturas contam no mês de vencimento; extratos, no mês do lançamento.
      </footer>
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
