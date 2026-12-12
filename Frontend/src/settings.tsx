import { useState, type FormEvent } from 'react'
import { api, errorText, formatDate, useResource, type Page, type Usage, type User } from './api'
import { Empty, KeyValue, LoadState, Notice, PageHeading, Pagination, StatusPill } from './ui'

const accountTabs = ['Profile', 'Security', 'Usage', 'Notifications'] as const
type AccountTab = typeof accountTabs[number]

export function Settings({ user, setUser, clearUser }: { user: User; setUser: (user: User) => void; clearUser: () => void }) {
  const [tab, setTab] = useState<AccountTab>('Profile')
  const [revealDelete, setRevealDelete] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')

  async function save(event: FormEvent<HTMLFormElement>, action: 'profile' | 'password' | 'notifications' | 'delete') {
    event.preventDefault()
    const element = event.currentTarget
    const fields = new FormData(element)
    setBusy(true)
    setError('')
    setSuccess('')
    try {
      if (action === 'delete') {
        await api.delete('/settings/account', { data: { password: fields.get('password') } })
        clearUser()
      } else if (action === 'password') {
        if (fields.get('password') !== fields.get('confirm_password')) {
          setError('New passwords must match.')
          return
        }
        await api.put('/settings/password', { current_password: fields.get('current_password'), password: fields.get('password') })
        element.reset()
        setSuccess('Password changed and other sessions signed out.')
      } else {
        const response = await api.put<User>('/settings/profile', {
          full_name: action === 'profile' ? fields.get('full_name') : user.full_name,
          email_notifications: action === 'notifications' ? fields.get('email_notifications') === 'on' : user.email_notifications,
        })
        setUser(response.data)
        setSuccess('Settings saved.')
      }
    } catch (error) {
      setError(errorText(error))
    } finally {
      setBusy(false)
    }
  }

  return <>
    <PageHeading title="Account settings" subtitle="Manage your profile, security, and lookup usage." />
    <section className="panel">
      <div className="tabs" role="group" aria-label="Account settings">{accountTabs.map(item =>
        <button key={item} className={item === tab ? 'selected' : ''} aria-pressed={item === tab} disabled={busy}
          onClick={() => { setTab(item); setError(''); setSuccess('') }}>{item}</button>)}</div>
      <div className="panel-body stack">
        {error && <Notice tone="error">{error}</Notice>}
        {success && <Notice tone="success">{success}</Notice>}
        {tab === 'Profile' && <form className="form-stack settings-form" onSubmit={event => void save(event, 'profile')}>
          <h2>Profile</h2><label>Full name<input name="full_name" defaultValue={user.full_name} required maxLength={120} autoComplete="name" /></label>
          <label>Work email<input type="email" value={user.email} readOnly /></label>
          <button className="button primary fit" disabled={busy}>Save changes</button>
        </form>}
        {tab === 'Security' && <form className="form-stack settings-form" onSubmit={event => void save(event, 'password')}>
          <h2>Change password</h2>
          <label>Current password<input type="password" name="current_password" autoComplete="current-password" required maxLength={128} /></label>
          <label>New password<input type="password" name="password" autoComplete="new-password" required minLength={12} maxLength={128} /><small>Use at least 12 characters.</small></label>
          <label>Confirm new password<input type="password" name="confirm_password" autoComplete="new-password" required minLength={12} maxLength={128} /></label>
          <button className="button primary fit" disabled={busy}>Change password</button>
        </form>}
        {tab === 'Usage' && <UsagePanel />}
        {tab === 'Notifications' && <form className="form-stack settings-form" onSubmit={event => void save(event, 'notifications')}>
          <h2>Notification preferences</h2>
          <label className="check-label"><input type="checkbox" name="email_notifications" defaultChecked={user.email_notifications} /> Email me workspace product updates when available.</label>
          <button className="button primary fit" disabled={busy}>Save preferences</button>
        </form>}
      </div>
    </section>
    {tab === 'Security' && <section className="panel panel-body stack danger-section">
      <h2>Delete account</h2><p>This permanently removes your account, sessions, and lookup history.</p>
      {revealDelete ? <form className="form-stack settings-form" onSubmit={event => void save(event, 'delete')}>
        <label>Confirm your password<input type="password" name="password" autoComplete="current-password" required maxLength={128} /></label>
        <div className="actions"><button className="button danger" disabled={busy}>Permanently delete my account</button><button type="button" className="button secondary" disabled={busy} onClick={() => setRevealDelete(false)}>Cancel</button></div>
      </form> : <button className="button danger fit" onClick={() => setRevealDelete(true)}>Delete account</button>}
    </section>}
  </>
}

