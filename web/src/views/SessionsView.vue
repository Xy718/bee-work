<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowRight,
  ArrowUp,
  Folder,
  FolderOpen,
  FolderPlus,
  GitBranch,
  Hexagon,
  Monitor,
  Plus,
  Radio,
  RefreshCw,
  Search,
} from 'lucide-vue-next'
import { api } from '@/services/api'
import { floorCode } from '@/composables/useHiveLayout'
import { spiralLayout } from '@/composables/useHexLayout'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
} from '@/components/ui/select'

interface SharedSessionItem {
  external_session_id: string
  provider_id: string
  title: string
  working_dir: string
  updated_at: string
  git_branch?: string
  device_id: string
  device_name: string
}

interface AggregatedProviderItem {
  provider_id: string
  display_name: string
  available: boolean
}

interface DeviceProviderReport {
  provider_id: string
  display_name: string
  available: boolean
}

interface BridgeDeviceItem {
  id: string
  name: string
  status: string
  allowed_roots: string[]
  providers_report: DeviceProviderReport[]
}

interface RemoteDirEntry {
  name: string
  path: string
  is_dir: boolean
}

interface WorkspaceFloorItem {
  id: string
  slug: string
  name: string
  created_at?: string | null
  agents: Array<{
    id: string
    slug: string
    display_name: string
    provider_id: string
    external_session_id?: string | null
    hex_q: number
    hex_r: number
  }>
}

const router = useRouter()
const loading = ref(false)
const onlineNodes = ref(0)
const providers = ref<AggregatedProviderItem[]>([])
const devices = ref<BridgeDeviceItem[]>([])
const sessions = ref<SharedSessionItem[]>([])
const workspaces = ref<WorkspaceFloorItem[]>([])

const activeProvider = ref('')
const activeDeviceId = ref('')
const keyword = ref('')

// Quick mount existing session into floor dialog
const mountDialogOpen = ref(false)
const targetSession = ref<SharedSessionItem | null>(null)
const targetWorkspaceId = ref('')
const targetSlug = ref('')
const mountError = ref('')

// Create brand-new worker session on specified Device + specified Agent
const createDialogOpen = ref(false)
const creating = ref(false)
const createError = ref('')
const newDeviceId = ref('')
const newProviderId = ref('')
const newWorkingDir = ref('')
const newWorkspaceId = ref('')
const newSlug = ref('')
const newDisplayName = ref('')
const newInitialPrompt = ref('')

// Remote directory browser & dedicated folder creator inside Create dialog
const dirBrowserOpen = ref(false)
const loadingDirs = ref(false)
const browsedCurrentPath = ref('')
const browsedDirs = ref<RemoteDirEntry[]>([])
const newFolderOpen = ref(false)
const newFolderName = ref('')
const creatingFolder = ref(false)

async function loadPool() {
  loading.value = true
  try {
    const [sessResp, wsResp, devResp] = await Promise.all([
      api.get('/sessions', { params: { limit: 60 } }),
      api.get('/workspaces'),
      api.get('/devices'),
    ])
    onlineNodes.value = sessResp.data.online_nodes ?? 0
    providers.value = sessResp.data.providers || []
    sessions.value = sessResp.data.items || []
    devices.value = devResp.data.items || []

    const rawWs: WorkspaceFloorItem[] = wsResp.data.items || []
    rawWs.sort((a, b) => {
      const ta = a.created_at ? Date.parse(a.created_at) : 0
      const tb = b.created_at ? Date.parse(b.created_at) : 0
      return ta - tb
    })
    workspaces.value = rawWs
    if (!targetWorkspaceId.value && rawWs.length > 0) {
      targetWorkspaceId.value = rawWs[0].id
    }
    if (!newWorkspaceId.value && rawWs.length > 0) {
      newWorkspaceId.value = rawWs[0].id
    }
  } finally {
    loading.value = false
  }
}

const onlineDevices = computed(() => devices.value.filter((d) => d.status === 'online'))

const selectedCreateDevice = computed(
  () => devices.value.find((d) => d.id === newDeviceId.value) || null,
)

const selectedDeviceProviders = computed(
  () => selectedCreateDevice.value?.providers_report || [],
)

const selectedCreateProvider = computed(
  () => selectedDeviceProviders.value.find((p) => p.provider_id === newProviderId.value) || null,
)

