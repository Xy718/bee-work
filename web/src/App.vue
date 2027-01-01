<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  BarChart3,
  BookOpen,
  Check,
  Copy,
  Hexagon,
  LogOut,
  Plus,
  Radio,
  RefreshCw,
  Terminal,
  Trash2,
} from 'lucide-vue-next'
import { api } from '@/services/api'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import { useAuthStore } from '@/stores/auth'
import { setLocale as setLocaleValue } from '@/i18n'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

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
        <button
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
          :title="t('nav.logout')"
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
        class="flex-1 flex flex-col items-center justify-center gap-3 bg-[#0a0a0b] text-zinc-400"
      >
        <Hexagon class="w-7 h-7 text-amber-500 animate-pulse stroke-[1.75]" />
        <span class="text-xs font-mono tracking-wide">{{ t('app.connectingServer') }}</span>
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

      <router-view v-else />
    </main>

    <!-- Lightweight Bridge Connection & Pairing Dialog -->
    <Dialog v-model:open="bridgeOpen">
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <div class="flex items-center justify-between pr-6">
            <DialogTitle class="flex items-center gap-2 text-sm">
              <Radio class="w-4 h-4 text-amber-400" />
              {{ t('bridge.title') }}
            </DialogTitle>
            <div class="flex items-center gap-1">
              <button
                type="button"
                :title="t('common.refresh')"
                class="p-1.5 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 transition-colors"
                @click="loadBridgeNodes"
              >
                <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loadingNodes }" />
              </button>
              <button
                type="button"
                class="px-2 py-1 rounded text-xs font-medium bg-amber-500/15 text-amber-400 hover:bg-amber-500/25 border border-amber-500/30 flex items-center gap-1 transition-colors"
                @click="
                  showAddForm = !showAddForm;
                  pairCommand = ''
                "
              >
                <Plus class="w-3 h-3" />
                {{ t('bridge.addTerminal') }}
              </button>
            </div>
          </div>
        </DialogHeader>

        <div class="space-y-3 py-1 text-xs">
          <!-- Inline Pair Command Generator -->
          <div v-if="showAddForm || pairCommand" class="rounded-md border border-zinc-800 bg-zinc-900/60 p-3 space-y-2.5">
            <form v-if="!pairCommand" class="flex gap-2" @submit.prevent="createBridgePair">
              <Input v-model="newNodeName" :placeholder="t('bridge.nodePlaceholder')" class="h-8 text-xs" />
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
                  class="text-xs text-zinc-500 hover:text-zinc-300"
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

          <!-- Connected Bridge Nodes (Clean 1-row cards, zero driver clutter) -->
          <div v-if="nodes.length === 0" class="py-6 text-center text-zinc-500">
            {{ t('bridge.emptyNodes') }}
          </div>

          <div v-else class="space-y-2 max-h-64 overflow-y-auto">
            <div
              v-for="node in nodes"
              :key="node.id"
              class="rounded-md border border-zinc-800 bg-zinc-900/40 px-3 py-2.5 flex items-center justify-between gap-2"
            >
              <div class="space-y-1 min-w-0">
                <div class="flex items-center gap-2">
                  <span
                    class="w-2 h-2 rounded-full shrink-0"
                    :class="node.status === 'online' ? 'bg-emerald-500' : 'bg-zinc-600'"
                  />
                  <span class="font-medium text-zinc-100 truncate">{{ node.name }}</span>
                  <div class="flex items-center gap-1">
                    <span
                      v-for="p in node.providers_report.filter((x) => x.available)"
                      :key="p.provider_id"
                      class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 text-zinc-200 border border-zinc-800"
                    >
                      <ProviderGlyph :provider-id="p.provider_id" class="w-3 h-3 shrink-0" />
                      {{ p.display_name }}
                    </span>
                  </div>
                </div>
                <div v-if="node.allowed_roots?.length" class="text-[10px] font-mono text-zinc-500 truncate">
                  {{ node.allowed_roots.join(', ') }}
                </div>
              </div>

              <div class="flex items-center gap-1 shrink-0">
                <button
                  v-if="node.status === 'online'"
                  type="button"
                  :title="t('bridge.rescanAgents')"
                  class="p-1.5 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 transition-colors"
                  @click="refreshNodeProbe(node.id)"
                >
                  <RefreshCw class="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  :title="t('bridge.unbind')"
                  class="p-1.5 rounded text-zinc-500 hover:text-red-400 hover:bg-red-950/30 transition-colors"
                  @click="removeNode(node.id)"
                >
                  <Trash2 class="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  </div>
</template>
