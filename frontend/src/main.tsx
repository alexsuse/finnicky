import { lazy, StrictMode, Suspense, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { ApiError, get } from './api/client';
import type { components } from './api/schema';
import { type MonthRange, periodLabel, presets } from './components/period';
import { PeriodNav, type SelectionMode } from './components/PeriodNav';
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
const OverviewPeriodView = lazy(() =>
  import('./features/overview/OverviewPeriodView')
    .then((m) => ({ default: m.OverviewPeriodView })),
);
const OverviewView = lazy(() =>
  import('./features/overview/OverviewView').then((m) => ({ default: m.OverviewView })),
);

type HistoryRange = components['schemas']['HistoryRange'];

type View = 'overview' | 'monthly' | 'bank' | 'categorize' | 'history' | 'imports';

// periodTitle: the title when a period is selected; only these views accept periods (D23).
const views: {
  id: View;
  label: string;
  title: string;
  monthLabel?: string;
  periodTitle?: string;
}[] = [
  { id: 'overview', label: 'Visão geral', title: 'Seu mês, cartões e conta',
    monthLabel: 'Mês de referência', periodTitle: 'Seu período, cartões e conta' },
  // One credit-card bill view: every card by default, or one card chosen in its filter.
  { id: 'monthly', label: 'Cartão de crédito', title: 'Cartão de crédito',
    monthLabel: 'Mês de vencimento' },
  { id: 'bank', label: 'Extrato', title: 'Extrato da conta', monthLabel: 'Mês do lançamento',
    periodTitle: 'Extrato da conta no período' },
  { id: 'categorize', label: 'Categorizar', title: 'Categorizar estabelecimentos' },
  { id: 'history', label: 'Histórico mensal', title: 'Uma visão ao longo do tempo' },
  { id: 'imports', label: 'Importar faturas e extratos', title: 'Importar faturas e extratos' },
];

function AuthenticatedApp() {
  const [view, setView] = useState<View>('overview');
  const [month, setMonth] = useState('2026-12');
  const [card, setCard] = useState('');
  const [mode, setMode] = useState<SelectionMode>('month');
  const [range, setRange] = useState<MonthRange | null>(null);
  const dataRange = useQuery({
    queryKey: ['months-range'],
    queryFn: () => get<HistoryRange>('/api/months/range'),
  });
  // Presets count back from the latest month with data, falling back to the selected month.
  const anchor = dataRange.data?.last_month ?? month;
  const current = views.find((item) => item.id === view)!;
  const period = mode === 'period' && range ? range : null;
  // The card tab shows one bill month at a time: the period's last month.
  const cardMonth = period ? period.to : month;
  function changeMonth(value: string) {
    setMonth(value);
    setMode('month');
    setCard('');
  }
  function changeMode(value: SelectionMode) {
    if (value === 'period' && !range) setRange(presets(anchor)[0]);
    setMode(value);
  }
  function openMonthIn(target: View) {
    return (value: string) => {
      changeMonth(value);
      setView(target);
    };
  }
  const openMonth = openMonthIn('monthly');
  const openBankMonth = openMonthIn('bank');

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
    if (view === 'overview' && period) {
      return <OverviewPeriodView key={`${period.from}:${period.to}`} period={period}
        openCardMonth={openMonth} openBankMonth={openBankMonth}
        openOverviewMonth={openMonthIn('overview')}
        openCategorization={() => setView('categorize')} />;
    }
    if (view === 'bank' && period) {
      return <BankView key={`${period.from}:${period.to}`} period={period}
        openCardMonth={openMonth} openBankMonth={openBankMonth} />;
    }
    if (!month) return <p role="status">Selecione um mês.</p>;
    if (view === 'overview') {
      return <OverviewView key={month} month={month} openCardMonth={openMonth}
        openBankMonth={openBankMonth} openCategorization={() => setView('categorize')} />;
    }
    if (view === 'bank') {
      return <BankView key={month} month={month} openCardMonth={openMonth}
        openBankMonth={openBankMonth} />;
    }
    return (
      <>
        {period && (
          <aside className="period-note" role="note">
            Período selecionado: {periodLabel(period)}. Cartão de crédito mostra uma fatura por
            mês; aqui está a de vencimento no último mês do período.
          </aside>
        )}
        <MonthlyView key={cardMonth} month={cardMonth} card={card} selectCard={setCard} />
      </>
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
        <h1>{period && current.periodTitle ? current.periodTitle : current.title}</h1>
        {current.monthLabel && (
          <PeriodNav monthLabel={current.monthLabel} allowPeriod={Boolean(current.periodTitle)}
            mode={mode} setMode={changeMode}
            month={current.periodTitle ? month : cardMonth} setMonth={changeMonth}
            range={range ?? presets(anchor)[0]} setRange={setRange} anchor={anchor} />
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
