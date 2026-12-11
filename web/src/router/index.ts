import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/',
      name: 'home',
      component: () => import('@/views/HomeView.vue'),
    },
    {
      path: '/sessions',
      name: 'sessions',
      component: () => import('@/views/SessionsView.vue'),
    },
    {
      path: '/devices',
      redirect: '/sessions',
    },
    {
      path: '/workspaces/:id',
      name: 'workspace-detail',
      component: () => import('@/views/WorkspaceView.vue'),
    },
    {
      path: '/skills',
      name: 'skills',
      component: () => import('@/views/SkillsView.vue'),
    },
    {
      path: '/usage',
      name: 'usage',
      component: () => import('@/views/UsageView.vue'),
    },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.initialized) {
    try {
      await auth.fetchSession()
    } catch {
      // 交由 App.vue 展示服务端连接异常与重试状态，避免空白黑屏
      return true
    }
  }
  if (to.meta.public) {
    if (auth.authenticated && to.name === 'login') {
      return { name: 'home' }
    }
    return true
  }
  if (auth.authRequired && !auth.authenticated) {
    return { name: 'login' }
  }
  return true
})

const CHUNK_RELOAD_KEY = 'bee_work_chunk_reload_ts'
router.onError((err, to) => {
  const msg = String(err?.message || '')
  if (
    msg.includes('Failed to fetch dynamically imported module') ||
    msg.includes('Importing a module script failed') ||
    msg.includes('Unable to preload CSS')
  ) {
    const lastTs = Number(sessionStorage.getItem(CHUNK_RELOAD_KEY) || '0')
    if (Date.now() - lastTs > 10000) {
      sessionStorage.setItem(CHUNK_RELOAD_KEY, String(Date.now()))
      window.location.assign(to.fullPath)
    }
  }
})

export default router
