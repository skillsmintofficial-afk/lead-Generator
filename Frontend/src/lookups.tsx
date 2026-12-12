import { Building2, Clock3, FileUp, Layers, Plus, Search, ShieldAlert } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, csvCell, downloadCsv, errorText, formatDate, useResource, type Batch, type Lookup, type Page } from './api'
import { Empty, ExportButton, KeyValue, LoadState, LookupTable, Notice, PageHeading, Pagination, StatusPill } from './ui'

type DashboardData = {
  total: number; matched: number; unmatched: number; companies: number; configured: boolean; recent: Lookup[]; reported_credits: number | null
}
type Mode = 'single' | 'bulk' | 'csv'
const labels: Record<Mode, string> = { single: 'Single IP', bulk: 'Bulk entry', csv: 'CSV upload' }

export function Dashboard() {
  const resource = useResource<DashboardData>('/dashboard')
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function quickLookup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      const response = await api.post<Batch>('/lookups/single', { ip_address: form.get('ip_address') })
      const row = response.data.items[0]
      if (row) navigate('/workspace/lookups/' + row.id)
    } catch (error) {
      setError(errorText(error))
    } finally {
      setBusy(false)
    }
  }

  const data = resource.data
  return <>
    <PageHeading title="Overview" subtitle="Review company lookup activity and usage."
      action={<Link className="button primary" to="/workspace/lookup"><Plus size={18} />New lookup</Link>} />
    {!data ? <LoadState {...resource} retry={resource.reload} /> : <>
      <div className="metric-grid">
        {[{ label: 'Total lookups', count: data.total, Icon: Layers, to: '/workspace/history' },
          { label: 'Company matches', count: data.matched, Icon: Building2, to: '/workspace/history?status=matched' },
          { label: 'Unmatched IPs', count: data.unmatched, Icon: Search, to: '/workspace/history?status=unmatched' },
          { label: 'Companies identified', count: data.companies, Icon: Building2, to: '/workspace/companies' }].map(({ label, count, Icon, to }) =>
          <Link className="metric panel" key={label} to={to}>
            <div className="metric-icon"><Icon size={22} aria-hidden="true" /></div>
            <div><p>{label}</p><strong>{count.toLocaleString()}</strong></div>
          </Link>)}
      </div>
      <div className="dashboard-grid">
        <section className="panel"><header className="panel-heading"><h2>Recent activity</h2></header>
          {data.recent.length ? <><LookupTable rows={data.recent} /><div className="panel-body"><Link to="/workspace/history">View lookup history</Link></div></>
            : <Empty title="No lookups yet" description="Your completed lookups will appear here." action={<Link to="/workspace/history">View lookup history</Link>} />}
        </section>
        <div className="stack">
          <section className="panel panel-body"><h2>Quick lookup</h2>
            <form className="form-stack" onSubmit={quickLookup}>
              <label className="sr-only" htmlFor="quick-ip">IP address</label>
              <input className="mono" id="quick-ip" name="ip_address" required maxLength={120} placeholder="Enter an IP address" />
              <button className="button primary" disabled={busy || !data.configured}>{busy ? 'Looking up…' : 'Run lookup'}</button>
              {error && <Notice tone="error">{error}</Notice>}
            </form>
          </section>
          <section className="panel"><header className="panel-heading"><h2>Provider status</h2></header><div className="panel-body">
            <span className={'status-pill ' + (data.configured ? 'positive' : 'neutral')}>{data.configured ? 'Configured' : 'Not configured'}</span>
            {data.reported_credits != null && <p className="usage-caption">{data.reported_credits.toLocaleString()} reported credits used</p>}
          </div></section>
        </div>
      </div>
    </>}
  </>
}

const resultFields = ['company', 'domain', 'industry', 'ip_city', 'ip_region', 'ip_country', 'employee_range', 'revenue_range', 'linkedin_url'] as const

function exportBatch(rows: Lookup[]) {
  const columns = ['ip_address', ...resultFields, 'status', 'lookup_date', 'error']
  const entries = rows.map(row => [row.ip_address, ...resultFields.map(field => row.data[field]), row.status, row.created_at, row.error])
  downloadCsv([columns, ...entries].map(values => values.map(csvCell).join(',')).join('\r\n') + '\r\n', 'signalwork-lookup-results.csv')
}

