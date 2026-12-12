import { Building2, Download, FileText, Monitor, Search } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { api, errorText, type User } from './api'
import { Brand, Notice } from './ui'

export function Landing({ user }: { user: User | null }) {
  const start = user ? '/workspace' : '/register'
  return <div className="landing">
    <header className="site-header"><div className="marketing-width marketing-nav">
      <Brand /><nav aria-label="Main navigation"><a href="#product">Product</a><a href="#how-it-works">How it works</a><a href="#pricing">Pricing</a><a href="#faq">FAQ</a></nav>
      <div className="actions"><Link className="button secondary" to={user ? '/workspace' : '/login'}>{user ? 'Workspace' : 'Sign in'}</Link><Link className="button primary" to={start}>Get started</Link></div>
    </div></header>
    <main id="content">
      <section className="marketing-width hero" id="product">
        <div><h1>Turn website visitor IPs into business insights.</h1>
          <p>Submit your visitor IP addresses to find associated companies and review available business details.</p>
          <div className="actions"><Link className="button primary" to={start}>Get started</Link><a className="button secondary" href="#how-it-works">Explore platform</a></div>
        </div>
        <div className="hero-flow" aria-label="Visitor IPs, company lookup, company details">
          <div><Monitor aria-hidden="true" /><strong>Visitor IPs</strong></div><i aria-hidden="true" />
          <div className="focus-node"><Search aria-hidden="true" /><strong>Company lookup</strong></div><i aria-hidden="true" />
          <div><Building2 aria-hidden="true" /><strong>Company details</strong></div>
        </div>
      </section>
      <section className="how" id="how-it-works"><div className="marketing-width"><h2>How it works</h2><div className="how-grid">
        <article><FileText /><div><h3>Submit IPs</h3><p>Enter a single visitor IP address, paste a list, or upload a CSV.</p></div></article>
        <article><Search /><div><h3>Review matches</h3><p>See associated companies and available business information.</p></div></article>
        <article><Download /><div><h3>Export results</h3><p>Find previous lookups and export the results you need.</p></div></article>
      </div></div></section>
      <section className="marketing-width marketing-section" id="pricing"><h2>Pricing</h2><p>Pricing details will be published when plans are available.</p><Link className="button primary" to={start}>Get started</Link></section>
      <section className="marketing-width marketing-section faq" id="faq"><h2>Frequently asked questions</h2>
        <details><summary>What information can a lookup return?</summary><p>Available fields can include the associated organization, domain, network information, and IP location. Company details vary by match.</p></details>
        <details><summary>Can I submit several IPs at once?</summary><p>Yes. Enter one address per line or upload a CSV with an ip_address column. Each batch can include up to 20 public IP addresses.</p></details>
        <details><summary>What happens when there is no company match?</summary><p>The lookup is marked as unmatched and remains available in your history.</p></details>
        <details><summary>Does an IP lookup identify a person?</summary><p>Signalwork’s IP lookup returns company-level information where available.</p></details>
      </section>
    </main>
    <footer className="site-footer"><div className="marketing-width"><Brand /><a href="#faq">FAQ</a><Link to={user ? '/workspace' : '/login'}>{user ? 'Workspace' : 'Sign in'}</Link></div></footer>
  </div>
}

type Mode = 'login' | 'register' | 'forgot-password' | 'reset-password'
const titles: Record<Mode, string> = { login: 'Sign in', register: 'Create account', 'forgot-password': 'Reset password', 'reset-password': 'Set a new password' }

export function AuthPage({ mode, user, setUser }: { mode: Mode; user: User | null; setUser: (user: User) => void }) {
  const navigate = useNavigate()
  const location = useLocation()
  const [token] = useState(() => mode === 'reset-password' ? location.hash.slice(1) : '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  useEffect(() => {
    if (token) window.history.replaceState(window.history.state, '', location.pathname)
  }, [token, location.pathname])

  if (user && (mode === 'login' || mode === 'register')) return <Navigate to="/workspace" replace />
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setError('')
    setBusy(true)
    try {
      if (mode === 'forgot-password') {
        const response = await api.post<{ message: string }>('/auth/forgot-password', { email: form.get('email') })
        setMessage(response.data.message)
      } else if (mode === 'reset-password') {
        if (form.get('password') !== form.get('confirm_password')) {
          setError('Passwords must match.')
          return
        }
        await api.post('/auth/reset-password', { token, password: form.get('password') })
        setMessage('Your password was updated. You can now sign in.')
      } else {
        const response = await api.post<User>('/auth/' + mode, Object.fromEntries(form))
        setUser(response.data)
        navigate('/workspace', { replace: true })
      }
    } catch (error) {
      setError(errorText(error))
    } finally {
      setBusy(false)
    }
  }

  return <div className="auth-page"><header className="auth-header"><Brand /></header>
    <main className="auth-card panel" id="content">
      <h1>{titles[mode]}</h1>
      {mode === 'register' && <p>Get started with Signalwork.</p>}
      {mode === 'forgot-password' && <p>Enter your work email to request a password reset link.</p>}
      {error && <Notice tone="error">{error}</Notice>}
      {message ? <Notice tone="success">{message}</Notice> : mode === 'reset-password' && !token
        ? <Notice tone="error">Open the link from your password reset email, or request a new link.</Notice>
        : <form className="form-stack" onSubmit={submit}>
          {mode === 'register' && <label>Full name<input name="full_name" autoComplete="name" required maxLength={120} /></label>}
          {mode !== 'reset-password' && <label>Work email<input type="email" name="email" autoComplete="email" required maxLength={254} /></label>}
          {mode !== 'forgot-password' && <label>Password<input type="password" name="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} required minLength={mode === 'login' ? 1 : 12} maxLength={128} />{mode !== 'login' && <small>Use at least 12 characters.</small>}</label>}
          {mode === 'reset-password' && <label>Confirm password<input type="password" name="confirm_password" autoComplete="new-password" required minLength={12} maxLength={128} /></label>}
          <button className="button primary" disabled={busy}>{busy ? 'Please wait…' : mode === 'forgot-password' ? 'Send reset link' : mode === 'reset-password' ? 'Update password' : titles[mode]}</button>
        </form>}
      <div className="auth-links">
        {mode === 'login' ? <><Link to="/forgot-password">Forgot password?</Link><Link to="/register">Create account</Link></> : <Link to="/login">Back to sign in</Link>}
        {mode === 'reset-password' && !token && <Link to="/forgot-password">Request a new link</Link>}
      </div>
    </main>
  </div>
}
