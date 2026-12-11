import { StrictMode, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { HistoryView } from './features/history/HistoryView';
import { MonthlyView } from './features/monthly/MonthlyView';
import './style.css';

const queryClient = new QueryClient();

function App() {
  const [view, setView] = useState<'monthly' | 'history'>('monthly');
  const [month, setMonth] = useState('2026-12');

  return (
    <main>
      <header>
        <div className="brand">
          finnicky<span>Seu dinheiro, em perspectiva.</span>
        </div>
        <span className="badge">Demonstração</span>
      </header>

      <aside>
        Dados fictícios · uso local · autenticação e importação de PDFs ainda não
        implementadas.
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

      <footer>Valores em reais. O mês corresponde ao vencimento da fatura.</footer>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
