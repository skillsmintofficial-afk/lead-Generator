import axios from 'axios'
import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { api, errorText, type User } from './api'
import { Companies, CompanyDetails, Dashboard, History, LookupDetails, LookupPage } from './lookups'
import { AuthPage, Landing } from './public'
import { Admin, Settings } from './settings'
import { LoadState, PageHeading, Workspace } from './ui'
import './styles.css'

function App() {
  const [user, setUser] = useState<User | null>(null)
  const [auth, setAuth] = useState({ loading: true, error: '' })
  const [attempt, setAttempt] = useState(0)
  const navigate = useNavigate()
  const location = useLocation()
  useEffect(() => {
    const controller = new AbortController()
    setAuth({ loading: true, error: '' })
    api.get<User>('/auth/me', { signal: controller.signal }).then(
      response => { if (!controller.signal.aborted) { setUser(response.data); setAuth({ loading: false, error: '' }) } },
      error => { if (!controller.signal.aborted) {
        setAuth({ loading: false, error: axios.isAxiosError(error) && error.response?.status === 401 ? '' : errorText(error) })
      } },
    )
    const interceptor = api.interceptors.response.use(response => response, error => {
      if (axios.isAxiosError(error) && error.response?.status === 401 && !error.config?.url?.startsWith('/auth/')) setUser(null)
      return Promise.reject(error)
    })
    return () => { controller.abort(); api.interceptors.response.eject(interceptor) }
  }, [attempt])

  useEffect(() => {
    if (!location.hash) window.scrollTo({ top: 0 })
  }, [location.pathname, location.hash])

  function clearUser() {
    setUser(null)
    navigate('/login', { replace: true })
  }

  async function signOut() {
    await api.post('/auth/logout')
    clearUser()
  }

  return <>
    <a className="skip-link" href="#content">Skip to content</a>
    <Routes>
      <Route path="/" element={<Landing user={user} />} />
      {(['login', 'register', 'forgot-password', 'reset-password'] as const).map(mode =>
        <Route key={mode} path={'/' + mode} element={<AuthPage key={mode} mode={mode} user={user} setUser={setUser} />} />)}
      <Route path="/workspace" element={user ? <Workspace user={user} signOut={signOut} />
        : auth.loading || auth.error ? <main className="standalone" id="content"><LoadState loading={auth.loading} error={auth.error} retry={() => setAttempt(value => value + 1)} /></main>
          : <Navigate to="/login" replace />}>
        <Route index element={<Dashboard />} />
        <Route path="lookup" element={<LookupPage />} />
        <Route path="history" element={<History />} />
        <Route path="lookups/:id" element={<LookupDetails />} />
        <Route path="companies" element={<Companies />} />
        <Route path="companies/:id" element={<CompanyDetails />} />
        <Route path="settings" element={user && <Settings user={user} setUser={setUser} clearUser={clearUser} />} />
        <Route path="admin" element={user?.is_admin ? <Admin /> : <Navigate to="/workspace" replace />} />
      </Route>
      <Route path="*" element={<main className="standalone" id="content"><PageHeading title="Page not found" /><Link className="button primary" to="/">Go to homepage</Link></main>} />
    </Routes>
  </>
}

createRoot(document.getElementById('root')!).render(<BrowserRouter><App /></BrowserRouter>)
