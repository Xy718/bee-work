import axios from 'axios'
import { i18n } from '@/i18n'

const TOKEN_KEY = 'bee_work_access_token'

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setStoredToken(token: string | null) {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token)
  } else {
    localStorage.removeItem(TOKEN_KEY)
  }
}

export const api = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
})

api.interceptors.request.use((config) => {
  const token = getStoredToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

api.interceptors.response.use(
  (resp) => resp,
  (err) => {
    if (err.response?.status === 401 && !window.location.pathname.startsWith('/login')) {
      setStoredToken(null)
    }
    return Promise.reject(err)
  },
)

export function extractApiError(err: unknown, fallback?: string): string {
  const defaultFallback = fallback ?? i18n.global.t('common.requestFailed')
  const respData = (err as { response?: { data?: unknown } })?.response?.data
  if (respData && typeof respData === 'object') {
    const detail = (respData as { detail?: unknown; message?: unknown }).detail
    if (typeof detail === 'string' && detail.trim()) {
      return detail.trim()
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const msgs = detail
        .map((item) => {
          if (typeof item === 'string') return item
          if (item && typeof item === 'object') {
            const msg = (item as { msg?: string }).msg || ''
            const loc = Array.isArray((item as { loc?: unknown[] }).loc)
              ? (item as { loc: unknown[] }).loc.filter((x) => x !== 'body').join('.')
              : ''
            return loc && msg ? `${loc}: ${msg}` : msg
          }
          return ''
        })
        .filter(Boolean)
      if (msgs.length > 0) return msgs.join('; ')
    }
    const message = (respData as { message?: unknown }).message
    if (typeof message === 'string' && message.trim()) {
      return message.trim()
    }
  }
  const rawMsg = (err as { message?: unknown })?.message
  if (typeof rawMsg === 'string' && rawMsg.trim()) {
    return rawMsg.trim()
  }
  return defaultFallback
}
