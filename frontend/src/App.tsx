import { useState } from 'react'
import { Search, Phone, ShieldCheck, Upload, LayoutDashboard, LockKeyhole, RefreshCw } from 'lucide-react'

const API = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'

type Summary = {
  total_contacts: number
  confirmed_contacts: number
  external_productive_records: number
  external_productive_phones: number
  dump_total_attempts: number
  dump_productive_attempts: number
  dump_unproductive_attempts: number
  dump_productivity_rate: number | null
  external_dump_productivity_rate: number |null;
  external_dump_cpc_rate: number |null;
  external_dump_total_attempts: number
  external_dump_productive_attempts: number
  external_dump_cpc_attempts: number
  external_dump_blacklist_phones: number
  external_dump_others_phones: number
  external_phones_without_history: number
  external_telephony_productive_rate: number
  external_telephony_cpc_rate: number
  external_telephony_blacklist_rate: number
  external_telephony_others_rate: number
  external_telephony_no_history_rate: number
  external_telephony_coverage_rate: number
  telephony_total_calls: number
  telephony_productive_calls: number
  telephony_productivity_rate: number | null
}
type Contact = {
  id: number    
  phone_normalized: string
  name: string | null
  location_status: string
  attempts_total: number
  attempts_productive: number
  productivity_rate: number | null
  priority: boolean
  operational_class: string
  operational_label: string
  last_status: string | null
  classification_current: string | null
  is_blacklisted: boolean
  has_telephony_history: boolean
}

type ImportResult = {
  source_label: string
  total_rows: number
  accepted_rows: number
  rejected_rows: number
  duplicates_ignored: number
  rows_without_phone: number
  productive_rows_imported: number
  nonproductive_rows_read: number
}