export function LookupPage() {
  const service = useResource<{ configured: boolean }>('/providers/status')
  const [mode, setMode] = useState<Mode>('single')
  const [single, setSingle] = useState('')
  const [bulk, setBulk] = useState('')
  const [file, setFile] = useState<File>()
  const [batch, setBatch] = useState<Batch>()
  const [query, setQuery] = useState('')
  const [filterStatus, setFilterStatus] = useState('')
  const [sortCompany, setSortCompany] = useState(false)
  const [page, setPage] = useState(1)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    const addresses = bulk.split(/[\s,;]+/).filter(Boolean)
    if (mode === 'bulk' && (addresses.length < 1 || addresses.length > 20)) {
      setError('Enter between 1 and 20 IP addresses.')
      return
    }
    if (mode === 'csv' && !file) return
    if (mode === 'csv' && file && file.size > 256 * 1024) {
      setError('The CSV file must be 256 KB or smaller.')
      return
    }
    setBusy(true)
    setBatch(undefined)
    setPage(1)
    setQuery('')
    setFilterStatus('')
    try {
      if (mode === 'csv' && file) {
        const form = new FormData()
        form.append('file', file)
        setBatch((await api.post<Batch>('/lookups/csv', form)).data)
      } else {
        setBatch((await api.post<Batch>('/lookups/' + mode, mode === 'single'
          ? { ip_address: single } : { ip_addresses: addresses })).data)
      }
    } catch (error) {
      setError(errorText(error))
    } finally {
      setBusy(false)
    }
  }

  const rows = (batch?.items ?? []).filter(row => {
    const haystack = [row.ip_address, row.data.company, row.data.domain].join(' ').toLowerCase()
    return (!filterStatus || row.status === filterStatus) && haystack.includes(query.trim().toLowerCase())
  })
  if (sortCompany) rows.sort((a, b) => (a.data.company ?? a.data.domain ?? '').localeCompare(b.data.company ?? b.data.domain ?? ''))
  const pageSize = 10

  function loadRemainder() {
    if (!batch?.unprocessed.length) return
    setMode('bulk')
    setBulk(batch.unprocessed.join('\n'))
    document.getElementById('lookup-entry')?.scrollIntoView({ block: 'start' })
  }

  return <>
    <PageHeading title="IP lookup" subtitle="Find companies associated with your visitor IP addresses." />
    {!service.loading && service.data?.configured === false && <Notice>The lookup service is currently unavailable. An administrator can configure the provider.</Notice>}
    <LoadState {...service} retry={service.reload} />
    <section className="panel" id="lookup-entry" aria-label="Submit IP addresses">
      <div className="tabs" role="group" aria-label="Lookup input method">{(Object.keys(labels) as Mode[]).map(item =>
        <button key={item} className={mode === item ? 'selected' : ''} aria-pressed={mode === item} disabled={busy}
          onClick={() => { setMode(item); setError('') }}>{labels[item]}</button>)}</div>
      <form className="panel-body form-stack" onSubmit={submit}>
        {mode === 'single' && <label>IP address<input className="mono" value={single} onChange={event => setSingle(event.target.value)} required maxLength={120} placeholder="192.0.2.10" />
          <small>Enter a public IPv4 or IPv6 address. The placeholder shows the format.</small></label>}
        {mode === 'bulk' && <label>IP addresses<textarea className="mono" rows={5} value={bulk} onChange={event => setBulk(event.target.value)} required maxLength={2400} placeholder={'192.0.2.10\n2001:db8::10'} />
          <small>Enter up to 20 public IP addresses, one per line. The placeholders show the format.</small></label>}
        {mode === 'csv' && <div className="upload-box">
          <FileUp size={32} aria-hidden="true" /><h2>Upload a CSV file</h2><p>Required column <code>ip_address</code>. Up to 20 rows and 256 KB.</p>
          <label className="file-label"><span className="sr-only">Choose a CSV file</span><input type="file" accept=".csv,text/csv" onChange={event => setFile(event.target.files?.[0])} /></label>
          {file && <p className="file-name">{file.name}</p>}
        </div>}
        {error && <Notice tone="error">{error}</Notice>}
        <button className="button primary fit" disabled={busy || service.data?.configured !== true || (mode === 'csv' && !file)}>{busy ? 'Looking up…' : 'Run lookup'}</button>
      </form>
    </section>
    <section className="panel">
      <header className="panel-heading"><h2>Lookup results</h2><ExportButton disabled={!rows.length} onClick={() => exportBatch(rows)} /></header>
      {batch?.retry_after && <div className="panel-body"><Notice>Provider rate limit reached. Retry after {batch.retry_after} seconds.</Notice></div>}
      {!!batch?.unprocessed.length && <div className="panel-body"><Notice>{batch.unprocessed.length} {batch.unprocessed.length === 1 ? 'address was' : 'addresses were'} left unprocessed. <button className="link-button" onClick={loadRemainder}>Load remaining IPs</button></Notice></div>}
      {!!batch?.items.length && <div className="filter-panel">
        <label>Search results<input type="search" placeholder="IP, company or domain" value={query} onChange={event => { setQuery(event.target.value); setPage(1) }} /></label>
        <label>Status<select value={filterStatus} onChange={event => { setFilterStatus(event.target.value); setPage(1) }}>
          <option value="">All statuses</option><option value="matched">Company match</option><option value="unmatched">No match</option><option value="error">Lookup failed</option>
        </select></label>
        <label>Sort by<select value={sortCompany ? 'company' : 'submission'} onChange={event => { setSortCompany(event.target.value === 'company'); setPage(1) }}>
          <option value="submission">Submission order</option><option value="company">Company</option>
        </select></label>
      </div>}
      <LookupTable rows={rows.slice((page - 1) * pageSize, page * pageSize)}
        emptyTitle={busy ? 'Lookup in progress…' : batch?.items.length ? 'No results for these filters' : 'No results yet'} />
      <Pagination current={page} total={rows.length} pageSize={pageSize} setPage={setPage} />
    </section>
  </>
}