const selectedCreateWorkspaceIndex = computed(() =>
  workspaces.value.findIndex((w) => w.id === newWorkspaceId.value),
)

const selectedCreateWorkspace = computed(
  () => (selectedCreateWorkspaceIndex.value >= 0 ? workspaces.value[selectedCreateWorkspaceIndex.value] : null),
)

const selectedMountWorkspaceIndex = computed(() =>
  workspaces.value.findIndex((w) => w.id === targetWorkspaceId.value),
)

const selectedMountWorkspace = computed(
  () => (selectedMountWorkspaceIndex.value >= 0 ? workspaces.value[selectedMountWorkspaceIndex.value] : null),
)

const selectedDeviceRoots = computed(
  () => selectedCreateDevice.value?.allowed_roots || [],
)

const visibleRootShortcuts = computed(() =>
  selectedDeviceRoots.value.filter(
    (r) => selectedDeviceRoots.value.length > 1 || r !== newWorkingDir.value.trim(),
  ),
)

const canBrowseParentDir = computed(() => {
  const cur = browsedCurrentPath.value.replace(/\/+$/, '')
  if (!cur) return false
  return selectedDeviceRoots.value.some((r) => {
    const rootClean = r.replace(/\/+$/, '')
    return cur.startsWith(rootClean + '/') && cur.length > rootClean.length
  })
})

const filteredSessions = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return sessions.value.filter((s) => {
    if (activeProvider.value && s.provider_id !== activeProvider.value) return false
    if (activeDeviceId.value && s.device_id !== activeDeviceId.value) return false
    if (!kw) return true
    return (
      s.title.toLowerCase().includes(kw) ||
      s.working_dir.toLowerCase().includes(kw) ||
      s.device_name.toLowerCase().includes(kw) ||
      s.external_session_id.toLowerCase().includes(kw)
    )
  })
})

const mountedMap = computed(() => {
  const map: Record<string, Array<{ workspaceId: string; floorLabel: string; slug: string }>> = {}
  workspaces.value.forEach((ws, idx) => {
    const code = floorCode(idx)
    for (const ag of ws.agents || []) {
      if (!ag.external_session_id) continue
      if (!map[ag.external_session_id]) map[ag.external_session_id] = []
      map[ag.external_session_id].push({
        workspaceId: ws.id,
        floorLabel: code,
        slug: ag.slug,
      })
    }
  })
  return map
})

function dirBasename(pathStr: string): string {
  const clean = (pathStr || '').replace(/\/+$/, '')
  const parts = clean.split('/').filter(Boolean)
  return parts[parts.length - 1] || ''
}

function formatTime(iso: string): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function suggestSlugForWorkspace(wsId: string, baseRaw: string): string {
  const ws = workspaces.value.find((w) => w.id === wsId)
  const clean =
    baseRaw
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 24) || 'seat'
  const used = new Set((ws?.agents || []).map((a) => a.slug.toLowerCase()))
  if (!used.has(clean)) return clean
  let i = 2
  while (used.has(`${clean}-${i}`)) i++
  return `${clean}-${i}`
}

function pickNextEmptyHex(wsId: string): { q: number; r: number } {
  const ws = workspaces.value.find((w) => w.id === wsId)
  const occupied = new Set<string>(['0:0'])
  for (const ag of ws?.agents || []) {
    occupied.add(`${ag.hex_q}:${ag.hex_r}`)
  }
  const spiral = spiralLayout(24)
  for (const c of spiral) {
    if (!occupied.has(`${c.q}:${c.r}`)) return c
  }
  return { q: 1, r: 0 }
}

function openCreateDialog() {
  createError.value = ''
  dirBrowserOpen.value = false
  newInitialPrompt.value = ''
  newDisplayName.value = ''

  const firstDev = onlineDevices.value[0] || devices.value[0] || null
  newDeviceId.value = firstDev?.id || ''
  const readyProv =
    firstDev?.providers_report.find((p) => p.available) || firstDev?.providers_report[0]
  newProviderId.value = readyProv?.provider_id || 'claude'
  newWorkingDir.value = firstDev?.allowed_roots?.[0] || ''
  if (!newWorkspaceId.value && workspaces.value.length > 0) {
    newWorkspaceId.value = workspaces.value[0].id
  }
  refreshSuggestedCreateSlug()
  createDialogOpen.value = true
}

