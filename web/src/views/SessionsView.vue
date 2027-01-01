<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  ArrowRight,
  ArrowUp,
  Check,
  Folder,
  FolderOpen,
  FolderPlus,
  GitBranch,
  Hexagon,
  Monitor,
  Pencil,
  Plus,
  Radio,
  RefreshCw,
  Search,
  Shield,
  X,
} from 'lucide-vue-next'
import { api, extractApiError } from '@/services/api'
import { floorCode } from '@/composables/useHiveLayout'
import { spiralLayout } from '@/composables/useHexLayout'
import { generateSafeSuffix, isValidDnsLabel, toDnsSlug } from '@/lib/slug'
import { shortSessionId } from '@/lib/utils'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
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
  name?: string
  custom_name?: string
  raw_title?: string
  agent_id?: string | null
  is_pending_session?: boolean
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
  corridors?: Array<{ id: string; hex_q: number; hex_r: number; label?: string }>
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

const { t } = useI18n()
const router = useRouter()
const loading = ref(true)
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
const targetDisplayName = ref('')
const targetSlugBase = ref('')
const targetSlugSuffix = ref(generateSafeSuffix(6))
const targetSlugManual = ref(false)
const mountError = ref('')

// Inline rename on worker list
const editingKey = ref('')
const editingName = ref('')
const savingRename = ref(false)

// Create brand-new worker session on specified Device + specified Agent
const createDialogOpen = ref(false)
const creating = ref(false)
const createError = ref('')
const newDeviceId = ref('')
const newProviderId = ref('')
const newWorkingDir = ref('')
const autoCreateDirByName = ref(true)
const autoBaseRoot = ref('')
const newWorkspaceId = ref('')
const newDisplayName = ref('')
const newSlugBase = ref('')
const newSlugSuffix = ref(generateSafeSuffix(6))
const newSlugManual = ref(false)
const newPermissionMode = ref<'plan' | 'acceptEdits' | 'bypassPermissions'>('acceptEdits')
const newInitialPrompt = ref('')

const permissionOptions = computed(() => [
  { value: 'plan' as const, label: t('permission.plan'), desc: t('permission.planDesc') },
  { value: 'acceptEdits' as const, label: t('permission.acceptEdits'), desc: t('permission.acceptEditsDesc') },
  { value: 'bypassPermissions' as const, label: t('permission.bypassPermissions'), desc: t('permission.bypassPermissionsDesc') },
])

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
    const displayLabel = (s.name || s.title || '').toLowerCase()
    return (
      displayLabel.includes(kw) ||
      s.title.toLowerCase().includes(kw) ||
      s.working_dir.toLowerCase().includes(kw) ||
      s.device_name.toLowerCase().includes(kw) ||
      s.external_session_id.toLowerCase().includes(kw)
    )
  })
})

const mountedMap = computed(() => {
  const map: Record<string, Array<{ workspaceId: string; floorLabel: string; slug: string; displayName: string }>> = {}
  workspaces.value.forEach((ws, idx) => {
    const code = floorCode(idx)
    for (const ag of ws.agents || []) {
      const key = ag.external_session_id ? `sid:${ag.external_session_id}` : `ag:${ag.id}`
      if (!map[key]) map[key] = []
      map[key].push({
        workspaceId: ws.id,
        floorLabel: code,
        slug: ag.slug,
        displayName: ag.display_name || ag.slug,
      })
    }
  })
  return map
})

function mountedEntriesFor(item: SharedSessionItem) {
  if (item.external_session_id) {
    return mountedMap.value[`sid:${item.external_session_id}`] || []
  }
  if (item.agent_id) {
    return mountedMap.value[`ag:${item.agent_id}`] || []
  }
  return []
}

const newSlugValid = computed(() => isValidDnsLabel(newSlugBase.value))
const newFullSlug = computed(() =>
  newSlugBase.value ? `${newSlugBase.value}-${newSlugSuffix.value}` : '',
)
const newSlugConflict = computed(() => {
  if (!newFullSlug.value || !selectedCreateWorkspace.value) return false
  return selectedCreateWorkspace.value.agents.some(
    (a) => a.slug.toLowerCase() === newFullSlug.value.toLowerCase(),
  )
})

const targetSlugValid = computed(() => isValidDnsLabel(targetSlugBase.value))
const targetFullSlug = computed(() =>
  targetSlugBase.value ? `${targetSlugBase.value}-${targetSlugSuffix.value}` : '',
)
const targetSlugConflict = computed(() => {
  if (!targetFullSlug.value || !selectedMountWorkspace.value) return false
  return selectedMountWorkspace.value.agents.some(
    (a) => a.slug.toLowerCase() === targetFullSlug.value.toLowerCase(),
  )
})