export function History() {
  const [params, setParams] = useSearchParams()
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState('')
  const resource = useResource<Page<Lookup>>('/lookups/history?' + params.toString())
  async function exportHistory() {
    setExporting(true)
    setError('')
    try {
      const filters = new URLSearchParams(params)
      filters.delete('page')
      const response = await api.get<Blob>('/lookups/export?' + filters, { responseType: 'blob' })
      downloadCsv(response.data, 'signalwork-lookup-history.csv')
    } catch (error) {
      setError(errorText(error))
    } finally {
      setExporting(false)
    }
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const next = new URLSearchParams()
    new FormData(event.currentTarget).forEach((value, key) => {
      if (typeof value === 'string' && value.trim()) next.set(key, value.trim())
    })
    setParams(next)
  }

  const data = resource.data
  return <>
    <PageHeading title="Lookup history" subtitle="Search and export previous lookup results."
      action={<ExportButton disabled={exporting || !data?.total} onClick={() => void exportHistory()} />} />
    {error && <Notice tone="error">{error}</Notice>}
    <form className="panel filter-panel" key={[params.get('q'), params.get('start'), params.get('end'), params.get('status'), params.get('sort')].join('|')} onSubmit={applyFilters}>
      <label>Search<input type="search" name="q" defaultValue={params.get('q') || ''} placeholder="IP, company or domain" maxLength={120} /></label>
      <label>Status<select name="status" defaultValue={params.get('status') || ''}><option value="">All statuses</option><option value="matched">Company match</option><option value="unmatched">No match</option><option value="error">Lookup failed</option></select></label>
      <label>From<input type="date" name="start" defaultValue={params.get('start') || ''} /></label>
      <label>Through<input type="date" name="end" defaultValue={params.get('end') || ''} /></label>
      <label>Sort by<select name="sort" defaultValue={params.get('sort') || 'newest'}><option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="company">Company</option><option value="ip">IP address</option></select></label>
      <button className="button primary">Apply filters</button>
      <button type="button" className="button secondary" onClick={() => setParams({})}>Reset</button>
    </form>
    <LoadState {...resource} retry={resource.reload} />
    {data && <section className="panel"><LookupTable rows={data.items} emptyTitle={params.size ? 'No results for these filters' : 'No lookups yet'}
      emptyDescription={params.size ? undefined : 'Run a lookup by submitting an IP address.'} />
      <Pagination current={data.page} total={data.total} pageSize={data.limit} setPage={page => {
        const next = new URLSearchParams(params); next.set('page', String(page)); setParams(next)
      }} />
    </section>}
  </>
}