function UsagePanel() {
  const resource = useResource<Usage>('/providers/usage')
  return <><h2>Lookup usage</h2><LoadState {...resource} retry={resource.reload} />{resource.data && <KeyValue items={[
    ['Provider requests', resource.data.requests.toLocaleString()],
    ['Reported credits used', resource.data.reported_credits?.toLocaleString()],
    ['Requests with reported credits', resource.data.requests_with_reported_credits.toLocaleString()],
  ]} />}</>
}

type AdminTab = 'Providers' | 'Users' | 'Usage'
const adminTabs: AdminTab[] = ['Providers', 'Users', 'Usage']
type Provider = { id: string; name: string; active: boolean; key_configured: boolean; domain_enrichment: boolean }
type AdminUser = User & { active: boolean }
type AdminUsage = {
  requests: number; reported_credits: number | null; last_reported_balance: number | null
  recent: { id: string; provider_id: string; operation: string; status: string; credits_used: number | null; created_at: string }[]
  errors: { id: string; error: string | null; created_at: string }[]
  audit: { id: string; action: string; created_at: string }[]
}

export function Admin() {
  const [tab, setTab] = useState<AdminTab>('Providers')
  return <>
    <PageHeading title="Administration" subtitle="Manage providers, registered users, and application usage." />
    <div className="panel tabs" role="group" aria-label="Administration">{adminTabs.map(item =>
      <button key={item} className={item === tab ? 'selected' : ''} aria-pressed={item === tab} onClick={() => setTab(item)}>{item}</button>)}</div>
    {tab === 'Providers' && <AdminProviders />}
    {tab === 'Users' && <AdminUsers />}
    {tab === 'Usage' && <AdminUsagePanel />}
  </>
}

function AdminProviders() {
  const resource = useResource<{ items: Provider[] }>('/admin/providers')
  const [actionError, setActionError] = useState('')
  const [busy, setBusy] = useState(false)
  const [validation, setValidation] = useState<{ text: string; accepted: boolean }>()
  async function validate(event: FormEvent<HTMLFormElement>, provider: Provider) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setValidation(undefined)
    setActionError('')
    try {
      const response = await api.post<{ accepted: boolean; status: string; credits_used: number | null; retry_after: number | null }>(
        '/admin/providers/' + provider.id + '/validate', { ip_address: form.get('ip_address') },
      )
      const result = response.data
      const text = result.accepted ? 'The provider accepted the lookup.' : 'Provider response: ' + result.status.replaceAll('_', ' ') + '.'
      const credits = result.credits_used == null ? '' : ' Credits used: ' + result.credits_used + '.'
      const retry = result.retry_after == null ? '' : ' Retry after ' + result.retry_after + ' seconds.'
      setValidation({ text: text + credits + retry, accepted: result.accepted })
    } catch (error) {
      setActionError(errorText(error))
    } finally {
      setBusy(false)
    }
  }
  async function toggle(provider: Provider) {
    setActionError('')
    setBusy(true)
    try {
      await api.put('/admin/providers/' + provider.id, { active: !provider.active })
      resource.reload()
    } catch (error) {
      setActionError(errorText(error))
    } finally {
      setBusy(false)
    }
  }

  return <section className="panel"><header className="panel-heading"><h2>Provider settings</h2><span className="status-pill neutral">Admin</span></header>
    <div className="panel-body stack">
      <LoadState {...resource} retry={resource.reload} />
      {actionError && <Notice tone="error">{actionError}</Notice>}
      {resource.data?.items.map(provider => <article className="provider-card stack" key={provider.id}>
        <div className="provider-heading"><h3>{provider.name}</h3><span className={'status-pill ' + (provider.active && provider.key_configured ? 'positive' : 'neutral')}>
          {provider.active && provider.key_configured ? 'Active' : provider.key_configured ? 'Inactive' : 'Not configured'}
        </span></div>
        <KeyValue items={[
          ['API key', provider.key_configured ? 'Configured on backend' : 'Missing'],
          ['Domain enrichment', provider.domain_enrichment ? 'Enabled' : 'Disabled'],
        ]} />
        <p>Set <code>LEADBOXER_API_KEY</code> in the backend <code>.env</code> file, then restart the backend.</p>
        <button className={'button fit ' + (provider.active && provider.key_configured ? 'secondary' : 'primary')} disabled={busy || !provider.key_configured}
          onClick={() => void toggle(provider)}>{provider.active && provider.key_configured ? 'Disable lookup provider' : 'Enable lookup provider'}</button>
        {provider.key_configured && <form className="form-stack settings-form" onSubmit={event => void validate(event, provider)}>
          <label>Test IP address<input className="mono" name="ip_address" maxLength={120} required />
            <small>Validation sends one lookup to the provider and may use credits.</small></label>
          <button className="button secondary fit" disabled={busy}>Validate credentials</button>
          {validation && <Notice tone={validation.accepted ? 'success' : 'error'}>{validation.text}</Notice>}
        </form>}
      </article>)}
    </div>
  </section>
}

