import { StrictMode, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { get, type MonthlyDetail, type MonthlyHistory } from './api/client';
import './style.css';

const queryClient = new QueryClient();
const money = (centavos: number) => new Intl.NumberFormat('pt-BR', {
  style: 'currency', currency: 'BRL',
}).format(centavos / 100);
const monthLabel = (month: string) => new Intl.DateTimeFormat('pt-BR', {
  month: 'long', year: 'numeric', timeZone: 'UTC',
}).format(new Date(`${month}-01T12:00:00Z`));

function Monthly({ month }: { month: string }) {
  const [holder, setHolder] = useState('');
  const [category, setCategory] = useState('');
  const base = useQuery({ queryKey: ['month', month],
    queryFn: () => get<MonthlyDetail>(`/api/months/${month}`) });
  const filtered = useQuery({ queryKey: ['month', month, holder, category],
    queryFn: () => {
      const params = new URLSearchParams();
      if (holder) params.set('cardholder_id', holder);
      if (category) params.set('category_id', category);
      return get<MonthlyDetail>(`/api/months/${month}?${params}`);
    }, enabled: Boolean(holder || category) });
  const query = holder || category ? filtered : base;
  if (query.isPending) return <p role="status">Carregando fatura…</p>;
  if (query.isError) return <p role="alert">{query.error.message}</p>;
  const data = query.data;
  return <>
    <div className="filters">
      <label>Titular<select value={holder} onChange={e => setHolder(e.target.value)}>
        <option value="">Todos os titulares</option>
        {base.data?.cardholders.map(p => <option key={p.id ?? 'unassigned'} value={p.id ?? 'unassigned'}>{p.label}</option>)}
      </select></label>
      <label>Categoria<select value={category} onChange={e => setCategory(e.target.value)}>
        <option value="">Todas as categorias</option>
        {base.data?.categories.map(p => <option key={p.id} value={p.id ?? ''}>{p.label}</option>)}
      </select></label>
    </div>
    <div className="summary">
      <section><span>{data.filters_applied ? 'Gastos filtrados' : 'Gastos do mês'}</span><strong>{money(data.spending_centavos)}</strong></section>
      <section><span>Total a pagar · todas as faturas</span><strong>{money(data.statement_amount_due_centavos)}</strong><small>Inclui saldos anteriores e pagamentos.</small></section>
    </div>
    <div className="breakdowns">
      <section><h2>Por categoria</h2>{data.categories.map(item => <div className="amount-row" key={item.id}><span>{item.label}</span><b>{money(item.amount_centavos)}</b></div>)}</section>
      <section><h2>Por titular</h2>{data.cardholders.map(item => <div className="amount-row" key={item.id ?? 'unassigned'}><span>{item.label}</span><b>{money(item.amount_centavos)}</b></div>)}</section>
    </div>
    <section><h2>Lançamentos</h2>
      {data.transactions.length === 0 ? <p>Nenhum lançamento corresponde aos filtros.</p> :
        <div className="table-scroll"><table><thead><tr><th>Data impressa</th><th>Descrição</th><th>Titular / cartão</th><th>Categoria</th><th>Valor</th></tr></thead>
          <tbody>{data.transactions.map(row => <tr key={row.id}>
            <td>{row.raw_date}</td><td>{row.description}{row.installment_current !== null && <small>Parcela {row.installment_current}/{row.installment_total}</small>}</td>
            <td>{row.cardholder}<small>{row.card_last4 ? `Final ${row.card_last4}` : 'Sem cartão atribuído'}</small></td>
            <td>{row.category}</td><td className={row.amount_centavos < 0 ? 'credit' : ''}>{money(row.amount_centavos)}</td>
          </tr>)}</tbody></table></div>}
    </section>
  </>;
}

function History({ openMonth }: { openMonth: (month: string) => void }) {
  const [from, setFrom] = useState('2026-10');
  const [to, setTo] = useState('2026-12');
  const query = useQuery({ queryKey: ['history', from, to],
    queryFn: () => get<MonthlyHistory>(`/api/months?from_month=${from}&to_month=${to}`),
    enabled: Boolean(from && to) });
  return <>
    <div className="filters"><label>De<input type="month" value={from} onChange={e => setFrom(e.target.value)} /></label>
      <label>Até<input type="month" value={to} onChange={e => setTo(e.target.value)} /></label></div>
    {query.isPending && <p role="status">Selecione o período para carregar o histórico.</p>}
    {query.isError && <p role="alert">{query.error.message}</p>}
    {query.data && <section><h2>Evolução dos gastos</h2><p>Meses sem fatura aceita aparecem como lacunas.</p>
      <div className="chart"><ResponsiveContainer width="100%" height="100%"><LineChart data={query.data.months}>
        <CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="month" /><YAxis tickFormatter={money} width={90} />
        <Tooltip formatter={value => typeof value === 'number' ? money(value) : 'Sem fatura'} />
        <Line name="Gastos" type="linear" dataKey="spending_centavos" stroke="#176b58" strokeWidth={3} connectNulls={false} dot={{ r: 5 }} />
      </LineChart></ResponsiveContainer></div>
      {query.data.months.map(point => <div className="amount-row" key={point.month}>
        <span>{monthLabel(point.month)}</span>
        {point.spending_centavos === null ? <span>Sem fatura aceita</span> :
          <button className="text-button" onClick={() => openMonth(point.month)}>{money(point.spending_centavos)} →</button>}
      </div>)}
    </section>}
  </>;
}

function App() {
  const [view, setView] = useState<'monthly' | 'history'>('monthly');
  const [month, setMonth] = useState('2026-12');
  return <main>
    <header><div className="brand">finnicky<span>Seu dinheiro, em perspectiva.</span></div><span className="badge">Demonstração</span></header>
    <aside>Dados fictícios · uso local · autenticação e importação de PDFs ainda não implementadas.</aside>
    <nav aria-label="Visualização"><button aria-pressed={view === 'monthly'} onClick={() => setView('monthly')}>Mês em detalhe</button>
      <button aria-pressed={view === 'history'} onClick={() => setView('history')}>Histórico mensal</button></nav>
    <div className="title"><h1>{view === 'monthly' ? 'Seu mês em detalhe' : 'Uma visão ao longo do tempo'}</h1>
      {view === 'monthly' && <label>Mês de vencimento<input type="month" value={month} onChange={e => setMonth(e.target.value)} /></label>}</div>
    {view === 'monthly' ? (month ? <Monthly key={month} month={month} /> : <p>Selecione um mês.</p>) :
      <History openMonth={value => { setMonth(value); setView('monthly'); }} />}
    <footer>Valores em reais. O mês corresponde ao vencimento da fatura.</footer>
  </main>;
}

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={queryClient}><App /></QueryClientProvider></StrictMode>,
);
