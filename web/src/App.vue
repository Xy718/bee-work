<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  BarChart3,
  BookOpen,
  Check,
  Copy,
  Folder,
  Hexagon,
  LogOut,
  Plus,
  Radio,
  RefreshCw,
  Terminal,
  Trash2,
  X,
} from 'lucide-vue-next'
import { api } from '@/services/api'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import { useAuthStore } from '@/stores/auth'
import { setLocale as setLocaleValue } from '@/i18n'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip'

interface BridgeNodeSummary {
  id: string
  name: string
  hostname: string
  status: string
  allowed_roots: string[]
  providers_report: Array<{
    provider_id: string
    display_name: string
    available: boolean
  }>
}

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const showNav = computed(
  () =>
    auth.initialized &&
    !auth.sessionError &&
    route.name !== 'login' &&
    (auth.authenticated || !auth.authRequired),
)

async function retryConnectServer() {
  try {
    await auth.fetchSession()
    if (auth.authRequired && !auth.authenticated && route.name !== 'login') {
      await router.replace({ name: 'login' })
    } else {
      await loadBridgeNodes()
    }
  } catch {
    // sessionError already updated in store
  }
}

const navItems = computed(() => [
  {
    to: '/',
    label: t('nav.workspaces'),
    icon: Hexagon,
    active: route.path === '/' || route.path.startsWith('/workspaces'),
  },
  {
    to: '/sessions',
    label: t('nav.sessions'),
    icon: Terminal,
    active: route.path.startsWith('/sessions'),
  },
  {
    to: '/skills',
    label: t('nav.skills'),
    icon: BookOpen,
    active: route.path.startsWith('/skills'),
  },
  {
    to: '/usage',
    label: t('nav.usage'),
    icon: BarChart3,
    active: route.path.startsWith('/usage'),
  },
])

// Lightweight top-right Bridge Status Capsule & Pairing Modal
const bridgeOpen = ref(false)
const nodes = ref<BridgeNodeSummary[]>([])
const loadingNodes = ref(false)
const bridgeInitialized = ref(false)
const showAddForm = ref(false)
const newNodeName = ref('')
const pairCommand = ref('')
const copiedPair = ref(false)
const pairError = ref('')

const onlineCount = computed(() => nodes.value.filter((n) => n.status === 'online').length)

async function loadBridgeNodes() {
  if (!showNav.value) return
  loadingNodes.value = true
  try {
    const { data } = await api.get('/devices')
    nodes.value = data.items || []
  } catch {
    // ignore background status fetch failure
  } finally {
    loadingNodes.value = false
    bridgeInitialized.value = true
  }
}

async function createBridgePair() {
  if (!newNodeName.value.trim()) return
  pairError.value = ''
  try {
    const { data } = await api.post('/devices', { name: newNodeName.value.trim() })
    pairCommand.value = data.pair_command
    newNodeName.value = ''
    await loadBridgeNodes()
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    pairError.value = msg || t('bridge.generateFailed')
  }
}

async function copyPairCommand() {
  if (!pairCommand.value) return
  await navigator.clipboard.writeText(pairCommand.value)
  copiedPair.value = true
  setTimeout(() => {
    copiedPair.value = false
  }, 1500)
}

async function refreshNodeProbe(id: string) {
  await api.post(`/devices/${id}/refresh-probe`)
  setTimeout(loadBridgeNodes, 700)
}

async function removeNode(id: string) {
  await api.delete(`/devices/${id}`)
  await loadBridgeNodes()
}

function openBridgeModal() {
  pairCommand.value = ''
  pairError.value = ''
  showAddForm.value = nodes.value.length === 0
  bridgeOpen.value = true
  loadBridgeNodes()
}

function toggleLocale() {
  setLocaleValue(locale.value === 'zh-CN' ? 'en-US' : 'zh-CN')
}

function handleLogout() {
  auth.logout()
  router.push('/login')
}

const pendingRoutePath = ref(typeof window !== 'undefined' ? window.location.pathname : '')
const removeBeforeGuard = router.beforeEach((to) => {
  pendingRoutePath.value = to.path
  return true
})
const removeAfterGuard = router.afterEach(() => {
  pendingRoutePath.value = ''
})