function onCreateDeviceChange() {
  const dev = selectedCreateDevice.value
  if (!dev) return
  const currentAvail = dev.providers_report.find(
    (p) => p.provider_id === newProviderId.value && p.available,
  )
  if (!currentAvail) {
    const firstReady = dev.providers_report.find((p) => p.available) || dev.providers_report[0]
    if (firstReady) newProviderId.value = firstReady.provider_id
  }
  newWorkingDir.value = dev.allowed_roots?.[0] || ''
  dirBrowserOpen.value = false
  browsedDirs.value = []
  refreshSuggestedCreateSlug()
}

function refreshSuggestedCreateSlug() {
  const base = dirBasename(newWorkingDir.value) || newProviderId.value || 'worker'
  newSlug.value = suggestSlugForWorkspace(newWorkspaceId.value, base)
}

async function browseDeviceDir(targetPath?: string) {
  if (!newDeviceId.value) return
  const pathToQuery = targetPath ?? (newWorkingDir.value.trim() || selectedDeviceRoots.value[0] || '')
  if (!pathToQuery) return
  dirBrowserOpen.value = true
  loadingDirs.value = true
  createError.value = ''
  try {
    const { data } = await api.get(`/devices/${newDeviceId.value}/dirs`, {
      params: { path: pathToQuery },
    })
    browsedCurrentPath.value = data.path || pathToQuery
    browsedDirs.value = data.directories || []
    newWorkingDir.value = browsedCurrentPath.value
    refreshSuggestedCreateSlug()
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    createError.value = msg || '读取目录失败'
  } finally {
    loadingDirs.value = false
  }
}

async function createWorkerDir() {
  const folder = newFolderName.value.trim().replace(/^\/+|\/+$/g, '')
  if (!newDeviceId.value || !folder) return
  const baseDir = (
    (dirBrowserOpen.value ? browsedCurrentPath.value : newWorkingDir.value.trim()) ||
    selectedDeviceRoots.value[0] ||
    ''
  ).replace(/\/+$/, '')
  if (!baseDir) return
  creatingFolder.value = true
  createError.value = ''
  try {
    const targetPath = `${baseDir}/${folder}`
    const { data } = await api.post(`/devices/${newDeviceId.value}/dirs`, { path: targetPath })
    const createdPath = data.path || targetPath
    newWorkingDir.value = createdPath
    newFolderName.value = ''
    newFolderOpen.value = false
    refreshSuggestedCreateSlug()
    if (dirBrowserOpen.value) {
      await browseDeviceDir(createdPath)
    }
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    createError.value = msg || '新建目录失败'
  } finally {
    creatingFolder.value = false
  }
}

function browseParentDir() {
  const cur = browsedCurrentPath.value.replace(/\/+$/, '')
  const idx = cur.lastIndexOf('/')
  if (idx > 0) {
    browseDeviceDir(cur.slice(0, idx))
  }
}

async function submitCreateWorker() {
  if (!newDeviceId.value || !newProviderId.value || !newSlug.value.trim()) return
  creating.value = true
  createError.value = ''
  try {
    let wsId = newWorkspaceId.value
    if (!wsId) {
      const { data: createdWs } = await api.post('/workspaces', {
        name: 'B1 主工作层',
        slug: `b1-${Date.now().toString(36)}`,
        description: '',
      })
      wsId = createdWs.id
    }

    const slug = newSlug.value.trim()
    const coord = pickNextEmptyHex(wsId)
    const baseLabel = dirBasename(newWorkingDir.value) || slug
    const dispName = newDisplayName.value.trim() || `${newProviderId.value} (${baseLabel})`

    await api.post(`/workspaces/${wsId}/agents`, {
      slug,
      display_name: dispName,
      device_id: newDeviceId.value,
      provider_id: newProviderId.value,
      external_session_id: null,
      working_dir: newWorkingDir.value.trim(),
      is_coordinator: (workspaces.value.find((w) => w.id === wsId)?.agents.length ?? 0) === 0,
      hex_q: coord.q,
      hex_r: coord.r,
    })

    const prompt = newInitialPrompt.value.trim()
    if (prompt) {
      await api.post(`/workspaces/${wsId}/chat`, {
        content: `@${slug} ${prompt}`,
      })
    }

    createDialogOpen.value = false
    await router.push(`/workspaces/${wsId}`)
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    createError.value = msg || '创建工蜂失败'
  } finally {
    creating.value = false
  }
}