watch(newDisplayName, (val) => {
  if (!newSlugManual.value) {
    newSlugBase.value = toDnsSlug(val, 28)
  }
})

watch(targetDisplayName, (val) => {
  if (!targetSlugManual.value) {
    targetSlugBase.value = toDnsSlug(val, 28)
  }
})

function resetNewAutoSlug() {
  newSlugManual.value = false
  newSlugBase.value = toDnsSlug(newDisplayName.value, 28)
}

function resetTargetAutoSlug() {
  targetSlugManual.value = false
  targetSlugBase.value = toDnsSlug(targetDisplayName.value, 28)
}

const safeAutoFolderSegment = computed(() => (newSlugValid.value ? newFullSlug.value : ''))

const computedAutoWorkingDir = computed(() => {
  const base = (autoBaseRoot.value || selectedDeviceRoots.value[0] || '').replace(/\/+$/, '')
  if (!base) return ''
  const seg = safeAutoFolderSegment.value
  return seg ? `${base}/${seg}` : base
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

function pickNextEmptyHex(wsId: string): { q: number; r: number } {
  const ws = workspaces.value.find((w) => w.id === wsId)
  const occupied = new Set<string>(['0:0'])
  for (const ag of ws?.agents || []) {
    occupied.add(`${ag.hex_q}:${ag.hex_r}`)
  }
  for (const cor of ws?.corridors || []) {
    occupied.add(`${cor.hex_q}:${cor.hex_r}`)
  }
  const spiral = spiralLayout(36)
  for (const c of spiral) {
    if (!occupied.has(`${c.q}:${c.r}`)) return c
  }
  return { q: 1, r: 0 }
}

function openCreateDialog() {
  createError.value = ''
  dirBrowserOpen.value = false
  newFolderOpen.value = false
  newFolderName.value = ''
  newInitialPrompt.value = ''
  newDisplayName.value = ''
  newSlugBase.value = ''
  newSlugSuffix.value = generateSafeSuffix(6)
  newSlugManual.value = false
  newPermissionMode.value = 'acceptEdits'
  autoCreateDirByName.value = true

  const firstDev = onlineDevices.value[0] || devices.value[0] || null
  newDeviceId.value = firstDev?.id || ''
  const readyProv =
    firstDev?.providers_report.find((p) => p.available) || firstDev?.providers_report[0]
  newProviderId.value = readyProv?.provider_id || 'claude'
  const root = firstDev?.allowed_roots?.[0] || ''
  autoBaseRoot.value = root
  newWorkingDir.value = root
  if (!newWorkspaceId.value && workspaces.value.length > 0) {
    newWorkspaceId.value = workspaces.value[0].id
  }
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
  const root = dev.allowed_roots?.[0] || ''
  autoBaseRoot.value = root
  newWorkingDir.value = root
  dirBrowserOpen.value = false
  browsedDirs.value = []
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
  } catch (err: unknown) {
    createError.value = extractApiError(err, t('sessions.readDirFailed'))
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
    if (dirBrowserOpen.value) {
      await browseDeviceDir(createdPath)
    }
  } catch (err: unknown) {
    createError.value = extractApiError(err, t('sessions.createDirFailed'))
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
  const dispName = newDisplayName.value.trim()
  const slug = newFullSlug.value
  if (
    !newDeviceId.value ||
    !newProviderId.value ||
    !dispName ||
    !newSlugValid.value ||
    newSlugConflict.value ||
    !slug
  ) {
    return
  }
  creating.value = true
  createError.value = ''
  try {
    let finalWorkingDir = autoCreateDirByName.value
      ? computedAutoWorkingDir.value
      : newWorkingDir.value.trim()

    if (autoCreateDirByName.value && finalWorkingDir) {
      const { data: dirRes } = await api.post(`/devices/${newDeviceId.value}/dirs`, {
        path: finalWorkingDir,
      })
      finalWorkingDir = dirRes.path || finalWorkingDir
    }

    let wsId = newWorkspaceId.value
    if (!wsId) {
      const { data: createdWs } = await api.post('/workspaces', {
        name: t('sessions.defaultB1Name'),
        slug: `b1-${Date.now().toString(36)}`,
        description: '',
      })
      wsId = createdWs.id
    }

    const coord = pickNextEmptyHex(wsId)

    const { data: createdAgent } = await api.post(`/workspaces/${wsId}/agents`, {
      slug,
      display_name: dispName,
      device_id: newDeviceId.value,
      provider_id: newProviderId.value,
      external_session_id: null,
      working_dir: finalWorkingDir,
      permission_mode: newPermissionMode.value,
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
    await router.push({ path: `/workspaces/${wsId}`, query: { spawn: createdAgent.id } })
  } catch (err: unknown) {
    createError.value = extractApiError(err, t('sessions.createWorkerFailed'))
  } finally {
    creating.value = false
  }
}

function sessionRowKey(item: SharedSessionItem): string {
  return `${item.device_id}:${item.provider_id}:${item.external_session_id || item.agent_id || ''}`
}

function startInlineRename(item: SharedSessionItem) {
  editingKey.value = sessionRowKey(item)
  editingName.value = item.name || item.title || ''
}

function cancelInlineRename() {
  editingKey.value = ''
  editingName.value = ''
}

async function saveInlineRename(item: SharedSessionItem) {
  const clean = editingName.value.trim()
  if (!clean) return
  savingRename.value = true
  try {
    await api.put('/sessions/name', {
      name: clean,
      device_id: item.device_id || null,
      provider_id: item.provider_id,
      external_session_id: item.external_session_id || null,
      agent_id: item.agent_id || null,
    })
    item.name = clean
    item.custom_name = clean
    editingKey.value = ''
    await loadPool()
  } finally {
    savingRename.value = false
  }
}

function openMountToFloor(item: SharedSessionItem) {
  targetSession.value = item
  mountError.value = ''
  if (!targetWorkspaceId.value && workspaces.value.length > 0) {
    targetWorkspaceId.value = workspaces.value[0].id
  }
  const initialName = item.name || item.title || dirBasename(item.working_dir) || item.provider_id
  targetSlugManual.value = false
  targetSlugSuffix.value = generateSafeSuffix(6)
  targetDisplayName.value = initialName
  targetSlugBase.value = toDnsSlug(initialName, 28) || toDnsSlug(item.provider_id, 28)
  mountDialogOpen.value = true
}

async function submitMountToFloor() {
  if (
    !targetSession.value ||
    !targetWorkspaceId.value ||
    !targetDisplayName.value.trim() ||
    !targetSlugValid.value ||
    targetSlugConflict.value
  ) {
    return
  }
  mountError.value = ''
  const dispName = targetDisplayName.value.trim()
  const slug = targetFullSlug.value
  const coord = pickNextEmptyHex(targetWorkspaceId.value)
  try {
    if (targetSession.value.external_session_id) {
      await api.put('/sessions/name', {
        name: dispName,
        device_id: targetSession.value.device_id,
        provider_id: targetSession.value.provider_id,
        external_session_id: targetSession.value.external_session_id,
      })
    }
    const { data: createdAgent } = await api.post(`/workspaces/${targetWorkspaceId.value}/agents`, {
      slug,
      display_name: dispName,
      device_id: targetSession.value.device_id,
      provider_id: targetSession.value.provider_id,
      external_session_id: targetSession.value.external_session_id || null,
      session_title: targetSession.value.raw_title || targetSession.value.title,
      working_dir: targetSession.value.working_dir,
      hex_q: coord.q,
      hex_r: coord.r,
    })
    mountDialogOpen.value = false
    await router.push({
      path: `/workspaces/${targetWorkspaceId.value}`,
      query: { spawn: createdAgent.id },
    })
  } catch (err: unknown) {
    mountError.value = extractApiError(err, t('sessions.mountFailed'))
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
        <h1 class="text-lg font-semibold tracking-tight text-zinc-100">{{ t('sessions.title') }}</h1>
        <Skeleton v-if="loading && sessions.length === 0" class="h-[22px] w-[76px]" />
        <span v-else class="text-xs font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ t('sessions.sharedCount', { count: sessions.length }) }}
        </span>
      </div>

      <div class="flex items-center gap-2">
        <div class="relative w-52">
          <Search class="w-3.5 h-3.5 text-zinc-500 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <Input v-model="keyword" :placeholder="t('sessions.searchPlaceholder')" class="h-8 pl-8 text-xs" />
        </div>
        <Button variant="outline" size="sm" :disabled="loading" class="h-8 text-xs gap-1.5" @click="loadPool">
          <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loading }" />
          {{ t('common.refresh') }}
        </Button>
        <Button
          size="sm"
          class="h-8 text-xs gap-1.5"
          :disabled="onlineDevices.length === 0"
          @click="openCreateDialog"
        >
          <Plus class="w-3.5 h-3.5" />
          {{ t('sessions.newWorker') }}
        </Button>
      </div>
    </div>

    <!-- Provider & Device Filter Pills -->
    <div v-if="loading && providers.length === 0" aria-busy="true" class="flex flex-wrap items-center gap-1.5">
      <Skeleton class="h-[26px] w-[71px] rounded-md" />
      <Skeleton class="h-[26px] w-[82px] rounded-md" />
      <Skeleton class="h-[26px] w-[79px] rounded-md" />
      <Skeleton class="h-[26px] w-[105px] rounded-md" />
    </div>
    <div v-else-if="providers.length > 0 || onlineDevices.length > 1" class="flex flex-wrap items-center gap-1.5">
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
        {{ t('sessions.allChannels') }}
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
          {{ t('sessions.allDevices') }}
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

    <!-- Loading Skeleton List (Exact 100px Mounted + 71px Unmounted Card Geometry) -->
    <div v-if="loading && sessions.length === 0" aria-busy="true" class="grid gap-2.5">
      <div
        v-for="sk in 4"
        :key="`sess-skel-m-${sk}`"
        class="h-[100px] rounded-lg border border-zinc-800 bg-zinc-900/45 px-4 py-3 flex items-center justify-between gap-3"
      >
        <div class="space-y-1.5 min-w-0 flex-1">
          <div class="flex items-center gap-2">
            <Skeleton class="h-6 w-16" />
            <Skeleton class="h-6 w-28" />
            <Skeleton class="h-5" :class="sk % 2 === 0 ? 'w-32' : 'w-40'" />
            <Skeleton class="h-4 w-20" />
          </div>
          <div class="flex items-center gap-3">
            <Skeleton class="h-4 w-72 max-w-full" />
            <Skeleton class="h-4 w-14" />
          </div>
          <div class="flex items-center gap-3">
            <Skeleton class="h-4 w-56" />
            <Skeleton class="h-4 w-24" />
          </div>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <Skeleton class="h-7 w-32 rounded" />
          <Skeleton class="h-7 w-24 rounded-md" />
        </div>
      </div>

      <div
        v-for="sk2 in 2"
        :key="`sess-skel-s-${sk2}`"
        class="h-[71px] rounded-lg border border-zinc-800 bg-zinc-900/45 px-4 py-3 flex items-center justify-between gap-3"
      >
        <div class="space-y-1.5 min-w-0 flex-1">
          <div class="flex items-center gap-2">
            <Skeleton class="h-6 w-16" />
            <Skeleton class="h-6 w-28" />
            <Skeleton class="h-5 w-44" />
            <Skeleton class="h-4 w-20" />
          </div>
          <div class="flex items-center gap-3">
            <Skeleton class="h-4 w-64 max-w-full" />
            <Skeleton class="h-4 w-24" />
          </div>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <Skeleton class="h-7 w-24 rounded-md" />
        </div>
      </div>
    </div>

    <!-- Offline / Empty States -->
    <div
      v-else-if="onlineNodes === 0 && !loading"
      class="rounded-lg border border-dashed border-zinc-800 p-10 text-center space-y-3"
    >
      <Radio class="w-7 h-7 text-amber-400 mx-auto" />
      <div class="text-xs text-zinc-400">{{ t('bridge.noOnlineNodes') }}</div>
      <Button size="sm" class="h-8 text-xs gap-1.5" @click="openBridgePairing">
        <Plus class="w-3.5 h-3.5" />
        {{ t('nav.connectBridge') }}
      </Button>
    </div>

    <div
      v-else-if="filteredSessions.length === 0 && !loading"
      class="rounded-lg border border-dashed border-zinc-800 p-10 text-center space-y-3"
    >
      <div class="text-xs text-zinc-500">
        {{ t('sessions.emptyMatched') }}
      </div>
      <Button v-if="onlineDevices.length > 0" size="sm" class="h-8 text-xs gap-1.5" @click="openCreateDialog">
        <Plus class="w-3.5 h-3.5" />
        {{ t('sessions.newWorker') }}
      </Button>
    </div>

    <!-- Worker & Shared Sessions List -->
    <div v-else class="grid gap-2.5">
      <div
        v-for="item in filteredSessions"
        :key="sessionRowKey(item)"
        class="group rounded-lg border border-zinc-800 bg-zinc-900/45 hover:border-zinc-700 px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 transition-colors"
      >
        <div class="space-y-1.5 min-w-0 flex-1">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="inline-flex items-center gap-1.5 text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-zinc-200">
              <ProviderGlyph :provider-id="item.provider_id" class="w-3.5 h-3.5" />
              {{ item.provider_id }}
            </span>
            <span
              v-if="item.device_name"
              class="inline-flex items-center gap-1 text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
            >
              <Monitor class="w-3 h-3 text-zinc-500" />
              {{ item.device_name }}
            </span>

            <!-- Inline Editable Worker Name -->
            <div v-if="editingKey === sessionRowKey(item)" class="inline-flex items-center gap-1 min-w-[200px]">
              <Input
                v-model="editingName"
                class="h-7 text-xs px-2 bg-zinc-950 border-amber-500/50"
                :placeholder="t('sessions.workerNamePlaceholder')"
                @keydown.enter.prevent="saveInlineRename(item)"
                @keydown.esc.prevent="cancelInlineRename"
              />
              <button
                type="button"
                class="p-1 rounded text-emerald-400 hover:bg-zinc-800"
                :disabled="savingRename"
                :title="t('sessions.saveName')"
                @click="saveInlineRename(item)"
              >
                <Check class="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                class="p-1 rounded text-zinc-400 hover:bg-zinc-800"
                :title="t('common.cancel')"
                @click="cancelInlineRename"
              >
                <X class="w-3.5 h-3.5" />
              </button>
            </div>
            <div v-else class="inline-flex items-center gap-1.5 min-w-0 max-w-xl">
              <span class="text-sm font-medium text-zinc-100 truncate">
                {{ item.name || item.title }}
              </span>
              <button
                type="button"
                :title="t('sessions.renameWorker')"
                class="p-1 rounded text-zinc-500 hover:text-amber-400 hover:bg-zinc-800/80 opacity-70 group-hover:opacity-100 transition-all shrink-0"
                @click="startInlineRename(item)"
              >
                <Pencil class="w-3 h-3" />
              </button>
            </div>

            <span
              v-if="item.external_session_id"
              class="text-[11px] font-mono text-zinc-500"
            >
              #{{ shortSessionId(item.external_session_id, 8) }}
            </span>
            <span
              v-else-if="item.is_pending_session"
              class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/10 border border-amber-500/25 text-amber-300"
            >
              {{ t('sessions.pendingFirstTurn') }}
            </span>
          </div>

          <div class="flex items-center gap-3 flex-wrap text-[11px] font-mono text-zinc-500">
            <span v-if="item.working_dir" class="inline-flex items-center gap-1 text-zinc-400">
              <FolderOpen class="w-3 h-3 text-zinc-500" />
              {{ item.working_dir }}
            </span>
            <span v-if="item.git_branch" class="inline-flex items-center gap-1">
              <GitBranch class="w-3 h-3" />
              {{ item.git_branch }}
            </span>
            <span
              v-if="item.custom_name && item.raw_title && item.raw_title !== item.custom_name && !item.is_pending_session"
              class="truncate max-w-xs text-zinc-600"
              :title="item.raw_title"
            >
              {{ t('sessions.sourceSession', { title: item.raw_title }) }}
            </span>
            <span v-if="item.updated_at">{{ formatTime(item.updated_at) }}</span>
          </div>
        </div>

        <!-- Mounted Floor Badges + Mount Action -->
        <div class="flex items-center gap-2 shrink-0 self-end sm:self-center">
          <button
            v-for="m in mountedEntriesFor(item)"
            :key="`${m.workspaceId}:${m.slug}`"
            type="button"
            class="px-2 py-1 rounded bg-amber-500/15 border border-amber-500/35 text-amber-300 hover:bg-amber-500/25 text-xs font-mono flex items-center gap-1 transition-colors"
            @click="router.push(`/workspaces/${m.workspaceId}`)"
          >
            <Hexagon class="w-3 h-3" />
            <span>{{ m.floorLabel }} / {{ m.displayName }}</span>
            <ArrowRight class="w-3 h-3" />
          </button>

          <Button
            v-if="!item.is_pending_session"
            variant="outline"
            size="sm"
            class="h-7 px-2.5 text-xs gap-1"
            :disabled="workspaces.length === 0"
            @click="openMountToFloor(item)"
          >
            <Plus class="w-3 h-3" />
            {{ t('sessions.mountToFloor') }}
          </Button>
        </div>
      </div>
    </div>

    <!-- Create Brand-New Worker Session on Specified Device + Specified Agent -->
    <Dialog v-model:open="createDialogOpen">
      <DialogContent class="sm:max-w-lg max-h-[88vh] flex flex-col">
        <DialogHeader>
          <DialogTitle>{{ t('sessions.newWorker') }}</DialogTitle>
        </DialogHeader>

        <div class="grid grid-cols-[minmax(0,1fr)] gap-3 py-1 text-xs overflow-y-auto overflow-x-hidden pr-1">
          <!-- 1. Worker Bee Name + Live Pinyin DNS-Safe Slug with Random Suffix -->
          <div class="space-y-1">
            <Label class="text-xs">{{ t('sessions.workerName') }}</Label>
            <Input
              v-model="newDisplayName"
              :placeholder="t('sessions.workerNameInputPlaceholder')"
              class="h-8 text-xs"
            />
          </div>

          <div class="space-y-1">
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                <Label class="text-xs">{{ t('sessions.workerSlug') }}</Label>
                <span
                  v-if="newSlugBase && !newSlugManual"
                  class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
                >
                  {{ t('common.autoGenerated') }}
                </span>
              </div>
              <button
                v-if="newSlugManual"
                type="button"
                class="text-[11px] text-amber-400 hover:text-amber-300"
                @click="resetNewAutoSlug"
              >
                {{ t('common.restoreAuto') }}
              </button>
            </div>
            <div class="flex items-center">
              <Input
                v-model="newSlugBase"
                placeholder="worker"
                class="h-8 font-mono text-xs rounded-r-none flex-1"
                :class="
                  (newSlugBase && !newSlugValid) || newSlugConflict
                    ? 'border-destructive'
                    : newSlugBase && newSlugValid
                      ? 'border-emerald-500/50'
                      : ''
                "
                @input="newSlugManual = true"
              />
              <span class="h-8 px-2.5 flex items-center gap-1.5 rounded-r-md border border-l-0 border-zinc-800 bg-zinc-900 font-mono text-xs text-zinc-400 select-none whitespace-nowrap shrink-0">
                -{{ newSlugSuffix }}
                <Check
                  v-if="newSlugBase && newSlugValid && !newSlugConflict"
                  class="w-3.5 h-3.5 text-emerald-400"
                />
              </span>
            </div>
            <p v-if="newSlugBase && !newSlugValid" class="text-[11px] text-destructive">
              {{ t('common.slugRuleError') }}
            </p>
            <p v-else-if="newSlugConflict" class="text-[11px] text-destructive">
              {{ t('common.slugConflictError') }}
            </p>
          </div>

          <!-- 2. Specify Device + Specify Agent (Icon Status Indicators) -->
          <div class="grid grid-cols-2 gap-2.5">
            <div class="space-y-1">
              <Label class="text-xs">{{ t('sessions.targetDevice') }}</Label>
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
                      :title="selectedCreateDevice.status === 'online' ? t('common.online') : t('common.offline')"
                    />
                    <Monitor class="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                    <span class="truncate font-mono text-zinc-100">{{ selectedCreateDevice.name }}</span>
                  </div>
                  <span v-else class="text-zinc-500">{{ t('sessions.selectDevice') }}</span>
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
              <Label class="text-xs">{{ t('sessions.agentChannel') }}</Label>
              <Select v-model="newProviderId">
                <SelectTrigger size="sm" class="w-full h-8 text-xs bg-zinc-900 border-zinc-800 px-2.5">
                  <div v-if="selectedCreateProvider" class="flex items-center gap-2 min-w-0">
                    <span
                      class="w-2 h-2 rounded-full shrink-0"
                      :class="
                        selectedCreateProvider.available
                          ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]'
                          : 'bg-zinc-600'
                      "
                      :title="selectedCreateProvider.available ? t('common.ready') : t('common.standby')"
                    />
                    <ProviderGlyph
                      :provider-id="selectedCreateProvider.provider_id"
                      class="w-4 h-4 shrink-0"
                      :class="!selectedCreateProvider.available ? 'opacity-40 grayscale' : ''"
                    />
                    <span class="truncate text-zinc-100">{{ selectedCreateProvider.display_name }}</span>
                  </div>
                  <span v-else class="text-zinc-500">{{ t('sessions.selectChannel') }}</span>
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

          <!-- 3. Worker Bee Working Directory + Auto-Create by Name Switch -->
          <div class="space-y-1.5">
            <div class="flex items-center justify-between">
              <Label class="text-xs">{{ t('sessions.workingDir') }}</Label>
              <label class="inline-flex items-center gap-2 cursor-pointer select-none">
                <span class="text-[11px] text-zinc-300">{{ t('sessions.autoCreateDir') }}</span>
                <Switch v-model="autoCreateDirByName" />
              </label>
            </div>

            <!-- Auto-create directory preview when Switch is ON -->
            <template v-if="autoCreateDirByName">
              <div class="h-8 px-2.5 rounded-md border border-zinc-800 bg-zinc-900/70 flex items-center gap-2 font-mono text-xs overflow-hidden">
                <FolderPlus class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                <span class="truncate text-zinc-400">
                  {{ (autoBaseRoot || selectedDeviceRoots[0] || '').replace(/\/+$/, '') }}/<span
                    :class="safeAutoFolderSegment ? 'text-amber-300 font-medium' : 'text-zinc-500'"
                  >{{ safeAutoFolderSegment || `slug-${newSlugSuffix}` }}</span>
                </span>
              </div>

              <div v-if="selectedDeviceRoots.length > 1" class="flex flex-wrap gap-1">
                <button
                  v-for="root in selectedDeviceRoots"
                  :key="root"
                  type="button"
                  class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded border transition-colors"
                  :class="
                    autoBaseRoot === root
                      ? 'bg-amber-500/15 border-amber-500/40 text-amber-300'
                      : 'bg-zinc-900 border-zinc-800 text-zinc-400 hover:text-zinc-200'
                  "
                  @click="autoBaseRoot = root"
                >
                  <Folder class="w-2.5 h-2.5" />
                  {{ root }}
                </button>
              </div>
            </template>

            <!-- Manual directory picker when Switch is OFF -->
            <template v-else>
              <div class="flex items-center gap-1.5">
                <Input
                  v-model="newWorkingDir"
                  placeholder="/workspace/existing-project"
                  class="h-8 font-mono text-xs flex-1"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  class="h-8 px-2.5 text-xs gap-1 shrink-0"
                  @click="dirBrowserOpen ? (dirBrowserOpen = false) : browseDeviceDir()"
                >
                  <FolderOpen class="w-3.5 h-3.5 text-amber-400" />
                  {{ dirBrowserOpen ? t('bridge.collapse') : t('sessions.pickDir') }}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  class="h-8 px-2 text-xs shrink-0"
                  :title="t('sessions.manualNewDir')"
                  @click="newFolderOpen = !newFolderOpen"
                >
                  <FolderPlus class="w-3.5 h-3.5" />
                </Button>
              </div>

              <div
                v-if="newFolderOpen"
                class="flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-900/60 p-1.5"
              >
                <Input
                  v-model="newFolderName"
                  :placeholder="t('sessions.newDirNamePlaceholder')"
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
                  {{ creatingFolder ? t('common.creating') : t('sessions.createAndUse') }}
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
                    {{ t('sessions.parentDir') }}
                  </button>
                </div>

                <div v-if="loadingDirs" aria-busy="true" class="p-2 space-y-1.5">
                  <div v-for="dk in 3" :key="`dir-skel-${dk}`" class="px-1.5 py-1 flex items-center gap-2">
                    <Skeleton class="w-3.5 h-3.5 shrink-0" />
                    <Skeleton class="h-3.5" :class="dk === 1 ? 'w-28' : dk === 2 ? 'w-36' : 'w-24'" />
                  </div>
                </div>
                <div v-else-if="browsedDirs.length === 0" class="p-2.5 text-center text-zinc-500">
                  {{ t('sessions.noSubdirs') }}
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
            </template>
          </div>

          <!-- 4. Permission Mode -->
          <div class="space-y-1">
            <Label class="text-xs flex items-center gap-1.5">
              <Shield class="w-3 h-3 text-amber-400" />
              {{ t('permission.label') }}
            </Label>
            <div class="grid grid-cols-3 gap-1.5">
              <button
                v-for="opt in permissionOptions"
                :key="opt.value"
                type="button"
                :title="opt.desc"
                class="px-2 py-1.5 rounded border text-left transition-colors"
                :class="
                  newPermissionMode === opt.value
                    ? 'border-amber-500/60 bg-amber-500/15 text-amber-200'
                    : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
                "
                @click="newPermissionMode = opt.value"
              >
                <div class="font-medium text-xs truncate">{{ opt.label }}</div>
              </button>
            </div>
          </div>

          <!-- 5. Target Floor -->
          <div class="space-y-1">
            <Label class="text-xs">{{ t('sessions.targetFloor') }}</Label>
            <Select v-if="workspaces.length > 0" v-model="newWorkspaceId">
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
                <span v-else class="text-zinc-500">{{ t('sessions.selectFloor') }}</span>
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
              {{ t('sessions.autoCreateB1') }}
            </div>
          </div>

          <!-- 6. Optional Initial Prompt -->
          <div class="space-y-1">
            <Label class="text-xs">{{ t('sessions.initialPrompt') }}</Label>
            <Input
              v-model="newInitialPrompt"
              :placeholder="t('sessions.initialPromptPlaceholder')"
              class="h-8 text-xs"
            />
          </div>

          <p v-if="createError" class="text-xs text-destructive">{{ createError }}</p>
        </div>

        <DialogFooter>
          <Button
            size="sm"
            :disabled="
              creating ||
              !newDeviceId ||
              !newProviderId ||
              !newDisplayName.trim() ||
              !newSlugValid ||
              newSlugConflict ||
              (!autoCreateDirByName && !newWorkingDir.trim())
            "
            @click="submitCreateWorker"
          >
            {{
              creating
                ? t('common.creating')
                : newInitialPrompt.trim()
                  ? t('sessions.createAndStart')
                  : t('sessions.createAndEnter')
            }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Mount Shared Session to Floor Dialog -->
    <Dialog v-model:open="mountDialogOpen">
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{{ t('sessions.mountDialogTitle') }}</DialogTitle>
        </DialogHeader>

        <div v-if="targetSession" class="space-y-3 py-1 text-xs">
          <div class="rounded-md border border-zinc-800 bg-zinc-900/60 p-2.5 space-y-1">
            <div class="font-medium text-zinc-100 truncate">{{ targetSession.name || targetSession.title }}</div>
            <div class="text-[11px] font-mono text-zinc-500 truncate">
              {{ targetSession.device_name }} / {{ targetSession.provider_id }} / #{{ shortSessionId(targetSession.external_session_id, 8) }}
            </div>
          </div>

          <div class="space-y-1">
            <Label class="text-xs">{{ t('sessions.workerName') }}</Label>
            <Input
              v-model="targetDisplayName"
              :placeholder="t('sessions.workerNameShortPlaceholder')"
              class="h-8 text-xs"
            />
          </div>

          <div class="space-y-1">
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                <Label class="text-xs">{{ t('sessions.workerSlug') }}</Label>
                <span
                  v-if="targetSlugBase && !targetSlugManual"
                  class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
                >
                  {{ t('common.autoGenerated') }}
                </span>
              </div>
              <button
                v-if="targetSlugManual"
                type="button"
                class="text-[11px] text-amber-400 hover:text-amber-300"
                @click="resetTargetAutoSlug"
              >
                {{ t('common.restoreAuto') }}
              </button>
            </div>
            <div class="flex items-center">
              <Input
                v-model="targetSlugBase"
                placeholder="worker"
                class="h-8 font-mono text-xs rounded-r-none flex-1"
                :class="
                  (targetSlugBase && !targetSlugValid) || targetSlugConflict
                    ? 'border-destructive'
                    : targetSlugBase && targetSlugValid
                      ? 'border-emerald-500/50'
                      : ''
                "
                @input="targetSlugManual = true"
              />
              <span class="h-8 px-2.5 flex items-center gap-1.5 rounded-r-md border border-l-0 border-zinc-800 bg-zinc-900 font-mono text-xs text-zinc-400 select-none whitespace-nowrap shrink-0">
                -{{ targetSlugSuffix }}
                <Check
                  v-if="targetSlugBase && targetSlugValid && !targetSlugConflict"
                  class="w-3.5 h-3.5 text-emerald-400"
                />
              </span>
            </div>
            <p v-if="targetSlugBase && !targetSlugValid" class="text-[11px] text-destructive">
              {{ t('common.slugRuleError') }}
            </p>
            <p v-else-if="targetSlugConflict" class="text-[11px] text-destructive">
              {{ t('common.slugConflictError') }}
            </p>
          </div>

          <div class="space-y-1">
            <Label class="text-xs">{{ t('sessions.targetFloor') }}</Label>
            <Select v-model="targetWorkspaceId">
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
                <span v-else class="text-zinc-500">{{ t('sessions.selectFloor') }}</span>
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

          <p v-if="mountError" class="text-xs text-destructive">{{ mountError }}</p>
        </div>

        <DialogFooter>
          <Button
            size="sm"
            :disabled="!targetWorkspaceId || !targetDisplayName.trim() || !targetSlugValid || targetSlugConflict"
            @click="submitMountToFloor"
          >
            {{ t('sessions.mountAndEnter') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