export default function App() {
  const [token, setToken] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [summary, setSummary] = useState<Summary | null>(null)
  const [contacts, setContacts] = useState<Contact[]>([])
  const [query, setQuery] = useState('')
  const [message, setMessage] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [minRate, setMinRate] = useState('50')
  const [minAttempts, setMinAttempts] = useState('5')
  const [confirmedOnly, setConfirmedOnly] = useState(true)
  const [busy, setBusy] = useState(false)
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')

  async function request(path: string, init: RequestInit = {}) {
    const headers = new Headers(init.headers)
    if (token) headers.set('Authorization', `Bearer ${token}`)
    return fetch(`${API}${path}`, { ...init, headers })
  }

  async function login(e: React.FormEvent) {
    e.preventDefault(); setMessage(''); setBusy(true)
    try {
      const body = new URLSearchParams({ username: email, password })
      const r = await fetch(`${API}/api/auth/token`, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body })
      if (!r.ok) throw new Error('Não foi possível entrar. Confira usuário e senha.')
      const data = await r.json(); setToken(data.access_token); setMessage('Login realizado. Carregando painel...')
      setTimeout(() => { void loadDashboard(data.access_token) }, 0)
    } catch (err) { setMessage(err instanceof Error ? err.message : 'Falha no login.') }
    finally { setBusy(false) }
  }

  async function loadDashboard(
    t = token,
    from = startDate,
    to = endDate
  ) {
    if (from && to && to < from) {
      setMessage('A data final não pode ser anterior à data inicial.')
      return
    }

    setBusy(true)
    setMessage('')

    try {
      const h = { Authorization: `Bearer ${t}` }
      const params = new URLSearchParams()

      if (from) params.set('data_inicial', from)
      if (to) params.set('data_final', to)

      const queryString = params.toString()
      const summaryUrl = queryString
        ? `${API}/api/dashboard/summary?${queryString}`
        : `${API}/api/dashboard/summary`

      // Primeiro atualiza os indicadores do dashboard.
      const s = await fetch(summaryUrl, { headers: h })

      if (!s.ok) {
        throw new Error(`Falha ao consultar indicadores. HTTP ${s.status}.`)
      }

      const summaryData: Summary = await s.json()
      setSummary(summaryData)

      // A consulta de contatos não deve bloquear os indicadores.
      try {
        const c = await fetch(`${API}/api/contacts?limit=50`, { headers: h })

        if (!c.ok) {
          throw new Error(`HTTP ${c.status}`)
        }

        const contactData = await c.json()
        setContacts(Array.isArray(contactData.items) ? contactData.items : [])
      } catch (contactError) {
        console.error('Falha ao atualizar lista de contatos:', contactError)
        setMessage('Indicadores atualizados, mas não foi possível atualizar a lista de contatos.')
      }

    } catch (err) {
      console.error('Falha ao carregar dashboard:', err)
      setMessage(err instanceof Error ? err.message : 'Erro ao carregar painel.')
    } finally {
      setBusy(false)
    }
  }

  async function searchContacts(e: React.FormEvent) {
    e.preventDefault(); setBusy(true)
    try {
      const r = await request(`/api/contacts?q=${encodeURIComponent(query)}&limit=100`)
      if (!r.ok) throw new Error('Falha na consulta.')
      setContacts((await r.json()).items)
    } catch (err) { setMessage(err instanceof Error ? err.message : 'Erro na consulta.') }
    finally { setBusy(false) }
  }

  async function importFile() {
    if (!file) { setMessage('Selecione a planilho sistema externo ou o Dump de Chamadas.'); return }
    if (file.size > 60 * 1024 * 1024) { setMessage('O arquivo ultrapassa o limite de 60 MB.'); return }
    const data = new FormData(); data.append('file', file); setBusy(true); setMessage('Importação em andamento. Arquivos grandes podem levar alguns minutos...')
    try {
      const r = await request('/api/imports', { method: 'POST', body: data })
      const result = await r.json() as ImportResult & { detail?: string }
      if (!r.ok) throw new Error(result.detail || 'Falha na importação.')
      const success = `${result.source_label}: ${result.accepted_rows.toLocaleString('pt-BR')} novos registros; ${result.duplicates_ignored.toLocaleString('pt-BR')} duplicados ignorados; ${result.rejected_rows.toLocaleString('pt-BR')} linhas vazias/rejeitadas; ${result.rows_without_phone.toLocaleString('pt-BR')} sem telefone normalizável.`
      setFile(null)
      const input = document.getElementById('spreadsheet-file') as HTMLInputElement | null
      if (input) input.value = ''
      await loadDashboard()
      setMessage(success)
    } catch (err) { setMessage(err instanceof Error ? err.message : 'Erro na importação.') }
    finally { setBusy(false) }
  }

  async function exportMailing(mailingType: "CPC" | "Produtivo" | "Outros") {
    const rateText = minRate.trim()
    const attemptsText = minAttempts.trim()
    const rate = Number(rateText)
    const attempts = Number(attemptsText)

    if (
      !rateText ||
      !Number.isFinite(rate) ||
      rate < 0 ||
      rate > 100
    ) {
      setMessage('Informe uma taxa mínima entre 0 e 100%.')
      return
    }

    if (
      !attemptsText ||
      !Number.isInteger(attempts) ||
      attempts < 1 ||
      attempts > 1000
    ) {
      setMessage('Informe uma quantidade mínima de tentativas entre 1 e 1000.')
      return
    }

    setBusy(true)
    setMessage('')

    try {
      const params = new URLSearchParams({
        min_rate: String(rate),
        min_attempts: String(attempts),
        mailing_type: mailingType,
        confirmed_only: String(confirmedOnly),
      })

      const r = await request(`/api/exports/mailing?${params.toString()}`)

      if (!r.ok) {
        const error = await r.json().catch(() => null)

        const detail =
          typeof error?.detail === 'string'
            ? error.detail
            : Array.isArray(error?.detail)
              ? error.detail.map((item: { msg?: string }) => item.msg || 'Parâmetro inválido').join('; ')
              : `Falha ao exportar mailing (HTTP ${r.status}).`

        throw new Error(detail)
      }

      const blob = await r.blob()

      if (!blob.size) {
        throw new Error('A API retornou um arquivo vazio.')
      }

      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')

      link.href = url
      link.download = `mailing_${mailingType.toLowerCase()}.csv`

      document.body.appendChild(link)
      link.click()
      link.remove()

      // Dá tempo para o navegador iniciar o download.
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)

      setMessage(`Mailing ${mailingType} gerado com sucesso.`)

    } catch (err) {
      console.error('Erro ao exportar mailing:', err)
      setMessage(err instanceof Error ? err.message : 'Erro na exportação.')
    } finally {
      setBusy(false)
    }
  }

  if (!token) return <main className="login-wrap"><form className="login card" onSubmit={login}>
    <img className="brand-logo login-logo" src="/brand/logo-joao-ferreira.png" alt="João Vitor Ferreira — TI, IA, Desenvolvimento & Automação" /><p className="eyebrow">SISTEMA CORPORATIVO</p><h1>Gestão de Telefones</h1>
    <p className="muted">Entre com seu usuário autorizado para consultar a base.</p>
    <label>E-mail corporativo<input type="email" value={email} onChange={e => setEmail(e.target.value)} required autoComplete="username"/></label>
    <label>Senha<input type="password" value={password} onChange={e => setPassword(e.target.value)} required autoComplete="current-password"/></label>
    <button disabled={busy} className="primary">{busy ? 'Entrando...' : 'Entrar'}</button>
    {message && <p className="message">{message}</p>}
    <p className="tiny"><LockKeyhole size={14}/> A criação do primeiro administrador deve ser feita pelo procedimento administrativo seguro documentado.</p>
  </form></main>

  return <div className="app-shell">
    <aside className="sidebar"><div className="brand"><img className="brand-logo sidebar-logo" src="/brand/logo-joao-ferreira.png" alt="João Vitor Ferreira — TI, IA, Desenvolvimento & Automação" /><div><b>Gestão de Telefones</b><small>PAINEL CORPORATIVO</small></div></div>
      <div className="nav active"><LayoutDashboard size={18}/> Visão geral</div>
      <div className="nav"><Search size={18}/> Consulta</div>
      <div className="nav"><Upload size={18}/> Importação</div>
      <div className="sidebar-bottom"><ShieldCheck size={17}/> Acesso autenticado <button className="link" onClick={() => { setToken(''); setSummary(null); setContacts([]) }}>Sair</button></div>
    </aside>
    <main className="content">
      <header className="topbar"><div><p className="eyebrow">OPERAÇÃO / TELEFONES</p><h1>Visão geral</h1><p className="muted">Indicadores da base sistema externo e do histórico de chamadas</p></div><button className="secondary" onClick={() => loadDashboard()} disabled={busy}><RefreshCw size={16}/> Atualizar</button></header>
      {message && <div className="message-banner">{message}</div>}
      <section className="card section">
  <div className="section-title">
    <div>
      <h2>Filtrar histórico por período</h2>
      <p className="muted">
        Selecione o intervalo de datas para consultar as chamadas.
      </p>
    </div>
  </div>

  <form
    className="export-filters"
    onSubmit={(e) => {
      e.preventDefault()
      void loadDashboard(token, startDate, endDate)
    }}
  >
    <label>
      Data inicial
      <input
        type="date"
        value={startDate}
        onChange={(e) => setStartDate(e.target.value)}
      />
    </label>

    <label>
      Data final
      <input
        type="date"
        value={endDate}
        onChange={(e) => setEndDate(e.target.value)}
      />
    </label>

    <button type="submit" className="primary" disabled={busy}>
      Filtrar
    </button>

    <button
      type="button"
      className="secondary"
      disabled={busy}
      onClick={() => {
        setStartDate('')
        setEndDate('')
        void loadDashboard(token, '', '')
      }}
    >
      Limpar filtro
    </button>
  </form>