function openMountToFloor(item: SharedSessionItem) {
  targetSession.value = item
  mountError.value = ''
  if (!targetWorkspaceId.value && workspaces.value.length > 0) {
    targetWorkspaceId.value = workspaces.value[0].id
  }
  const base = dirBasename(item.working_dir) || item.provider_id
  targetSlug.value = suggestSlugForWorkspace(targetWorkspaceId.value, base)
  mountDialogOpen.value = true
}

function onTargetFloorChange() {
  if (!targetSession.value) return
  const base = dirBasename(targetSession.value.working_dir) || targetSession.value.provider_id
  targetSlug.value = suggestSlugForWorkspace(targetWorkspaceId.value, base)
}

async function submitMountToFloor() {
  if (!targetSession.value || !targetWorkspaceId.value || !targetSlug.value.trim()) return
  mountError.value = ''
  const coord = pickNextEmptyHex(targetWorkspaceId.value)
  try {
    await api.post(`/workspaces/${targetWorkspaceId.value}/agents`, {
      slug: targetSlug.value.trim(),
      display_name: targetSession.value.title || targetSlug.value.trim(),
      device_id: targetSession.value.device_id,
      provider_id: targetSession.value.provider_id,
      external_session_id: targetSession.value.external_session_id,
      session_title: targetSession.value.title,
      working_dir: targetSession.value.working_dir,
      hex_q: coord.q,
      hex_r: coord.r,
    })
    mountDialogOpen.value = false
    await router.push(`/workspaces/${targetWorkspaceId.value}`)
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    mountError.value = msg || '挂载失败'
  }
}

function openBridgePairing() {
  window.dispatchEvent(new CustomEvent('open-bridge-modal'))
}

onMounted(loadPool)
</script>