function AdminUsers() {
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const resource = useResource<Page<AdminUser>>('/admin/users?' + new URLSearchParams({ page: String(page), q: search }))
  async function toggle(user: AdminUser) {
    setActionError('')
    setBusy(true)
    try {
      await api.put('/admin/users/' + user.id, { active: !user.active })
      resource.reload()
    } catch (error) {
      setActionError(errorText(error))
    } finally {
      setBusy(false)
    }
  }

  return <section className="panel">
    <header className="panel-heading"><h2>Registered users</h2></header>
    <form className="filter-panel" onSubmit={event => {
      event.preventDefault(); setPage(1); setSearch(String(new FormData(event.currentTarget).get('search') || ''))
    }}><label>Search users<input type="search" name="search" placeholder="Name or email" maxLength={120} /></label><button className="button primary">Search</button></form>
    <LoadState {...resource} retry={resource.reload} />
    {actionError && <Notice tone="error">{actionError}</Notice>}
    {resource.data && (resource.data?.items.length
      ? <><div className="table-scroll"><table className="data-table"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th>Access</th></tr></thead><tbody>
        {resource.data.items.map(user => <tr key={user.id}><td>{user.full_name}</td><td>{user.email}</td><td>{user.is_admin ? 'Admin' : 'Customer'}</td>
          <td><span className={'status-pill ' + (user.active ? 'positive' : 'neutral')}>{user.active ? 'Active' : 'Suspended'}</span></td>
          <td>{!user.is_admin && <button className="button secondary small" disabled={busy} onClick={() => void toggle(user)}>{user.active ? 'Suspend' : 'Restore'}</button>}</td></tr>)}
      </tbody></table></div><Pagination current={page} total={resource.data.total} pageSize={resource.data.limit} setPage={setPage} /></>
      : <Empty title="No users found" />)}
  </section>
}

function AdminUsagePanel() {
  const resource = useResource<AdminUsage>('/admin/usage')
  const data = resource.data
  if (!data) return <LoadState {...resource} retry={resource.reload} />
  return <>
    <section className="panel"><header className="panel-heading"><h2>Application usage</h2></header><div className="panel-body"><KeyValue items={[
      ['Provider requests', data.requests.toLocaleString()], ['Reported credits consumed', data.reported_credits?.toLocaleString()],
      ['Last reported provider balance', data.last_reported_balance?.toLocaleString()],
    ]} /></div></section>
    <section className="panel"><header className="panel-heading"><h2>Recent provider requests</h2></header>
      {data.recent.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Operation</th><th>Provider</th><th>Status</th><th>Credits</th><th>Date</th></tr></thead>
        <tbody>{data.recent.map(item => <tr key={item.id}><td>{item.operation.replaceAll('_', ' ')}</td><td>{item.provider_id}</td><td><StatusPill status={item.status} /></td>
          <td>{item.credits_used ?? '—'}</td><td>{formatDate(item.created_at)}</td></tr>)}</tbody></table></div> : <Empty title="No provider requests yet" />}
    </section>
    <div className="dashboard-grid">
      <section className="panel"><header className="panel-heading"><h2>Failed lookups</h2></header>
        {data.errors.length ? <ul className="activity-list">{data.errors.map(item => <li key={item.id}><span>{item.error || 'Lookup failed'}</span><time>{formatDate(item.created_at)}</time></li>)}</ul> : <Empty title="No failed lookups" />}
      </section>
      <section className="panel"><header className="panel-heading"><h2>Audit activity</h2></header>
        {data.audit.length ? <ul className="activity-list">{data.audit.map(item => <li key={item.id}><span>{item.action.replaceAll('_', ' ')}</span><time>{formatDate(item.created_at)}</time></li>)}</ul> : <Empty title="No activity yet" />}
      </section>
    </div>
  </>
}
