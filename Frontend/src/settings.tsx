import { useState, type FormEvent } from 'react'
import { api, errorText, formatDate, useResource, type Usage, type User } from './api'
import { Empty, KeyValue, LoadState, Notice, PageHeading, StatusPill } from './ui'

const accountTabs = ['Profile', 'Usage', 'Notifications'] as const
type AccountTab = typeof accountTabs[number]

export function Settings({ user, setUser }: { user: User; setUser: (user: User) => void }) {
  const [tab, setTab] = useState<AccountTab>('Profile')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')

  async function save(event: FormEvent<HTMLFormElement>, action: 'profile' | 'notifications') {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    setSuccess('')
    try {
      const response = await api.put<User>('/settings/profile', {
        full_name: action === 'profile' ? fields.get('full_name') : user.full_name,
        email_notifications: action === 'notifications' ? fields.get('email_notifications') === 'on' : user.email_notifications,
      })
      setUser(response.data)
      setSuccess('Settings saved.')
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return <>
    <PageHeading title="Admin settings" subtitle="Manage administrator profile, lookup usage, and preferences." />
    <section className="panel">
      <div className="tabs" role="group" aria-label="Account settings">{accountTabs.map(item =>
        <button key={item} className={item === tab ? 'selected' : ''} aria-pressed={item === tab} disabled={busy}
          onClick={() => { setTab(item); setError(''); setSuccess('') }}>{item}</button>)}</div>
      <div className="panel-body stack">
        {error && <Notice tone="error">{error}</Notice>}
        {success && <Notice tone="success">{success}</Notice>}
        {tab === 'Profile' && <form className="form-stack settings-form" onSubmit={event => void save(event, 'profile')}>
          <h2>Profile</h2>
          <label>Display name<input name="full_name" defaultValue={user.full_name} required maxLength={120} autoComplete="name" /></label>
          <label>Administrator email<input type="email" value={user.email} readOnly />
            <small>Configured via the backend <code>ADMIN_EMAIL</code> environment variable.</small></label>
          <button className="button primary fit" disabled={busy}>Save changes</button>
        </form>}
        {tab === 'Usage' && <UsagePanel />}
        {tab === 'Notifications' && <form className="form-stack settings-form" onSubmit={event => void save(event, 'notifications')}>
          <h2>Notification preferences</h2>
          <label className="check-label"><input type="checkbox" name="email_notifications" defaultChecked={user.email_notifications} /> Email me workspace product updates when available.</label>
          <button className="button primary fit" disabled={busy}>Save preferences</button>
        </form>}
      </div>
    </section>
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

type AdminUsage = {
  requests: number; reported_credits: number | null; last_reported_balance: number | null
  recent: { id: string; provider_id: string; operation: string; status: string; credits_used: number | null; created_at: string }[]
  errors: { id: string; error: string | null; created_at: string }[]
  audit: { id: string; action: string; created_at: string }[]
}

export function Admin() {
  return <>
    <PageHeading title="Administration" subtitle="Review application usage, failed lookups, and audit activity." />
    <AdminUsagePanel />
  </>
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