const fallbackSkeletonKind = computed(() => {
  const p = pendingRoutePath.value || route.path || (typeof window !== 'undefined' ? window.location.pathname : '')
  if (p.startsWith('/workspaces/')) return 'workspace'
  if (p === '/') return 'home'
  if (p.startsWith('/skills')) return 'skills'
  if (p.startsWith('/usage')) return 'usage'
  return 'sessions'
})

let pollTimer: ReturnType<typeof setInterval> | null = null

watch(showNav, (val) => {
  if (val) loadBridgeNodes()
})

onMounted(() => {
  loadBridgeNodes()
  window.addEventListener('open-bridge-modal', openBridgeModal)
  pollTimer = setInterval(() => {
    if (showNav.value) loadBridgeNodes()
  }, 20000)
})

onUnmounted(() => {
  removeBeforeGuard()
  removeAfterGuard()
  window.removeEventListener('open-bridge-modal', openBridgeModal)
  if (pollTimer) clearInterval(pollTimer)
})
</script>

<template>
  <div class="min-h-screen flex flex-col bg-background text-foreground">
    <header
      v-if="showNav"
      class="h-12 border-b border-zinc-800/90 bg-zinc-950/95 backdrop-blur px-4 flex items-center justify-between sticky top-0 z-30"
    >
      <div class="flex items-center gap-6">
        <router-link to="/" class="flex items-center gap-2 font-semibold tracking-tight text-sm text-zinc-100">
          <span class="w-6 h-6 rounded-md bg-amber-500 text-zinc-950 flex items-center justify-center">
            <Hexagon class="w-3.5 h-3.5 stroke-[2.5]" />
          </span>
          <span class="font-mono tracking-tight">{{ t('app.name') }}</span>
        </router-link>

        <nav class="flex items-center gap-1">
          <router-link
            v-for="item in navItems"
            :key="item.to"
            :to="item.to"
            class="px-2.5 py-1.5 rounded-md text-xs font-medium flex items-center gap-1.5 transition-colors duration-150"
            :class="
              item.active
                ? 'bg-zinc-800/90 text-amber-400'
                : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900'
            "
          >
            <component :is="item.icon" class="w-3.5 h-3.5" />
            <span>{{ item.label }}</span>
          </router-link>
        </nav>
      </div>

      <div class="flex items-center gap-1.5">
        <!-- Compact Top-Right Bridge Status Capsule -->
        <Skeleton
          v-if="!bridgeInitialized && loadingNodes"
          class="h-[26px] w-[92px] rounded-full"
        />
        <button
          v-else
          type="button"
          class="px-2.5 py-1 rounded-full border text-xs font-mono flex items-center gap-1.5 transition-colors"
          :class="
            onlineCount > 0
              ? 'border-zinc-800 bg-zinc-900/90 text-zinc-200 hover:border-amber-500/40'
              : 'border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20'
          "
          @click="openBridgeModal"
        >
          <span
            class="w-1.5 h-1.5 rounded-full"
            :class="onlineCount > 0 ? 'bg-emerald-500' : 'bg-amber-400 animate-pulse'"
          />
          <span>{{ onlineCount > 0 ? t('nav.bridgeOnline', { count: onlineCount }) : t('nav.connectBridge') }}</span>
        </button>

        <span
          v-if="auth.mode === 'local_bypass'"
          class="text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
        >
          {{ t('nav.localBypass') }}
        </span>
        <button
          type="button"
          class="px-2 py-1 rounded-md text-xs font-mono text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 transition-colors"
          @click="toggleLocale"
        >
          {{ t('nav.switchLocale') }}
        </button>
        <button
          v-if="auth.authRequired && auth.authenticated"
          type="button"
          :aria-label="t('nav.logout')"
          class="px-2 py-1 rounded-md text-xs text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 transition-colors flex items-center gap-1"
          @click="handleLogout"
        >
          <LogOut class="w-3.5 h-3.5" />
          <span class="hidden sm:inline">{{ t('nav.logout') }}</span>
        </button>
      </div>
    </header>

    <main class="flex-1 flex flex-col min-h-0">
      <div
        v-if="!auth.initialized && auth.loading"
        aria-busy="true"
        class="flex-1 flex flex-col bg-[#0a0a0b] overflow-hidden"
      >
        <div class="h-12 border-b border-zinc-800/90 bg-zinc-950/95 px-4 flex items-center justify-between shrink-0">
          <div class="flex items-center gap-6">
            <div class="flex items-center gap-2">
              <Skeleton class="w-6 h-6 rounded-md" />
              <Skeleton class="h-4 w-[68px]" />
            </div>
            <div class="flex items-center gap-1">
              <Skeleton class="h-[30px] w-[58px] rounded-md" />
              <Skeleton class="h-[30px] w-[58px] rounded-md" />
              <Skeleton class="h-[30px] w-[58px] rounded-md" />
              <Skeleton class="h-[30px] w-[58px] rounded-md" />
            </div>
          </div>
          <div class="flex items-center gap-1.5">
            <Skeleton class="h-[26px] w-[92px] rounded-full" />
            <Skeleton class="h-6 w-8 rounded-md" />
            <Skeleton class="h-6 w-14 rounded-md" />
          </div>
        </div>
        <div class="flex-1 flex min-h-0">
          <div class="w-60 border-r border-zinc-800/80 bg-zinc-950/95 flex flex-col justify-between shrink-0">
            <div>
              <div class="h-11 px-3.5 border-b border-zinc-800/80 flex items-center justify-between">
                <Skeleton class="h-4 w-28" />
                <Skeleton class="h-6 w-12" />
              </div>
              <div class="px-2.5 py-3 space-y-2">
                <Skeleton class="h-[34px] w-full rounded-md" />
                <div class="pl-3 border-l border-zinc-800 ml-2.5 space-y-1.5 py-0.5">
                  <Skeleton class="h-[38px] w-full rounded-md" />
                </div>
              </div>
            </div>
            <div class="p-2.5 border-t border-zinc-800/80">
              <Skeleton class="h-8 w-full rounded-md" />
            </div>
          </div>
          <div class="flex-1 relative bg-[#0a0a0b]">
            <div class="w-72 h-[360px] absolute top-3 right-3 rounded-lg border border-zinc-800 bg-zinc-950/90 p-3.5 flex flex-col justify-between">
              <div class="space-y-2">
                <div class="flex items-center gap-2">
                  <Skeleton class="h-5 w-8" />
                  <Skeleton class="h-4 w-10" />
                </div>
                <Skeleton class="h-5 w-36" />
                <Skeleton class="h-3.5 w-28" />
              </div>
              <div class="space-y-1">
                <Skeleton v-for="r in 4" :key="`boot-st-${r}`" class="h-[30px] w-full rounded" />
              </div>
              <div class="pt-2 border-t border-zinc-800/80 flex items-center justify-between">
                <Skeleton class="w-7 h-7 rounded" />
                <Skeleton class="h-7 w-24 rounded-md" />
              </div>
            </div>
          </div>
        </div>
      </div>

      <div
        v-else-if="!auth.initialized && auth.sessionError"
        class="flex-1 flex items-center justify-center bg-[#0a0a0b] px-4"
      >
        <div class="w-full max-w-sm rounded-lg border border-zinc-800 bg-zinc-950 p-6 text-center space-y-4">
          <div class="w-10 h-10 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-400 flex items-center justify-center mx-auto">
            <Hexagon class="w-5 h-5 stroke-[2]" />
          </div>
          <div class="space-y-1">
            <div class="text-sm font-medium text-zinc-100">{{ t('app.cannotConnectServer') }}</div>
            <div class="text-xs text-zinc-400 font-mono">{{ auth.sessionError }}</div>
          </div>
          <Button size="sm" class="h-8 text-xs gap-1.5" @click="retryConnectServer">
            <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': auth.loading }" />
            {{ t('app.retryConnect') }}
          </Button>
        </div>
      </div>

      <router-view v-else v-slot="{ Component }">
        <component :is="Component" v-if="Component" />

        <!-- Route Chunk Download Skeleton (Pixel-Matched to Each Target View) -->
        <div
          v-else-if="fallbackSkeletonKind === 'workspace'"
          aria-busy="true"
          class="flex-none w-full h-[calc(100dvh-3rem)] flex flex-col overflow-hidden bg-[#0a0a0b]"
        >
          <div class="h-11 border-b border-zinc-800/80 px-3.5 flex items-center justify-between bg-zinc-950 shrink-0">
            <div class="flex items-center gap-2">
              <Skeleton class="w-7 h-7 rounded-md" />
              <Skeleton class="h-5 w-[124px] ml-0.5" />
              <Skeleton class="h-[23px] w-[50px] rounded" />
            </div>
            <div class="flex items-center gap-2">
              <Skeleton class="h-7 w-[89px] rounded-md" />
              <Skeleton class="h-7 w-[69px] rounded-md" />
              <Skeleton class="h-7 w-[89px] rounded-md" />
            </div>
          </div>
          <div class="flex-1 flex min-h-0 overflow-hidden">
            <div class="w-80 md:w-[360px] lg:w-[410px] xl:w-[460px] h-full shrink-0 border-r border-zinc-800/80 flex flex-col min-h-0 overflow-hidden bg-zinc-950/85">
              <div class="h-10 px-3.5 border-b border-zinc-800/80 flex items-center justify-between shrink-0 bg-zinc-950">
                <div class="flex items-center gap-2">
                  <Skeleton class="w-3.5 h-3.5 rounded-xs" />
                  <Skeleton class="h-4 w-8" />
                  <Skeleton class="h-3.5 w-5" />
                </div>
                <Skeleton class="h-[21px] w-[101px] rounded" />
              </div>
              <div class="flex-1 min-h-0 p-3.5 flex flex-col justify-end space-y-2.5 overflow-y-auto [scrollbar-gutter:stable]">
                <div class="h-[71px] rounded-md border border-amber-500/20 bg-amber-500/[0.03] p-3 flex flex-col justify-between shrink-0">
                  <Skeleton class="h-3.5 w-24" />
                  <Skeleton class="h-4 w-28" />
                </div>
                <div
                  v-for="cb in 2"
                  :key="`rchunk-s-${cb}`"
                  class="h-[71px] rounded-md border border-zinc-800/90 bg-zinc-900/55 p-3 flex flex-col justify-between shrink-0"
                >
                  <div class="flex items-center justify-between gap-2">
                    <div class="flex items-center gap-1.5">
                      <Skeleton class="w-3.5 h-3.5 rounded-full shrink-0" />
                      <Skeleton class="h-3.5" :class="cb === 1 ? 'w-24' : 'w-20'" />
                    </div>
                    <Skeleton class="h-3.5 w-32" />
                  </div>
                  <Skeleton class="h-4" :class="cb === 1 ? 'w-11/12' : 'w-4/5'" />
                </div>
                <div
                  v-for="cb2 in 2"
                  :key="`rchunk-m-${cb2}`"
                  class="h-[92px] rounded-md border border-zinc-800/90 bg-zinc-900/55 p-3 flex flex-col justify-between shrink-0"
                >
                  <div class="flex items-center justify-between gap-2">
                    <div class="flex items-center gap-1.5">
                      <Skeleton class="w-3.5 h-3.5 rounded-full shrink-0" />
                      <Skeleton class="h-3.5 w-24" />
                    </div>
                    <Skeleton class="h-3.5 w-32" />
                  </div>
                  <div class="space-y-1.5">
                    <Skeleton class="h-4 w-full" />
                    <Skeleton class="h-4" :class="cb2 === 1 ? 'w-2/5' : 'w-1/3'" />
                  </div>
                </div>
              </div>
              <div class="px-3 pb-3 pt-2 shrink-0 bg-zinc-950">
                <div class="rounded-2xl border border-zinc-800/85 bg-zinc-900/50 p-1">
                  <div class="h-8 px-2 py-1 flex items-center gap-1">
                    <Skeleton class="h-6 w-[112px] rounded-md" />
                    <Skeleton class="h-6 w-[76px] rounded-md" />
                  </div>
                  <div class="h-[82px] rounded-[13px] border border-zinc-800/95 bg-[#0b0b0e] px-3 pt-2.5 pb-2 flex flex-col justify-between">
                    <Skeleton class="h-4 w-52" />
                    <div class="flex items-center justify-between">
                      <div class="flex items-center gap-1">
                        <Skeleton class="w-7 h-7 rounded-lg" />
                        <Skeleton class="w-7 h-7 rounded-lg" />
                        <Skeleton class="h-7 w-[58px] rounded-lg" />
                      </div>
                      <Skeleton class="w-7 h-7 rounded-full" />
                    </div>
                  </div>
                </div>
              </div>
            </div>
            <div class="flex-1 relative bg-[#0a0a0b]">
              <div class="absolute top-3.5 left-3.5 w-[116px] h-[55px] px-3 py-2 rounded bg-zinc-950/65 border border-zinc-800/70 flex flex-col justify-between">
                <div class="flex items-center justify-between">
                  <Skeleton class="h-3.5 w-10" />
                  <Skeleton class="w-3 h-3" />
                </div>
                <Skeleton class="h-3.5 w-[90px]" />
              </div>
              <div class="absolute top-3.5 right-3.5 w-[88px] h-8 rounded-md bg-zinc-950/80 border border-zinc-800/80 px-1.5 flex items-center justify-between">
                <Skeleton class="w-5 h-5 rounded-xs" />
                <Skeleton class="w-5 h-5 rounded-xs" />
                <Skeleton class="w-5 h-5 rounded-xs" />
              </div>
            </div>
          </div>
        </div>

        <div
          v-else-if="fallbackSkeletonKind === 'home'"
          aria-busy="true"
          class="flex-none h-[calc(100dvh-3rem)] w-full bg-[#0a0a0b] flex overflow-hidden relative"
        >
          <div class="w-60 shrink-0 border-r border-zinc-800/80 bg-zinc-950/95 flex flex-col justify-between">
            <div>
              <div class="h-11 px-3.5 border-b border-zinc-800/80 flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <Skeleton class="h-4 w-14" />
                  <Skeleton class="h-[17px] w-[67px]" />
                </div>
                <div class="flex items-center gap-1">
                  <Skeleton class="w-6 h-6 rounded" />
                  <Skeleton class="w-6 h-6 rounded" />
                </div>
              </div>
              <div class="px-2.5 py-3">
                <Skeleton class="h-[34px] w-full mb-2 rounded-md" />
                <div class="pl-3 border-l border-zinc-800 ml-2.5 space-y-1.5 py-0.5">
                  <Skeleton class="h-[38px] w-full rounded-md" />
                </div>
              </div>
            </div>
            <div class="p-2.5 border-t border-zinc-800/80">
              <Skeleton class="w-full h-8 rounded-md" />
            </div>
          </div>
          <div class="flex-1 relative">
            <div class="w-72 h-[360px] absolute top-3 right-3 rounded-lg border border-zinc-800 bg-zinc-950/90 p-3.5 flex flex-col justify-between">
              <div class="space-y-3">
                <div class="space-y-1">
                  <div class="flex items-center gap-2">
                    <Skeleton class="h-[22px] w-8" />
                    <Skeleton class="h-4 w-10" />
                  </div>
                  <Skeleton class="h-5 w-36 mt-1" />
                  <Skeleton class="h-4 w-28" />
                </div>
                <div class="h-8 flex flex-col justify-between">
                  <Skeleton class="h-3.5 w-full" />
                  <Skeleton class="h-3.5 w-3/4" />
                </div>
                <div class="space-y-1.5 pt-1 border-t border-zinc-800/80">
                  <div class="flex items-center justify-between">
                    <Skeleton class="h-3.5 w-10" />
                    <Skeleton class="h-3.5 w-4" />
                  </div>
                  <div class="space-y-1">
                    <Skeleton v-for="st in 4" :key="`hchunk-st-${st}`" class="h-[30px] w-full rounded" />
                  </div>
                </div>
              </div>
              <div class="pt-2 border-t border-zinc-800/80 flex items-center justify-between">
                <Skeleton class="w-7 h-7 rounded" />
                <Skeleton class="h-7 w-[92px] rounded-md" />
              </div>
            </div>
          </div>
        </div>

        <div
          v-else-if="fallbackSkeletonKind === 'skills'"
          aria-busy="true"
          class="max-w-5xl mx-auto w-full p-6 space-y-5"
        >
          <div class="flex items-center justify-between gap-3">
            <div class="flex items-center gap-2.5">
              <Skeleton class="h-7 w-12" />
              <Skeleton class="h-[22px] w-[76px]" />
            </div>
            <div class="flex items-center gap-2">
              <Skeleton class="h-8 w-56 rounded-md" />
              <Skeleton class="h-8 w-[68px] rounded-md" />
            </div>
          </div>
          <div class="flex flex-wrap items-center gap-1.5">
            <Skeleton class="h-[26px] w-[47px] rounded-md" />
            <Skeleton class="h-[26px] w-[101px] rounded-md" />
            <Skeleton class="h-[26px] w-[73px] rounded-md" />
            <Skeleton class="h-[26px] w-[65px] rounded-md" />
            <Skeleton class="h-[26px] w-[58px] rounded-md" />
            <Skeleton class="h-[26px] w-[87px] rounded-md" />
          </div>
          <div class="grid md:grid-cols-2 lg:grid-cols-3 gap-3.5">
            <Skeleton v-for="sk in 9" :key="`skchunk-${sk}`" class="h-[182px] w-full rounded-lg" />
          </div>
        </div>

        <div
          v-else-if="fallbackSkeletonKind === 'usage'"
          aria-busy="true"
          class="max-w-5xl mx-auto w-full p-6 space-y-5"
        >
          <div class="flex items-center justify-between gap-3">
            <div class="flex items-center gap-2.5">
              <Skeleton class="h-7 w-12" />
              <Skeleton class="h-[22px] w-16" />
            </div>
            <Skeleton class="h-8 w-[68px] rounded-md" />
          </div>
          <div class="grid sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
            <Skeleton v-for="k in 4" :key="`uchunk-k-${k}`" class="h-[107px] w-full rounded-lg" />
          </div>
          <div class="grid md:grid-cols-2 gap-3.5">
            <Skeleton class="h-[337px] w-full rounded-lg" />
            <Skeleton class="h-[337px] w-full rounded-lg" />
          </div>
          <Skeleton class="h-[470px] w-full rounded-lg" />
        </div>

        <div v-else aria-busy="true" class="max-w-5xl mx-auto w-full p-6 space-y-5">
          <div class="flex items-center justify-between gap-3">
            <div class="flex items-center gap-2.5">
              <Skeleton class="h-7 w-12" />
              <Skeleton class="h-[22px] w-[76px]" />
            </div>
            <div class="flex items-center gap-2">
              <Skeleton class="h-8 w-52 rounded-md" />
              <Skeleton class="h-8 w-[68px] rounded-md" />
              <Skeleton class="h-8 w-[88px] rounded-md" />
            </div>
          </div>
          <div class="flex flex-wrap items-center gap-1.5">
            <Skeleton class="h-[26px] w-[71px] rounded-md" />
            <Skeleton class="h-[26px] w-[82px] rounded-md" />
            <Skeleton class="h-[26px] w-[79px] rounded-md" />
            <Skeleton class="h-[26px] w-[105px] rounded-md" />
          </div>
          <div class="grid gap-2.5">
            <Skeleton v-for="pk in 4" :key="`pchunk-${pk}`" class="h-[100px] w-full rounded-lg" />
            <Skeleton v-for="pk2 in 2" :key="`pchunk2-${pk2}`" class="h-[71px] w-full rounded-lg" />
          </div>
        </div>
      </router-view>
    </main>

    <!-- Lightweight Bridge Connection & Pairing Dialog -->
    <Dialog v-model:open="bridgeOpen">
      <DialogContent
        :show-close-button="false"
        class="sm:max-w-[520px] w-[calc(100vw-28px)] max-h-[82vh] p-0 gap-0 rounded-[5px] overflow-hidden bg-[#0b0b0d] border border-zinc-800/85 shadow-[0_24px_64px_rgba(0,0,0,0.86)] focus:outline-none focus-visible:outline-none focus-visible:ring-0 flex flex-col text-xs"
        @open-auto-focus.prevent
      >
        <div class="h-px w-full bg-gradient-to-r from-amber-400/75 via-amber-500/20 to-transparent shrink-0" />

        <TooltipProvider :delay-duration="220">
          <!-- Aligned Tactical Header Bar -->
          <div class="h-[46px] px-4 border-b border-zinc-800/80 bg-[#0e0e11] flex items-center justify-between gap-3 shrink-0">
            <div class="flex items-center gap-2 min-w-0">
              <Radio class="w-4 h-4 text-amber-400 shrink-0" />
              <DialogTitle class="text-[13px] leading-none font-semibold text-zinc-100 truncate">
                {{ t('bridge.title') }}
              </DialogTitle>
              <span
                v-if="nodes.length > 0"
                class="px-1.5 py-0.5 rounded-[3px] border border-zinc-800 bg-zinc-900 font-mono text-[10px] leading-none text-zinc-400 tabular-nums shrink-0"
              >
                {{ onlineCount }}/{{ nodes.length }}
              </span>
            </div>

            <div class="flex items-center gap-1.5 shrink-0">
              <Tooltip>
                <TooltipTrigger as-child>
                  <button
                    type="button"
                    :aria-label="t('common.refresh')"
                    class="h-7 w-7 rounded-[4px] border border-zinc-800 bg-zinc-900/80 text-zinc-400 hover:text-zinc-100 hover:border-zinc-700 inline-flex items-center justify-center transition-colors cursor-pointer focus:outline-none"
                    @click="loadBridgeNodes"
                  >
                    <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loadingNodes }" />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="bottom">
                  {{ t('common.refresh') }}
                </TooltipContent>
              </Tooltip>

              <button
                type="button"
                class="h-7 px-2.5 rounded-[4px] border text-xs leading-none font-medium inline-flex items-center gap-1 transition-colors cursor-pointer focus:outline-none"
                :class="
                  showAddForm
                    ? 'border-amber-500/50 bg-amber-500/20 text-amber-200'
                    : 'border-amber-500/35 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25 hover:text-amber-200'
                "
                @click="
                  showAddForm = !showAddForm;
                  pairCommand = ''
                "
              >
                <Plus class="w-3.5 h-3.5 shrink-0" />
                <span>{{ t('bridge.addTerminal') }}</span>
              </button>

              <button
                type="button"
                :aria-label="t('common.close')"
                class="h-7 w-7 rounded-[4px] text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/70 inline-flex items-center justify-center transition-colors cursor-pointer focus:outline-none"
                @click="bridgeOpen = false"
              >
                <X class="w-4 h-4" />
              </button>
            </div>
          </div>

          <!-- Dialog Body -->
          <div class="p-4 space-y-3 overflow-y-auto min-h-0">
            <!-- Inline Pair Command Generator -->
            <div v-if="showAddForm || pairCommand" class="rounded-[4px] border border-zinc-800 bg-zinc-900/60 p-3 space-y-2.5">
              <form v-if="!pairCommand" class="flex gap-2" @submit.prevent="createBridgePair">
                <Input v-model="newNodeName" :placeholder="t('bridge.nodePlaceholder')" class="h-8 text-xs bg-zinc-950 border-zinc-800" />
                <Button type="submit" size="sm" class="h-8 text-xs shrink-0" :disabled="!newNodeName.trim()">
                  {{ t('bridge.generateCmd') }}
                </Button>
              </form>
              <div v-else class="space-y-2">
                <pre class="p-2.5 rounded bg-zinc-950 border border-zinc-800 text-[11px] font-mono overflow-x-auto whitespace-pre-wrap break-all text-zinc-200">{{ pairCommand }}</pre>
                <div class="flex items-center justify-between">
                  <Button variant="secondary" size="sm" class="h-7 text-xs gap-1" @click="copyPairCommand">
                    <Check v-if="copiedPair" class="w-3 h-3 text-emerald-400" />
                    <Copy v-else class="w-3 h-3" />
                    {{ copiedPair ? t('bridge.copied') : t('bridge.copyPairCmd') }}
                  </Button>
                  <button
                    type="button"
                    class="text-xs text-zinc-500 hover:text-zinc-300 cursor-pointer"
                    @click="
                      pairCommand = '';
                      showAddForm = false
                    "
                  >
                    {{ t('bridge.collapse') }}
                  </button>
                </div>
              </div>
              <p v-if="pairError" class="text-xs text-destructive">{{ pairError }}</p>
            </div>

            <!-- Connected Bridge Nodes -->
            <div v-if="loadingNodes && nodes.length === 0" aria-busy="true" class="space-y-2">
              <div
                v-for="n in 1"
                :key="`bridge-skel-${n}`"
                class="h-[62px] rounded-[4px] border border-zinc-800/80 bg-zinc-900/35 px-3.5 py-2.5 flex items-center justify-between gap-3"
              >
                <div class="space-y-1.5 min-w-0 flex-1">
                  <div class="flex items-center gap-2">
                    <Skeleton class="w-2 h-2 rounded-full shrink-0" />
                    <Skeleton class="h-4 w-28" />
                    <Skeleton class="h-[22px] w-16" />
                    <Skeleton class="h-[22px] w-16" />
                    <Skeleton class="h-[22px] w-20" />
                  </div>
                  <div class="flex items-center gap-1.5">
                    <Skeleton class="w-3 h-3 shrink-0" />
                    <Skeleton class="h-4 w-44" />
                  </div>
                </div>
                <div class="flex items-center gap-1 shrink-0">
                  <Skeleton class="w-7 h-7 rounded-[4px]" />
                  <Skeleton class="w-7 h-7 rounded-[4px]" />
                </div>
              </div>
            </div>

            <div v-else-if="nodes.length === 0" class="py-6 text-center text-zinc-500">
              {{ t('bridge.emptyNodes') }}
            </div>

            <div v-else class="space-y-2 max-h-64 overflow-y-auto">
              <div
                v-for="node in nodes"
                :key="node.id"
                class="rounded-[4px] border border-zinc-800/90 bg-zinc-900/45 px-3.5 py-2.5 flex items-center justify-between gap-3"
              >
                <div class="space-y-1.5 min-w-0 flex-1">
                  <div class="flex items-center gap-2 flex-wrap min-w-0">
                    <span
                      class="w-2 h-2 rounded-full shrink-0"
                      :class="
                        node.status === 'online'
                          ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.65)]'
                          : 'bg-zinc-600'
                      "
                    />
                    <span class="font-medium text-zinc-100 truncate">{{ node.name }}</span>
                    <div class="flex items-center gap-1 flex-wrap">
                      <span
                        v-for="p in node.providers_report.filter((x) => x.available)"
                        :key="p.provider_id"
                        class="inline-flex items-center gap-1 text-[10.5px] font-mono px-1.5 py-0.5 rounded bg-zinc-950/90 text-zinc-200 border border-zinc-800 shrink-0"
                      >
                        <ProviderGlyph :provider-id="p.provider_id" class="w-3 h-3 shrink-0" />
                        {{ p.display_name }}
                      </span>
                    </div>
                  </div>
                  <div
                    v-if="node.allowed_roots?.length"
                    class="flex items-center gap-1.5 text-[11px] font-mono text-zinc-400 min-w-0"
                  >
                    <Folder class="w-3 h-3 text-amber-400/75 shrink-0" />
                    <span class="truncate">{{ node.allowed_roots.join(', ') }}</span>
                  </div>
                </div>

                <div class="flex items-center gap-1 shrink-0">
                  <Tooltip v-if="node.status === 'online'">
                    <TooltipTrigger as-child>
                      <button
                        type="button"
                        :aria-label="t('bridge.rescanAgents')"
                        class="h-7 w-7 rounded-[4px] text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 inline-flex items-center justify-center transition-colors cursor-pointer focus:outline-none"
                        @click="refreshNodeProbe(node.id)"
                      >
                        <RefreshCw class="w-3.5 h-3.5" />
                      </button>
                    </TooltipTrigger>
                    <TooltipContent side="top">
                      {{ t('bridge.rescanAgents') }}
                    </TooltipContent>
                  </Tooltip>

                  <Tooltip>
                    <TooltipTrigger as-child>
                      <button
                        type="button"
                        :aria-label="t('bridge.unbind')"
                        class="h-7 w-7 rounded-[4px] text-zinc-500 hover:text-red-400 hover:bg-red-950/30 inline-flex items-center justify-center transition-colors cursor-pointer focus:outline-none"
                        @click="removeNode(node.id)"
                      >
                        <Trash2 class="w-3.5 h-3.5" />
                      </button>
                    </TooltipTrigger>
                    <TooltipContent side="top">
                      {{ t('bridge.unbind') }}
                    </TooltipContent>
                  </Tooltip>
                </div>
              </div>
            </div>
          </div>
        </TooltipProvider>
      </DialogContent>
    </Dialog>
  </div>
</template>
