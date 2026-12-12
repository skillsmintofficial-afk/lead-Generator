import { ArrowDownToLine, Building2, Clock3, FileSearch, LayoutDashboard, Menu, Search, Settings, ShieldCheck, UserRound } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { formatDate, type Lookup, type User } from './api'

export function Brand({ to = '/' }: { to?: string }) {
  return <Link className="brand" to={to}><span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>Signalwork</Link>
}

const navigation = [
  { path: '/workspace', name: 'Overview', Icon: LayoutDashboard },
  { path: '/workspace/lookup', name: 'IP lookup', Icon: Search },
  { path: '/workspace/history', name: 'Lookup history', Icon: Clock3 },
  { path: '/workspace/companies', name: 'Companies', Icon: Building2 },
  { path: '/workspace/settings', name: 'Settings', Icon: Settings },
]

export function Workspace({ user, signOut }: { user: User; signOut: () => Promise<void> }) {
  const { pathname } = useLocation()
  const [menu, setMenu] = useState(false)
  const [account, setAccount] = useState(false)
  const [signOutError, setSignOutError] = useState('')
  const items = user.is_admin ? [...navigation, { path: '/workspace/admin', name: 'Administration', Icon: ShieldCheck }] : navigation
  const title = items.find(item => item.path === pathname)?.name || (pathname.includes('/companies/') ? 'Company details' : 'Lookup details')
  return <div className="workspace">
    <aside className={'sidebar' + (menu ? ' menu-open' : '')}>
      <Brand to="/workspace" />
      <button type="button" className="icon-button mobile-menu" onClick={() => setMenu(!menu)} aria-expanded={menu} aria-label="Toggle navigation"><Menu size={21} /></button>
      <nav aria-label="Workspace navigation">
        {items.map(({ path, name, Icon }) => <NavLink key={path} end={path === '/workspace'} to={path} onClick={() => setMenu(false)}><Icon size={19} aria-hidden="true" />{name}</NavLink>)}
      </nav>
    </aside>
    <div className="workspace-main">
      <header className="topbar">
        <div className="breadcrumb"><Link to="/workspace">Workspace</Link><span aria-hidden="true">/</span><strong>{title}</strong></div>
        <div className="account-menu">
          <button className="icon-button account-button" aria-label="Account menu" aria-expanded={account} onClick={() => setAccount(!account)}><UserRound size={19} /></button>
          {account && <div className="account-popover">
            <strong>{user.full_name}</strong><span>{user.email}</span>
            <Link onClick={() => setAccount(false)} to="/workspace/settings">Account settings</Link>
            <button className="link-button" onClick={() => void signOut().catch(() => setSignOutError('Could not sign out. Try again.'))}>Sign out</button>
            {signOutError && <Notice tone="error">{signOutError}</Notice>}
          </div>}
        </div>
      </header>
      <main className="workspace-content" id="content"><Outlet /></main>
    </div>
  </div>
}

export function PageHeading({ title, subtitle, action }: { title: string; subtitle?: string; action?: ReactNode }) {
  return <header className="page-heading"><div><h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div>{action}</header>
}

export function Notice({ children, tone = 'info' }: { children: ReactNode; tone?: 'info' | 'error' | 'success' }) {
  return <div className={'notice ' + tone} role={tone === 'error' ? 'alert' : 'status'}>{children}</div>
}
export function Empty({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return <div className="empty"><div className="empty-icon"><FileSearch size={24} aria-hidden="true" /></div><h3>{title}</h3>{description && <p>{description}</p>}{action}</div>
}

export function LoadState({ error, loading, retry }: { error?: string; loading: boolean; retry: () => void }) {
  if (loading) return <div className="panel loading" role="status">Loading…</div>
  if (error) return <Notice tone="error">{error} <button className="link-button" onClick={retry}>Try again</button></Notice>
  return null
}

export function StatusPill({ status }: { status: string }) {
  const labels: Record<string, string> = { matched: 'Company match', unmatched: 'No match', error: 'Lookup failed', ok: 'Success', rate_limited: 'Rate limited', provider_unavailable: 'Unavailable', credentials_rejected: 'Credentials rejected', credits_exhausted: 'Credits exhausted' }
  return <span className={'status-pill ' + (status === 'matched' || status === 'ok' ? 'positive' : status === 'unmatched' ? 'neutral' : 'critical')}>{labels[status] ?? status.replaceAll('_', ' ')}</span>
}

export function ExportButton({ onClick, disabled }: { onClick: () => void; disabled?: boolean }) {
  return <button className="button secondary small" disabled={disabled} onClick={onClick}><ArrowDownToLine size={16} /> Export CSV</button>
}

export function LookupTable({ rows, emptyTitle = 'No results yet', emptyDescription }: {
  rows: Lookup[]; emptyTitle?: string; emptyDescription?: string
}) {
  return <div className="table-scroll"><table className="data-table">
    <thead><tr>{['IP address', 'Company', 'LinkedIn', 'Domain', 'Industry', 'Location', 'Employees', 'Revenue', 'Status', 'Lookup date'].map(title => <th key={title} scope="col">{title}</th>)}</tr></thead>
    <tbody>{rows.map(row => {
      const data = row.data
      const place = [data.ip_city, data.ip_region, data.ip_country].filter(Boolean).join(', ')
      return <tr key={row.id}>
        <td><Link className="mono" to={'/workspace/lookups/' + row.id}>{row.ip_address}</Link></td>
        <td>{row.company_id ? <Link to={'/workspace/companies/' + row.company_id}>{data.company || data.domain}</Link> : '—'}</td>
        <td>{data.linkedin_url ? <a href={data.linkedin_url} target="_blank" rel="noreferrer">Company page</a> : '—'}</td>
        <td>{data.domain || '—'}</td><td>{data.industry || '—'}</td><td>{place || '—'}</td>
        <td>{data.employee_range || '—'}</td><td>{data.revenue_range || '—'}</td>
        <td><StatusPill status={row.status} /></td><td>{formatDate(row.created_at)}</td>
      </tr>
    })}</tbody>
  </table>{!rows.length && <Empty title={emptyTitle} description={emptyDescription} />}</div>
}

export function Pagination({ current, total, pageSize, setPage }: { current: number; total: number; pageSize: number; setPage: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  if (pages === 1 && current === 1) return null
  return <nav className="pagination" aria-label="Pagination"><button className="button secondary small" disabled={current <= 1} onClick={() => setPage(current - 1)}>Previous</button><span>Page {current} of {pages}</span><button className="button secondary small" disabled={current >= pages} onClick={() => setPage(current + 1)}>Next</button></nav>
}

export function KeyValue({ items }: { items: [string, string | undefined | null][] }) {
  const available = items.filter(([, value]) => !!value)
  return <dl className="detail-fields">{available.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
}
