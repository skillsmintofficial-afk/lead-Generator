import { LockKeyhole, ShieldCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { api, errorText, type User } from './api'
import { Brand, Notice } from './ui'

export function AdminLogin({ user, setUser }: { user: User | null; setUser: (user: User) => void }) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (user) return <Navigate to="/workspace" replace />

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setError('')
    setBusy(true)
    try {
      const response = await api.post<User>('/auth/login', Object.fromEntries(form))
      setUser(response.data)
      navigate('/workspace', { replace: true })
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return <div className="auth-page">
    <header className="auth-header">
      <div className="auth-header-inner">
        <Brand to="/login" />
        <span className="status-pill neutral"><ShieldCheck size={14} aria-hidden="true" /> Admin Console</span>
      </div>
    </header>
    <main className="auth-card panel" id="content">
      <div className="auth-badge"><LockKeyhole size={20} aria-hidden="true" /></div>
      <h1>Signalwork Admin</h1>
      <p>Sign in with your administrator credentials to access IP intelligence, company enrichment, and lookup history.</p>
      {error && <Notice tone="error">{error}</Notice>}
      <form className="form-stack" onSubmit={submit}>
        <label>Administrator email
          <input type="email" name="email" autoComplete="email" required maxLength={254} placeholder="admin@your-domain.com" />
        </label>
        <label>Password
          <input type="password" name="password" autoComplete="current-password" required maxLength={128} />
        </label>
        <button className="button primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in to workspace'}</button>
      </form>
      <p className="auth-footnote">Restricted administrator access. Sessions are secured with HTTP-only cookies.</p>
    </main>
  </div>
}
