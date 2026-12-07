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
  const authRequired = ref(false)
  const authenticated = ref(false)
  const mode = ref<string>('unauthenticated')
  const user = ref<UserInfo | null>(null)

  async function fetchSession() {
    const { data } = await api.get('/auth/session')
    authRequired.value = Boolean(data.auth_required)
    authenticated.value = Boolean(data.authenticated)
    mode.value = data.mode || 'unauthenticated'
    user.value = data.user || null
    initialized.value = true
    return data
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
    authRequired,
    authenticated,
    mode,
    user,
    fetchSession,
    login,
    logout,
  }
})
