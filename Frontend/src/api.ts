import axios from 'axios'
import { useEffect, useState } from 'react'

export const api = axios.create({
  baseURL: '/api',
  timeout: 300_000,
  headers: { 'X-Signalwork-Client': '1' },
})

export type User = {
  id: string
  full_name: string
  email: string
  is_admin: boolean
  email_notifications: boolean
  created_at: string
}
export type Status = 'matched' | 'unmatched' | 'error'
export type Lookup = {
  id: string
  ip_address: string
  company_id: string | null
  created_at: string
  status: Status
  error: string | null
  data: Record<string, string | undefined>
}
export type Page<T> = { items: T[]; total: number; page: number; limit: number }
export type Batch = { items: Lookup[]; unprocessed: string[]; retry_after: number | null }
export type Usage = { requests: number; reported_credits: number | null; requests_with_reported_credits: number }

export function errorText(error: unknown) {
  if (axios.isAxiosError(error)) {
    const detail = error.response?.data?.detail
    if (typeof detail === 'string') return detail
    if (!error.response) return 'The server could not be reached. Check that the backend is running and try again.'
  }
  return 'Something went wrong. Please try again.'
}

export function useResource<T>(path: string) {
  const [refresh, setRefresh] = useState(0)
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: true })
  useEffect(() => {
    const controller = new AbortController()
    setState({ loading: true })
    api.get<T>(path, { signal: controller.signal }).then(
      response => { if (!controller.signal.aborted) setState({ data: response.data, loading: false }) },
      error => { if (!controller.signal.aborted) setState({ error: errorText(error), loading: false }) },
    )
    return () => controller.abort()
  }, [path, refresh])
  return { ...state, reload: () => setRefresh(value => value + 1) }
}

export function csvCell(value: string | undefined | null) {
  let text = value ?? ''
  if (/^[\t\r\n]|^\s*[=+@-]/.test(text)) text = "'" + text
  return '"' + text.replaceAll('"', '""') + '"'
}

export function downloadCsv(contents: Blob | string, filename: string) {
  const blob = typeof contents === 'string' ? new Blob([contents], { type: 'text/csv;charset=utf-8' }) : contents
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 30_000)
}

export function formatDate(iso: string) {
  const instant = new Date(iso)
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(instant)
}