</section>
      <section className="metrics">
        <Metric title="Telefones únicos" value={summary?.total_contacts} caption="Números cadastrados sem duplicação" />
        <Metric title="Telefones únicos sistema externo" value={summary?.external_productive_phones} caption="Números distintos da Base sistema externo" />
        <Metric title="Registros do sistema externo " value={summary?.external_productive_records} caption="Registros importados do sistema externo" />
                <Metric
          title="Chamadas no histórico operacional"
          value={summary?.telephony_total_calls}
          caption="Histórico sincronizado da planilha diária da rede"
        />
        <Metric
          title="Chamadas produtivas"
          value={summary?.telephony_productive_calls}
          caption="Chamadas classificadas como Produtivo"
        />
        <Metric
          title="Produtividade operacional"
          value={
            summary?.telephony_productivity_rate == null
              ? '—'
              : `${summary.telephony_productivity_rate}%`
          }
          caption="Chamadas produtivas / total do histórico"
        />
                <Metric
          title="Produtivo"
          value={summary?.external_telephony_productive_rate == null ? '—' : `${summary.external_telephony_productive_rate}%`}
          caption={`${summary?.external_dump_productive_attempts?.toLocaleString('pt-BR') ?? '—'} telefones únicos no sistema externo`}
        />
        <Metric
          title="CPC"
          value={summary?.external_telephony_cpc_rate == null ? '—' : `${summary.external_telephony_cpc_rate}%`}
          caption={`${summary?.external_dump_cpc_attempts?.toLocaleString('pt-BR') ?? '—'} telefones únicos no sistema externo`}
        />
        <Metric
          title="Black List"
          value={summary?.external_telephony_blacklist_rate == null ? '—' : `${summary.external_telephony_blacklist_rate}%`}
          caption={`${summary?.external_dump_blacklist_phones?.toLocaleString('pt-BR') ?? '—'} telefones bloqueados`}
        />
        <Metric
          title="Outros"
          value={summary?.external_telephony_others_rate == null ? '—' : `${summary.external_telephony_others_rate}%`}
          caption={`${summary?.external_dump_others_phones?.toLocaleString('pt-BR') ?? '—'} telefones únicos no sistema externo`}
        />
        <Metric
          title="Sem histórico"
          value={summary?.external_telephony_no_history_rate == null ? '—' : `${summary.external_telephony_no_history_rate}%`}
          caption={`${summary?.external_phones_without_history?.toLocaleString('pt-BR') ?? '—'} telefones aguardando histórico`}
        />
      </section>
      <section className="card section"><div className="section-title"><div><h2>Consultar telefones</h2><p className="muted">Pesquise por número ou nome</p></div><Search/></div>
        <form className="search-row" onSubmit={searchContacts}><input placeholder="Digite telefone ou nome..." value={query} onChange={e => setQuery(e.target.value)}/><button className="primary"><Search size={16}/> Pesquisar</button></form>
                <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Telefone</th>
                <th>Nome</th>
                <th>Localização</th>
                <th>Chamadas no histórico</th>
                <th>Chamadas produtivas</th>
                <th>Produtividade</th>
                <th>Situação operacional</th>
                <th>Último status</th>
              </tr>
            </thead>
            <tbody>
              {contacts.map(c => (
                <tr key={c.id}>
                  <td className="phone">{c.phone_normalized}</td>
                  <td>{c.name || '—'}</td>
                  <td>
                    <span className={`pill ${c.location_status}`}>
                      {c.location_status === 'confirmed'
                        ? 'Confirmado'
                        : c.location_status === 'incorrect'
                          ? 'Incorreto'
                          : 'Não confirmado'}
                    </span>
                  </td>
                  <td>{c.attempts_total.toLocaleString('pt-BR')}</td>
                  <td>{c.attempts_productive.toLocaleString('pt-BR')}</td>
                  <td>
                    {c.productivity_rate == null
                      ? 'Sem dados'
                      : `${c.productivity_rate}%`}
                  </td>
                  <td>
                    {c.is_blacklisted
                      ? <span className="pill priority">Black List</span>
                      : c.operational_label}
                  </td>
                  <td>{c.last_status || '—'}</td>
                </tr>
              ))}
              {!contacts.length && (
                <tr>
                  <td colSpan={8} className="empty">
                    Nenhum telefone encontrado ou base ainda vazia.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
      <section className="card section"><div className="section-title"><div><h2>Importar planilha</h2><p className="muted">Envie a Base sistema externo ou o Dump Consolidado (.xlsx ou .csv), até 60 MB</p></div><Upload/></div>
        <div className="import-row"><input id="spreadsheet-file" type="file" accept=".csv,.xlsx" onChange={e => setFile(e.target.files?.[0] || null)}/><button className="primary" disabled={busy} onClick={importFile}><Upload size={16}/>{busy ? 'Processando...' : 'Importar arquivo'}</button></div>
        <p className="tiny">O sistema identifica o formato pelos cabeçalhos. Todos os registros do sistema externo são produtivos. No Dump, os status das categorias produtivassão produtivos; os demais são armazenados como não produtivos. Registros duplicados de uma reimportação são ignorados.</p>
      </section>
      <section className="card section"><div className="section-title"><div><h2>Exportar mailing</h2><p className="muted">Exporta telefones com a taxa de produtividade e a quantidade mínima de tentativas selecionadas.</p></div><Phone/></div>
        <div className="export-filters">
          <label>Taxa mínima de produtividade (%)
            <input type="number" min="0" max="100" step="1" value={minRate} onChange={e => setMinRate(e.target.value)} />
          </label>
          <label>Mínimo de tentativas no Dump
            <input type="number" min="1" max="1000" step="1" value={minAttempts} onChange={e => setMinAttempts(e.target.value)} />
          </label>
          <label className="check-label"><input type="checkbox" checked={confirmedOnly} onChange={e => setConfirmedOnly(e.target.checked)} /> Somente localização confirmada</label>
          <button className="primary" disabled={busy} onClick={() => exportMailing("CPC")}><Upload size={16}/> Gerar mailing CPC</button>
          <button className="primary" disabled={busy} onClick={() => exportMailing("Produtivo")}><Upload size={16}/> Gerar mailing Produtivo</button>
          <button className="primary" disabled={busy} onClick={() => exportMailing("Outros")}><Upload size={16}/> Gerar mailing Outros</button>
        </div>
        <p className="tiny">O filtro de taxa é estrito: com mínimo de 50%, entram apenas telefones com taxa acima de 50%. A exportação é restrita aos perfis administrador e operador.</p>
      </section>
      <footer>Protótipo inicial • Antes de produção, concluir hardening, migrações, testes e configuração de acesso seguro.</footer>
      <footer className="app-footer"><img src="/brand/logo-joao-ferreira.png" alt="João Vitor Ferreira — TI, IA, Desenvolvimento & Automação" /><span>Projeto desenvolvido por João Vitor Ferreira · TI • IA • Desenvolvimento & Automação</span></footer>
    </main>
  </div>
}

function Metric({title, value, caption}: {title: string; value?: number | string | null; caption: string}) {
  return <div className="metric card"><p className="muted">{title}</p><strong>{value == null ? '—' : typeof value === 'number' ? value.toLocaleString('pt-BR') : value}</strong><small>{caption}</small></div>
}
