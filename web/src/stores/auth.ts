import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api, setStoredToken } from '@/services/api'

export interface UserInfo {
  id: string
  username: string
  display_name: string
  is_admin: boolean
  must_change_password: boolean
}

export const useAuthStore = defineStore('auth', () => {
  const initialized = ref(false)
  const loading = ref(false)
  const sessionError = ref<string | null>(null)
  const authRequired = ref(false)
  const authenticated = ref(false)
  const mode = ref<string>('unauthenticated')
  const user = ref<UserInfo | null>(null)

  async function fetchSession() {
    loading.value = true
    sessionError.value = null
    try {
      const { data } = await api.get('/auth/session', { timeout: 6000 })
      authRequired.value = Boolean(data.auth_required)
      authenticated.value = Boolean(data.authenticated)
      mode.value = data.mode || 'unauthenticated'
      user.value = data.user || null
      initialized.value = true
      return data
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status
      sessionError.value = status
        ? `服务端暂不可用 (HTTP ${status})`
        : '服务端连接超时，请检查主机或网关状态'
      throw err
    } finally {
      loading.value = false
    }
  }

  async function login(username: string, password: string) {
    const { data } = await api.post('/auth/login', { username, password })
    setStoredToken(data.access_token)
    authenticated.value = true
    mode.value = 'jwt'
    user.value = data.user
  }

  function logout() {
    setStoredToken(null)
    authenticated.value = false
    user.value = null
  }

  return {
    initialized,
    loading,
    sessionError,
    authRequired,
    authenticated,
    mode,
    user,
    fetchSession,
    login,
    logout,
  }
})