<template>
  <div class="max-w-5xl mx-auto w-full p-6 space-y-5">
    <!-- Top Header & Actions -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div class="flex items-center gap-2.5">
        <h1 class="text-lg font-semibold tracking-tight text-zinc-100">工蜂</h1>
        <span class="text-xs font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ sessions.length }} 已共享
        </span>
      </div>

      <div class="flex items-center gap-2">
        <div class="relative w-52">
          <Search class="w-3.5 h-3.5 text-zinc-500 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <Input v-model="keyword" placeholder="搜索工蜂、设备或目录" class="h-8 pl-8 text-xs" />
        </div>
        <Button variant="outline" size="sm" :disabled="loading" class="h-8 text-xs gap-1.5" @click="loadPool">
          <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loading }" />
          刷新
        </Button>
        <Button
          size="sm"
          class="h-8 text-xs gap-1.5"
          :disabled="onlineDevices.length === 0"
          @click="openCreateDialog"
        >
          <Plus class="w-3.5 h-3.5" />
          新建工蜂
        </Button>
      </div>
    </div>

    <!-- Provider & Device Filter Pills -->
    <div v-if="providers.length > 0 || onlineDevices.length > 1" class="flex flex-wrap items-center gap-1.5">
      <button
        type="button"
        class="px-2.5 py-1 rounded-md text-xs font-medium border transition-colors"
        :class="
          activeProvider === ''
            ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
            : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
        "
        @click="activeProvider = ''"
      >
        全部通道
      </button>
      <button
        v-for="p in providers"
        :key="p.provider_id"
        type="button"
        class="px-2.5 py-1 rounded-md text-xs font-medium border transition-colors inline-flex items-center gap-1.5"
        :class="
          activeProvider === p.provider_id
            ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
            : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
        "
        @click="activeProvider = p.provider_id"
      >
        <ProviderGlyph :provider-id="p.provider_id" class="w-3.5 h-3.5" />
        {{ p.display_name }}
      </button>

      <template v-if="onlineDevices.length > 1">
        <span class="mx-1 h-3.5 w-px bg-zinc-800" />
        <button
          type="button"
          class="px-2.5 py-1 rounded-md text-xs font-mono border transition-colors"
          :class="
            activeDeviceId === ''
              ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
              : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
          "
          @click="activeDeviceId = ''"
        >
          全部设备
        </button>
        <button
          v-for="d in onlineDevices"
          :key="d.id"
          type="button"
          class="px-2.5 py-1 rounded-md text-xs font-mono border transition-colors"
          :class="
            activeDeviceId === d.id
              ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
              : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
          "
          @click="activeDeviceId = d.id"
        >
          {{ d.name }}
        </button>
      </template>
    </div>

    <!-- Offline / Empty States -->
    <div
      v-if="onlineNodes === 0 && !loading"
      class="rounded-lg border border-dashed border-zinc-800 p-10 text-center space-y-3"
    >
      <Radio class="w-7 h-7 text-amber-400 mx-auto" />
      <div class="text-xs text-zinc-400">当前无在线 Bridge 节点</div>
      <Button size="sm" class="h-8 text-xs gap-1.5" @click="openBridgePairing">
        <Plus class="w-3.5 h-3.5" />
        接入 Bridge
      </Button>
    </div>

    <div
      v-else-if="filteredSessions.length === 0 && !loading"
      class="rounded-lg border border-dashed border-zinc-800 p-10 text-center space-y-3"
    >
      <div class="text-xs text-zinc-500">
        暂无匹配的已共享会话，可直接点击右上角「新建工蜂」在指定设备上创建新会话
      </div>
      <Button v-if="onlineDevices.length > 0" size="sm" class="h-8 text-xs gap-1.5" @click="openCreateDialog">
        <Plus class="w-3.5 h-3.5" />
        新建工蜂
      </Button>
    </div>

    <!-- Shared Sessions List -->
    <div v-else class="grid gap-2.5">
      <div
        v-for="item in filteredSessions"
        :key="`${item.device_id}:${item.provider_id}:${item.external_session_id}`"
        class="rounded-lg border border-zinc-800 bg-zinc-900/45 hover:border-zinc-700 px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 transition-colors"
      >
        <div class="space-y-1.5 min-w-0">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="inline-flex items-center gap-1.5 text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-amber-400">
              <ProviderGlyph :provider-id="item.provider_id" class="w-3 h-3" />
              {{ item.provider_id }}
            </span>
            <span class="inline-flex items-center gap-1 text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
              <Monitor class="w-3 h-3 text-zinc-500" />
              {{ item.device_name }}
            </span>
            <span class="text-sm font-medium text-zinc-100 truncate max-w-xl">
              {{ item.title }}
            </span>
            <span class="text-[11px] font-mono text-zinc-500">
              #{{ item.external_session_id.slice(0, 8) }}
            </span>
          </div>

          <div class="flex items-center gap-3 flex-wrap text-[11px] font-mono text-zinc-500">
            <span class="inline-flex items-center gap-1 text-zinc-400">
              <FolderOpen class="w-3 h-3 text-zinc-500" />
              {{ item.working_dir }}
            </span>
            <span v-if="item.git_branch" class="inline-flex items-center gap-1">
              <GitBranch class="w-3 h-3" />
              {{ item.git_branch }}
            </span>
            <span>{{ formatTime(item.updated_at) }}</span>
          </div>
        </div>

        <!-- Mounted Floor Badges + Mount Action -->
        <div class="flex items-center gap-2 shrink-0 self-end sm:self-center">
          <button
            v-for="m in mountedMap[item.external_session_id] || []"
            :key="`${m.workspaceId}:${m.slug}`"
            type="button"
            class="px-2 py-1 rounded bg-amber-500/15 border border-amber-500/35 text-amber-300 hover:bg-amber-500/25 text-xs font-mono flex items-center gap-1 transition-colors"
            @click="router.push(`/workspaces/${m.workspaceId}`)"
          >
            <Hexagon class="w-3 h-3" />
            <span>{{ m.floorLabel }} / @{{ m.slug }}</span>
            <ArrowRight class="w-3 h-3" />
          </button>

          <Button
            variant="outline"
            size="sm"
            class="h-7 px-2.5 text-xs gap-1"
            :disabled="workspaces.length === 0"
            @click="openMountToFloor(item)"
          >
            <Plus class="w-3 h-3" />
            派驻楼层
          </Button>
        </div>
      </div>
    </div>

    <!-- Create Brand-New Worker Session on Specified Device + Specified Agent -->
    <Dialog v-model:open="createDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>新建工蜂</DialogTitle>
        </DialogHeader>

        <div class="grid gap-3 py-1 text-xs">
          <!-- 1. Specify Device + Specify Agent (Icon Status Indicators) -->
          <div class="grid grid-cols-2 gap-2.5">
            <div class="space-y-1">
              <Label class="text-xs">目标设备</Label>
              <Select v-model="newDeviceId" @update:model-value="onCreateDeviceChange">
                <SelectTrigger size="sm" class="w-full h-8 text-xs bg-zinc-900 border-zinc-800 px-2.5">
                  <div v-if="selectedCreateDevice" class="flex items-center gap-2 min-w-0">
                    <span
                      class="w-2 h-2 rounded-full shrink-0"
                      :class="
                        selectedCreateDevice.status === 'online'
                          ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]'
                          : 'bg-zinc-600'
                      "
                      :title="selectedCreateDevice.status === 'online' ? '在线' : '离线'"
                    />
                    <Monitor class="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                    <span class="truncate font-mono text-zinc-100">{{ selectedCreateDevice.name }}</span>
                  </div>
                  <span v-else class="text-zinc-500">选择设备</span>
                </SelectTrigger>
                <SelectContent class="bg-zinc-950 border-zinc-800">
                  <SelectItem
                    v-for="dev in devices"
                    :key="dev.id"
                    :value="dev.id"
                    :disabled="dev.status !== 'online'"
                    class="text-xs"
                  >
                    <span class="inline-flex items-center gap-2">
                      <span
                        class="w-2 h-2 rounded-full shrink-0"
                        :class="
                          dev.status === 'online'
                            ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]'
                            : 'bg-zinc-600'
                        "
                      />
                      <Monitor class="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                      <span class="font-mono">{{ dev.name }}</span>
                    </span>
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div class="space-y-1">
              <Label class="text-xs">Agent 通道</Label>
              <Select v-model="newProviderId" @update:model-value="refreshSuggestedCreateSlug">
                <SelectTrigger size="sm" class="w-full h-8 text-xs bg-zinc-900 border-zinc-800 px-2.5">
                  <div v-if="selectedCreateProvider" class="flex items-center gap-2 min-w-0">
                    <span
                      class="w-2 h-2 rounded-full shrink-0"
                      :class="
                        selectedCreateProvider.available
                          ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]'
                          : 'bg-zinc-600'
                      "
                      :title="selectedCreateProvider.available ? '就绪' : '待机'"
                    />
                    <ProviderGlyph
                      :provider-id="selectedCreateProvider.provider_id"
                      class="w-4 h-4 shrink-0"
                      :class="!selectedCreateProvider.available ? 'opacity-40 grayscale' : ''"
                    />
                    <span class="truncate text-zinc-100">{{ selectedCreateProvider.display_name }}</span>
                  </div>
                  <span v-else class="text-zinc-500">选择通道</span>
                </SelectTrigger>
                <SelectContent class="bg-zinc-950 border-zinc-800">
                  <SelectItem
                    v-for="prov in selectedDeviceProviders"
                    :key="prov.provider_id"
                    :value="prov.provider_id"
                    :disabled="!prov.available"
                    class="text-xs"
                  >
                    <span class="inline-flex items-center gap-2">
                      <span
                        class="w-2 h-2 rounded-full shrink-0"
                        :class="
                          prov.available
                            ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]'
                            : 'bg-zinc-600'
                        "
                      />
                      <ProviderGlyph
                        :provider-id="prov.provider_id"
                        class="w-4 h-4 shrink-0"
                        :class="!prov.available ? 'opacity-40 grayscale' : ''"
                      />
                      <span>{{ prov.display_name }}</span>
                    </span>
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          <!-- 2. Worker Bee Dedicated Working Directory + Folder Picker / Creator -->
          <div class="space-y-1.5">
            <div class="flex items-center justify-between">
              <Label class="text-xs">工蜂工作目录</Label>
              <div class="flex items-center gap-3">
                <button
                  type="button"
                  class="text-[11px] text-zinc-400 hover:text-amber-300 flex items-center gap-1 transition-colors"
                  @click="newFolderOpen = !newFolderOpen"
                >
                  <FolderPlus class="w-3 h-3" />
                  新建目录
                </button>
                <button
                  type="button"
                  class="text-[11px] text-amber-400 hover:text-amber-300 flex items-center gap-1 transition-colors"
                  @click="dirBrowserOpen ? (dirBrowserOpen = false) : browseDeviceDir()"
                >
                  <FolderOpen class="w-3 h-3" />
                  {{ dirBrowserOpen ? '收起目录' : '选择目录' }}
                </button>
              </div>
            </div>

            <Input
              v-model="newWorkingDir"
              placeholder="/Users/you/workspace/my-worker"
              class="h-8 font-mono text-xs"
              @blur="refreshSuggestedCreateSlug"
            />

            <div
              v-if="newFolderOpen"
              class="flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-900/60 p-1.5"
            >
              <Input
                v-model="newFolderName"
                placeholder="输入该工蜂专属目录名（将在当前路径下创建）"
                class="h-7 font-mono text-xs bg-zinc-950"
                @keydown.enter.prevent="createWorkerDir"
              />
              <Button
                type="button"
                size="sm"
                class="h-7 px-2.5 text-xs shrink-0"
                :disabled="creatingFolder || !newFolderName.trim()"
                @click="createWorkerDir"
              >
                {{ creatingFolder ? '创建中' : '创建并选用' }}
              </Button>
            </div>

            <div v-if="visibleRootShortcuts.length" class="flex flex-wrap gap-1">
              <button
                v-for="root in visibleRootShortcuts"
                :key="root"
                type="button"
                class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-amber-300"
                @click="
                  newWorkingDir = root;
                  refreshSuggestedCreateSlug();
                  if (dirBrowserOpen) browseDeviceDir(root)
                "
              >
                <Folder class="w-2.5 h-2.5 text-zinc-500" />
                {{ root }}
              </button>
            </div>

            <!-- Inline Remote Subdirectory Picker -->
            <div
              v-if="dirBrowserOpen"
              class="rounded-md border border-zinc-800 bg-zinc-950/80 divide-y divide-zinc-800/70 max-h-40 overflow-y-auto"
            >
              <div class="px-2.5 py-1.5 flex items-center justify-between text-[11px] font-mono text-zinc-400 bg-zinc-900/50">
                <span class="truncate">{{ browsedCurrentPath }}</span>
                <button
                  v-if="canBrowseParentDir"
                  type="button"
                  class="text-amber-400 hover:text-amber-300 inline-flex items-center gap-0.5 shrink-0 ml-2"
                  @click="browseParentDir"
                >
                  <ArrowUp class="w-3 h-3" />
                  上级
                </button>
              </div>

              <div v-if="loadingDirs" class="p-3 text-center text-zinc-500">正在读取目录...</div>
              <div v-else-if="browsedDirs.length === 0" class="p-2.5 text-center text-zinc-500">
                当前目录下无子文件夹（已选中当前目录）
              </div>
              <button
                v-for="d in browsedDirs"
                :key="d.path"
                type="button"
                class="w-full text-left px-2.5 py-1.5 hover:bg-zinc-900 flex items-center gap-2 font-mono text-[11px] text-zinc-300"
                @click="browseDeviceDir(d.path)"
              >
                <Folder class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                <span class="truncate">{{ d.name }}</span>
              </button>
            </div>
          </div>

          <!-- 3. Target Floor & Handle -->
          <div class="grid grid-cols-2 gap-2.5">
            <div class="space-y-1">
              <Label class="text-xs">派驻楼层</Label>
              <Select
                v-if="workspaces.length > 0"
                v-model="newWorkspaceId"
                @update:model-value="refreshSuggestedCreateSlug"
              >
                <SelectTrigger size="sm" class="w-full h-8 text-xs bg-zinc-900 border-zinc-800 px-2.5">
                  <div v-if="selectedCreateWorkspace" class="flex items-center gap-2 min-w-0">
                    <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400 shrink-0">
                      {{ floorCode(selectedCreateWorkspaceIndex) }}
                    </span>
                    <span class="truncate text-zinc-100">{{ selectedCreateWorkspace.name }}</span>
                    <span class="inline-flex items-center gap-0.5 text-[10px] font-mono text-zinc-500 shrink-0">
                      <Hexagon class="w-2.5 h-2.5" />
                      {{ selectedCreateWorkspace.agents.length }}
                    </span>
                  </div>
                  <span v-else class="text-zinc-500">选择楼层</span>
                </SelectTrigger>
                <SelectContent class="bg-zinc-950 border-zinc-800">
                  <SelectItem
                    v-for="(ws, idx) in workspaces"
                    :key="ws.id"
                    :value="ws.id"
                    class="text-xs"
                  >
                    <span class="inline-flex items-center gap-2">
                      <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400">
                        {{ floorCode(idx) }}
                      </span>
                      <span>{{ ws.name }}</span>
                      <span class="inline-flex items-center gap-0.5 text-[10px] font-mono text-zinc-500">
                        <Hexagon class="w-2.5 h-2.5" />
                        {{ ws.agents.length }}
                      </span>
                    </span>
                  </SelectItem>
                </SelectContent>
              </Select>
              <div
                v-else
                class="h-8 px-2.5 rounded-md border border-zinc-800 bg-zinc-900/60 flex items-center text-zinc-400"
              >
                自动创建 B1 主工作层
              </div>
            </div>

            <div class="space-y-1">
              <Label class="text-xs">房间呼号 (@slug)</Label>
              <Input v-model="newSlug" placeholder="bee-work" class="h-8 font-mono text-xs" />
            </div>
          </div>

          <!-- 4. Optional Initial Prompt -->
          <div class="space-y-1">
            <Label class="text-xs">首条指令（可选）</Label>
            <Input
              v-model="newInitialPrompt"
              placeholder="输入消息立即启动会话，留空仅创建工位"
              class="h-8 text-xs"
            />
          </div>

          <p v-if="createError" class="text-xs text-destructive">{{ createError }}</p>
        </div>

        <DialogFooter>
          <Button
            size="sm"
            :disabled="creating || !newDeviceId || !newProviderId || !newSlug.trim()"
            @click="submitCreateWorker"
          >
            {{ creating ? '正在创建...' : newInitialPrompt.trim() ? '创建并立即启动' : '创建并进入楼层' }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Mount Shared Session to Floor Dialog -->
    <Dialog v-model:open="mountDialogOpen">
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>派驻工蜂到楼层</DialogTitle>
        </DialogHeader>

        <div v-if="targetSession" class="space-y-3 py-1 text-xs">
          <div class="rounded-md border border-zinc-800 bg-zinc-900/60 p-2.5 space-y-1">
            <div class="font-medium text-zinc-100 truncate">{{ targetSession.title }}</div>
            <div class="text-[11px] font-mono text-zinc-500 truncate">
              {{ targetSession.device_name }} / {{ targetSession.provider_id }} / #{{ targetSession.external_session_id.slice(0, 8) }}
            </div>
          </div>

          <div class="space-y-1">
            <Label class="text-xs">目标楼层</Label>
            <Select v-model="targetWorkspaceId" @update:model-value="onTargetFloorChange">
              <SelectTrigger size="sm" class="w-full h-8 text-xs bg-zinc-900 border-zinc-800 px-2.5">
                <div v-if="selectedMountWorkspace" class="flex items-center gap-2 min-w-0">
                  <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400 shrink-0">
                    {{ floorCode(selectedMountWorkspaceIndex) }}
                  </span>
                  <span class="truncate text-zinc-100">{{ selectedMountWorkspace.name }}</span>
                  <span class="inline-flex items-center gap-0.5 text-[10px] font-mono text-zinc-500 shrink-0">
                    <Hexagon class="w-2.5 h-2.5" />
                    {{ selectedMountWorkspace.agents.length }}
                  </span>
                </div>
                <span v-else class="text-zinc-500">选择楼层</span>
              </SelectTrigger>
              <SelectContent class="bg-zinc-950 border-zinc-800">
                <SelectItem
                  v-for="(ws, idx) in workspaces"
                  :key="ws.id"
                  :value="ws.id"
                  class="text-xs"
                >
                  <span class="inline-flex items-center gap-2">
                    <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400">
                      {{ floorCode(idx) }}
                    </span>
                    <span>{{ ws.name }}</span>
                    <span class="inline-flex items-center gap-0.5 text-[10px] font-mono text-zinc-500">
                      <Hexagon class="w-2.5 h-2.5" />
                      {{ ws.agents.length }}
                    </span>
                  </span>
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="space-y-1">
            <Label class="text-xs">房间呼号 (@slug)</Label>
            <Input v-model="targetSlug" placeholder="server" class="h-8 font-mono text-xs" />
          </div>

          <p v-if="mountError" class="text-xs text-destructive">{{ mountError }}</p>
        </div>

        <DialogFooter>
          <Button size="sm" :disabled="!targetWorkspaceId || !targetSlug.trim()" @click="submitMountToFloor">
            派驻并进入楼层
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