export function LookupDetails() {
  const { id } = useParams()
  const resource = useResource<Lookup>('/lookups/' + id)
  const row = resource.data
  return <>
    <PageHeading title="Lookup details" subtitle={row?.ip_address} action={<Link className="button secondary" to="/workspace/history">Back to history</Link>} />
    <LoadState {...resource} retry={resource.reload} />
    {row && <section className="panel">
      <header className="panel-heading"><h2>Result</h2><StatusPill status={row.status} /></header>
      <div className="panel-body stack">
        {row.status === 'unmatched' && <Notice>No company match found for this IP address.</Notice>}
        {row.error && <Notice tone="error"><ShieldAlert size={16} /> {row.error}</Notice>}
        <KeyValue items={[
          ['IP address', row.ip_address], ['Looked up', formatDate(row.created_at)],
          ['Organization', row.data.company], ['Domain', row.data.domain], ['IP country', row.data.ip_country],
          ['IP region', row.data.ip_region], ['IP city', row.data.ip_city], ['ISP', row.data.isp],
          ['Classification', row.data.classification], ['IP range', row.data.ip_range],
        ]} />
        {row.company_id && <Link className="button primary fit" to={'/workspace/companies/' + row.company_id}>View company details</Link>}
      </div>
    </section>}
  </>
}

export function Companies() {
  const [params, setParams] = useSearchParams()
  const resource = useResource<Page<Lookup>>('/companies?' + params.toString())
  const data = resource.data
  return <>
    <PageHeading title="Companies" subtitle="Review the companies identified in your workspace." />
    <form className="panel filter-panel" onSubmit={event => {
      event.preventDefault()
      const q = String(new FormData(event.currentTarget).get('q') || '').trim()
      setParams(q ? { q } : {})
    }}><label>Find a company<input name="q" type="search" defaultValue={params.get('q') || ''} placeholder="Company or domain" maxLength={120} /></label><button className="button primary">Search</button></form>
    <LoadState {...resource} retry={resource.reload} />
    {data && <section className="panel">
      {data.items.length ? <ul className="company-list">{data.items.map(row => <li key={row.id}>
        <Building2 size={20} aria-hidden="true" />
        <div><Link to={'/workspace/companies/' + row.company_id}>{row.data.company || row.data.domain}</Link>{row.data.company && row.data.domain && <span>{row.data.domain}</span>}</div>
      </li>)}</ul> : <Empty title={params.get('q') ? 'No companies for this search' : 'No companies identified yet'} />}
      <Pagination current={data.page} total={data.total} pageSize={data.limit} setPage={page => {
        const next = new URLSearchParams(params); next.set('page', String(page)); setParams(next)
      }} />
    </section>}
  </>
}

export function CompanyDetails() {
  const { id } = useParams()
  const [page, setPage] = useState(1)
  const resource = useResource<Page<Lookup> & { company: Lookup }>('/companies/' + id + '?page=' + page)
  const result = resource.data
  const details = result?.company.data
  const [findingLinkedIn, setFindingLinkedIn] = useState(false)
  const [linkedinError, setLinkedinError] = useState('')

  async function findLinkedIn() {
    setFindingLinkedIn(true)
    setLinkedinError('')
    try {
      await api.post('/companies/' + id + '/linkedin')
      resource.reload()
    } catch (error) {
      setLinkedinError(errorText(error))
    } finally {
      setFindingLinkedIn(false)
    }
  }

  return <>
    <PageHeading title="Company details" subtitle={details?.company || details?.domain}
      action={<Link className="button secondary" to="/workspace/companies">Back to companies</Link>} />
    <LoadState {...resource} retry={resource.reload} />
    {details && result && <>
      <section className="panel"><header className="panel-heading"><h2>Company overview</h2></header><div className="panel-body">
        <KeyValue items={[
          ['Company', details.company], ['Domain', details.domain], ['Industry', details.industry],
          ['Employees', details.employee_range], ['Revenue', details.revenue_range], ['Street address', details.street],
          ['City', details.city], ['Region', details.region], ['Postal code', details.postal_code], ['Country', details.country],
        ]} />
        {details.linkedin_url ? <a className="button secondary fit" href={details.linkedin_url} target="_blank" rel="noreferrer">LinkedIn company profile</a>
          : details.linkedin_status === 'unavailable' ? <p>No LinkedIn company page was returned.</p>
            : details.domain && <div className="stack">
              <button className="button secondary fit" disabled={findingLinkedIn} onClick={() => void findLinkedIn()}>
                {findingLinkedIn ? 'Looking up LinkedIn…' : 'Find LinkedIn company page'}
              </button>
              <small>Requests company data from the provider and may use credits.</small>
              {linkedinError && <Notice tone="error">{linkedinError}</Notice>}
            </div>}
      </div></section>
      <section className="panel"><header className="panel-heading"><h2><Clock3 size={19} /> Lookup history</h2></header>
        <LookupTable rows={result.items} />
        <Pagination current={result.page} total={result.total} pageSize={result.limit} setPage={setPage} />
      </section>
    </>}
  </>
}
