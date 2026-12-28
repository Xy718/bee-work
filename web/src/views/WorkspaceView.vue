<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft,
  ArrowLeftRight,
  ArrowUp,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  Hexagon,
  LayoutGrid,
  MessageSquare,
  Monitor,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Route,
  Save,
  Send,
  Square,
  Terminal,
  Trash2,
  X,
} from 'lucide-vue-next'
import { api, extractApiError, getStoredToken } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import HexWorkspace3D, {
  type WorkspaceAgentItem,
  type WorkspaceCorridorItem,
} from '@/components/hex3d/HexWorkspace3D.vue'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import { spiralLayout } from '@/composables/useHexLayout'
import { formatCompactPath } from '@/lib/path'
import { generateSafeSuffix, isValidDnsLabel, toDnsSlug } from '@/lib/slug'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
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

interface ChatMessage {
  id: string
  sender_type: string
  sender_id: string | null
  sender_name: string
  content: string
  meta?: {
    source?: string
    terminal_role?: string
    thoughts?: string
    tool_calls?: Array<{ name: string }>
    provider_id?: string
    driver_id?: string
    external_session_id?: string
  }
  created_at: string
}

interface ProviderReportOption {
  provider_id: string
  display_name: string
  available: boolean
  resume_cmd_template?: string
  supports_session_discovery?: boolean
  supports_session_watch?: boolean
  preferred_driver_id: string | null
  drivers: Array<{ driver_id: string; driver_kind: string; available: boolean; status: string; models: string[] }>
}

interface DeviceOption {
  id: string
  name: string
  status: string
  allowed_roots: string[]
  providers_report: ProviderReportOption[]
}

interface DiscoveredSessionItem {
  external_session_id: string
  provider_id: string
  name?: string
  title: string
  working_dir: string
  updated_at: string
  git_branch?: string
  device_id?: string
  device_name?: string
  is_pending_session?: boolean
}

interface AggregatedProviderTarget {
  device_id: string
  device_name: string
  preferred_driver_id: string | null
  allowed_roots: string[]
}

interface AggregatedProviderOption {
  provider_id: string
  display_name: string
  available: boolean
  resume_cmd_template?: string
  supports_session_discovery?: boolean
  targets: AggregatedProviderTarget[]
}

interface TaskItem {
  id: string
  title: string
  description: string
  status: string
  priority: string
  assignee_agent_id: string | null
}

interface ScheduleItem {
  id: string
  name: string
  cron_expr: string
  prompt: string
  target_agent_id: string | null
  enabled: boolean
  next_run_at: string | null
}

interface SkillSummary {
  id: string
  slug: string
  name: string
  description?: string
  scopes?: string[]
  device_id?: string
  device_name?: string
}

interface FileEntry {
  name: string
  path: string
  is_dir: boolean
  size: number
}

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const workspaceId = computed(() => String(route.params.id))

const workspaceName = ref('')
const agents = ref<WorkspaceAgentItem[]>([])
const messages = ref<ChatMessage[]>([])
const devices = ref<DeviceOption[]>([])
const selectedAgentId = ref<string | null>(null)
const chatInput = ref('')
const chatScrollRef = ref<HTMLElement | null>(null)
const streamingBuffers = ref<Record<string, { text: string; thoughts: string }>>({})
const copiedResumeId = ref(false)

const selectedAgent = computed(
  () => agents.value.find((a) => a.id === selectedAgentId.value) ?? null,
)

const selectedAgentDevice = computed(() => {
  if (!selectedAgent.value?.device_id) return null
  return devices.value.find((d) => d.id === selectedAgent.value?.device_id) ?? null
})

// On-demand dialogs & worker-bound file drawer (zero permanent left sidebar)
const blackboardDialogOpen = ref(false)
const taskDialogOpen = ref(false)
const scheduleDialogOpen = ref(false)
const fileDrawerOpen = ref(false)

// Blackboard
const blackboardText = ref('')
const blackboardDraft = ref('')
const blackboardVersion = ref(1)
const savingBb = ref(false)
const blackboardError = ref('')

const blackboardHudLines = computed(() => {
  const raw = (blackboardText.value || '').trim()
  if (!raw) return []
  return raw
    .split(/\r?\n/)
    .map((line) => line.replace(/^#{1,6}\s*/, '').trim())
    .filter(Boolean)
    .slice(0, 4)
})

// Tasks
const tasks = ref<TaskItem[]>([])
const newTaskTitle = ref('')
const newTaskAssignee = ref('')
const creatingTask = ref(false)
const taskError = ref('')
const openTaskCount = computed(() => tasks.value.filter((t) => t.status !== 'done').length)

// Worker-bound Files Inspector
const NOISE_ENTRY_NAMES = new Set([
  '.git',
  '.venv',
  'venv',
  'node_modules',
  '__pycache__',
  '.pytest_cache',
  '.ruff_cache',
  '.mypy_cache',
  '.DS_Store',
  '.idea',
  '.vscode',
  '.tox',
  '.cache',
  '.next',
  '.nuxt',
  'coverage',
])
const browseDeviceId = ref('')
const browseRootPath = ref('')
const browsePath = ref('')
const fileEntries = ref<FileEntry[]>([])
const fileFilterQuery = ref('')
const hideNoiseFiles = ref(true)
const previewContent = ref('')
const previewPath = ref('')
const loadingPreview = ref(false)
const copiedFilePath = ref(false)
const fileError = ref('')
const loadingFiles = ref(false)

function isNoiseFileEntry(entry: FileEntry): boolean {
  return NOISE_ENTRY_NAMES.has(entry.name)
}

const hiddenNoiseCount = computed(
  () => fileEntries.value.filter((entry) => isNoiseFileEntry(entry)).length,
)

const visibleFileEntries = computed(() => {
  const q = fileFilterQuery.value.trim().toLowerCase()
  return [...fileEntries.value]
    .filter((entry) => {
      if (hideNoiseFiles.value && isNoiseFileEntry(entry)) return false
      if (q && !entry.name.toLowerCase().includes(q)) return false
      return true
    })
    .sort((a, b) => {
      if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1
      return a.name.localeCompare(b.name)
    })
})

const workerDirBreadcrumbs = computed(() => {
  const root = browseRootPath.value.replace(/\/+$/, '')
  const cur = browsePath.value.replace(/\/+$/, '')
  if (!root) {
    return cur ? [{ label: dirBasename(cur) || cur, path: cur }] : []
  }
  const rootLabel = dirBasename(root) || root
  const crumbs: Array<{ label: string; path: string }> = [{ label: rootLabel, path: root }]
  if (cur.startsWith(root + '/') && cur.length > root.length) {
    const rel = cur.slice(root.length + 1)
    let acc = root
    for (const seg of rel.split('/').filter(Boolean)) {
      acc = `${acc}/${seg}`
      crumbs.push({ label: seg, path: acc })
    }
  } else if (cur && cur !== root) {
    crumbs.push({ label: dirBasename(cur) || cur, path: cur })
  }
  return crumbs
})

function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function relativeToWorkerRoot(fullPath: string): string {
  const root = browseRootPath.value.replace(/\/+$/, '')
  const clean = fullPath.replace(/\/+$/, '')
  if (root && clean.startsWith(root + '/')) {
    return clean.slice(root.length + 1)
  }
  return fullPath
}

// Schedules
const schedules = ref<ScheduleItem[]>([])
const newSched = ref({ name: '', cron_expr: '0 9 * * *', prompt: '', target_agent_id: '' })
const creatingSchedule = ref(false)
const scheduleError = ref('')
const cronPresets = [
  { label: '每天 09:00', expr: '0 9 * * *' },
  { label: '工作日 09:30', expr: '30 9 * * 1-5' },
  { label: '每小时', expr: '0 * * * *' },
]

// Skills modal (lazy-loaded on demand)
const skillDialogOpen = ref(false)
const loadingSkills = ref(false)
const skillError = ref('')
const allSkills = ref<SkillSummary[]>([])
const syncedSkillSlugs = ref<Record<string, string>>({})
const syncingSkillId = ref('')

// Mount Session modal (device-free aggregated session pool)
const addDialogOpen = ref(false)
const mountMode = ref<'existing' | 'new'>('existing')
const mountProviderFilter = ref('')
const showAdvancedPrompt = ref(false)
const aggregatedProviders = ref<AggregatedProviderOption[]>([])
const discoveredSessions = ref<DiscoveredSessionItem[]>([])
const loadingSessions = ref(false)
const newDirBrowserOpen = ref(false)
const loadingNewDirs = ref(false)
const newBrowsedPath = ref('')
const newBrowsedDirs = ref<Array<{ name: string; path: string; is_dir: boolean }>>([])

const newAgent = ref({
  slug: '',
  display_name: '',
  system_prompt: '',
  device_id: '',
  provider_id: 'claude',
  driver_id: '',
  external_session_id: '',
  session_title: '',
  working_dir: '',
  is_coordinator: false,
  hex_q: 1,
  hex_r: 0,
})

// Rebind Session modal for an existing seat
const rebindDialogOpen = ref(false)
const rebindSessions = ref<DiscoveredSessionItem[]>([])
const loadingRebindSessions = ref(false)
const rebindExternalId = ref('')
const rebindTitle = ref('')
const rebindWorkingDir = ref('')
const newAgentFolderOpen = ref(false)
const newAgentFolderName = ref('')
const creatingNewAgentFolder = ref(false)
const newAutoCreateDir = ref(true)
const newAutoBaseRoot = ref('')
const newAgentSlugBase = ref('')
const newAgentSlugSuffix = ref(generateSafeSuffix(6))
const newAgentSlugManual = ref(false)

// Inline rename for selected worker in right chat header
const renamingSelected = ref(false)
const renameSelectedDraft = ref('')
const savingSelectedRename = ref(false)

// 3D Hex ref + Tactical Worker Spawn / Arrival HUD feedback + Corridor / Empty Slot Action Bar
const hex3dRef = ref<InstanceType<typeof HexWorkspace3D> | null>(null)
const corridors = ref<WorkspaceCorridorItem[]>([])
const activeHexAction = ref<
  | { kind: 'empty'; q: number; r: number }
  | { kind: 'corridor'; q: number; r: number; corridor: WorkspaceCorridorItem }
  | null
>(null)
const placingCorridor = ref(false)
const renamingCorridor = ref(false)
const corridorLabelDraft = ref('')
const hexActionError = ref('')
const activeDelegations = ref<Array<{ fromAgentId: string; toAgentId: string; expiresAt: number }>>([])
let delegationSweepTimer: ReturnType<typeof setTimeout> | null = null

function recordPeerCommunication(fromAgentId: string, toAgentId: string, ttlMs = 6500) {
  if (!fromAgentId || !toAgentId || fromAgentId === toAgentId) return
  const expiresAt = Date.now() + ttlMs
  const existing = activeDelegations.value.find(
    (d) => d.fromAgentId === fromAgentId && d.toAgentId === toAgentId,
  )
  if (existing) {
    existing.expiresAt = Math.max(existing.expiresAt, expiresAt)
  } else {
    activeDelegations.value = [...activeDelegations.value, { fromAgentId, toAgentId, expiresAt }]
  }
  scheduleDelegationSweep()
}

function scheduleDelegationSweep() {
  if (delegationSweepTimer) clearTimeout(delegationSweepTimer)
  if (activeDelegations.value.length === 0) return
  delegationSweepTimer = setTimeout(() => {
    const now = Date.now()
    activeDelegations.value = activeDelegations.value.filter((d) => {
      if (d.expiresAt > now) return true
      const target = agents.value.find((a) => a.id === d.toAgentId)
      return Boolean(
        target &&
          (target.runtime_state === 'thinking' ||
            target.runtime_state === 'tool_running' ||
            target.runtime_state === 'replying'),
      )
    })
    if (activeDelegations.value.length > 0) {
      scheduleDelegationSweep()
    }
  }, 1000)
}
const creatingSeat = ref(false)
const recentlySpawnedId = ref<string | null>(null)
const spawnBanner = ref<{
  id: string
  name: string
  slug: string
  providerId: string
  workingDir: string
  hexQ: number
  hexR: number
} | null>(null)
let spawnBannerTimer: ReturnType<typeof setTimeout> | null = null
let spawnHighlightTimer: ReturnType<typeof setTimeout> | null = null

const quickStarterPrompts = [
  '查看当前工作目录结构并简要汇报关键模块',
  '检查当前 Git 状态与最近一次提交变更',
  '读取房间黑板目标并给出下一步执行建议',
]

function celebrateWorkerArrival(agent: WorkspaceAgentItem) {
  selectedAgentId.value = agent.id
  renamingSelected.value = false
  recentlySpawnedId.value = agent.id
  spawnBanner.value = {
    id: agent.id,
    name: agent.display_name || agent.slug,
    slug: agent.slug,
    providerId: agent.provider_id,
    workingDir: agent.working_dir,
    hexQ: agent.hex_q,
    hexR: agent.hex_r,
  }
  if (spawnBannerTimer) clearTimeout(spawnBannerTimer)
  spawnBannerTimer = setTimeout(() => {
    spawnBanner.value = null
  }, 4200)
  if (spawnHighlightTimer) clearTimeout(spawnHighlightTimer)
  spawnHighlightTimer = setTimeout(() => {
    recentlySpawnedId.value = null
  }, 2400)
  nextTick(() => {
    setTimeout(() => {
      hex3dRef.value?.triggerSpawnEffect(agent.id)
    }, 60)
  })
}

async function sendQuickPromptToAgent(agent: WorkspaceAgentItem, promptText: string) {
  const mentionTarget = agent.display_name || agent.slug
  await api.post(`/workspaces/${workspaceId.value}/chat`, {
    content: `@${mentionTarget} ${promptText}`,
  })
}

function pickNextEmptyRoomHex(): { q: number; r: number } {
  const occupied = new Set<string>(['0:0'])
  for (const ag of agents.value) {
    occupied.add(`${ag.hex_q}:${ag.hex_r}`)
  }
  for (const c of corridors.value) {
    occupied.add(`${c.hex_q}:${c.hex_r}`)
  }
  for (const c of spiralLayout(36)) {
    if (!occupied.has(`${c.q}:${c.r}`)) return c
  }
  return { q: 1, r: 0 }
}

const activeSlotCoord = computed(() =>
  activeHexAction.value ? { q: activeHexAction.value.q, r: activeHexAction.value.r } : null,
)
const activeCorridorId = computed(() =>
  activeHexAction.value?.kind === 'corridor' ? activeHexAction.value.corridor.id : null,
)

function onEmptyHexClick(coord: { q: number; r: number }) {
  renamingCorridor.value = false
  hexActionError.value = ''
  if (
    activeHexAction.value?.kind === 'empty' &&
    activeHexAction.value.q === coord.q &&
    activeHexAction.value.r === coord.r
  ) {
    activeHexAction.value = null
    return
  }
  activeHexAction.value = { kind: 'empty', q: coord.q, r: coord.r }
}

function onEmptyHexDblClick(coord: { q: number; r: number }) {
  activeHexAction.value = null
  hexActionError.value = ''
  openCreateAt(coord)
}

function onCorridorHexClick(corridor: WorkspaceCorridorItem) {
  selectedAgentId.value = null
  renamingCorridor.value = false
  hexActionError.value = ''
  corridorLabelDraft.value = corridor.label || ''
  if (
    activeHexAction.value?.kind === 'corridor' &&
    activeHexAction.value.corridor.id === corridor.id
  ) {
    activeHexAction.value = null
    return
  }
  activeHexAction.value = {
    kind: 'corridor',
    q: corridor.hex_q,
    r: corridor.hex_r,
    corridor,
  }
}

async function placeCorridorAtActiveSlot() {
  if (!activeHexAction.value || activeHexAction.value.kind !== 'empty' || placingCorridor.value) {
    return
  }
  const { q, r } = activeHexAction.value
  placingCorridor.value = true
  hexActionError.value = ''
  try {
    const { data } = await api.post(`/workspaces/${workspaceId.value}/corridors`, {
      hex_q: q,
      hex_r: r,
      label: '',
    })
    corridors.value = data.corridors || []
    activeHexAction.value = null
  } catch (err: unknown) {
    hexActionError.value = extractApiError(err, '铺设过道失败')
  } finally {
    placingCorridor.value = false
  }
}

function startCorridorRename() {
  if (activeHexAction.value?.kind !== 'corridor') return
  corridorLabelDraft.value = activeHexAction.value.corridor.label || ''
  hexActionError.value = ''
  renamingCorridor.value = true
}

async function saveCorridorRename() {
  if (activeHexAction.value?.kind !== 'corridor') return
  const cid = activeHexAction.value.corridor.id
  const clean = corridorLabelDraft.value.trim()
  hexActionError.value = ''
  try {
    const { data } = await api.patch(`/workspaces/${workspaceId.value}/corridors/${cid}`, {
      label: clean,
    })
    corridors.value = data.corridors || []
    const updated = corridors.value.find((c) => c.id === cid)
    if (updated) {
      activeHexAction.value = {
        kind: 'corridor',
        q: updated.hex_q,
        r: updated.hex_r,
        corridor: updated,
      }
    }
    renamingCorridor.value = false
  } catch (err: unknown) {
    hexActionError.value = extractApiError(err, '重命名过道失败')
  }
}

async function removeActiveCorridor() {
  if (activeHexAction.value?.kind !== 'corridor') return
  const cid = activeHexAction.value.corridor.id
  hexActionError.value = ''
  try {
    const { data } = await api.delete(`/workspaces/${workspaceId.value}/corridors/${cid}`)
    corridors.value = data.corridors || []
    activeHexAction.value = null
    renamingCorridor.value = false
  } catch (err: unknown) {
    hexActionError.value = extractApiError(err, '移除过道失败')
  }
}

function onHexActionKeydown(e: KeyboardEvent) {
  if (
    !activeHexAction.value ||
    addDialogOpen.value ||
    rebindDialogOpen.value ||
    skillDialogOpen.value ||
    blackboardDialogOpen.value ||
    taskDialogOpen.value ||
    scheduleDialogOpen.value
  ) {
    return
  }
  const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase()
  if (tag === 'input' || tag === 'textarea' || (e.target as HTMLElement | null)?.isContentEditable) {
    return
  }
  if (e.key === 'Escape') {
    activeHexAction.value = null
    renamingCorridor.value = false
    return
  }
  const k = e.key.toLowerCase()
  if (activeHexAction.value.kind === 'empty') {
    if (k === 'a') {
      e.preventDefault()
      const coord = { q: activeHexAction.value.q, r: activeHexAction.value.r }
      activeHexAction.value = null
      openCreateAt(coord)
    } else if (k === 'c') {
      e.preventDefault()
      placeCorridorAtActiveSlot()
    }
  } else if (activeHexAction.value.kind === 'corridor') {
    if (k === 'a') {
      e.preventDefault()
      const coord = { q: activeHexAction.value.q, r: activeHexAction.value.r }
      activeHexAction.value = null
      openCreateAt(coord)
    } else if (k === 'r') {
      e.preventDefault()
      startCorridorRename()
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault()
      removeActiveCorridor()
    }
  }
}

const filteredMountSessions = computed(() => {
  const pool = discoveredSessions.value.filter((s) => !s.is_pending_session && s.external_session_id)
  if (!mountProviderFilter.value) return pool
  return pool.filter((s) => s.provider_id === mountProviderFilter.value)
})

const selectedNewDevice = computed(
  () => devices.value.find((d) => d.id === newAgent.value.device_id) || null,
)

const selectedNewDeviceProviders = computed(
  () => selectedNewDevice.value?.providers_report || [],
)

const selectedNewProvider = computed(
  () => selectedNewDeviceProviders.value.find((p) => p.provider_id === newAgent.value.provider_id) || null,
)

const candidateAllowedRoots = computed(() => selectedNewDevice.value?.allowed_roots || [])

const newAgentSlugValid = computed(() => isValidDnsLabel(newAgentSlugBase.value))
const newAgentFullSlug = computed(() =>
  newAgentSlugBase.value ? `${newAgentSlugBase.value}-${newAgentSlugSuffix.value}` : '',
)
const newAgentSlugConflict = computed(() => {
  if (!newAgentFullSlug.value) return false
  return agents.value.some((a) => a.slug.toLowerCase() === newAgentFullSlug.value.toLowerCase())
})

watch(
  () => newAgent.value.display_name,
  (val) => {
    if (!newAgentSlugManual.value) {
      newAgentSlugBase.value = toDnsSlug(val, 28)
    }
  },
)

function resetNewAgentAutoSlug() {
  newAgentSlugManual.value = false
  newAgentSlugBase.value = toDnsSlug(newAgent.value.display_name, 28)
}

const safeNewAutoFolderSegment = computed(() =>
  newAgentSlugValid.value ? newAgentFullSlug.value : '',
)

const computedNewAutoWorkingDir = computed(() => {
  const base = (newAutoBaseRoot.value || candidateAllowedRoots.value[0] || '').replace(/\/+$/, '')
  if (!base) return ''
  const seg = safeNewAutoFolderSegment.value
  return seg ? `${base}/${seg}` : base
})

const visibleNewRootShortcuts = computed(() =>
  candidateAllowedRoots.value.filter(
    (r) => candidateAllowedRoots.value.length > 1 || r !== newAgent.value.working_dir.trim(),
  ),
)

const canBrowseNewParentDir = computed(() => {
  const cur = newBrowsedPath.value.replace(/\/+$/, '')
  if (!cur) return false
  return candidateAllowedRoots.value.some((r) => {
    const rc = r.replace(/\/+$/, '')
    return cur.startsWith(rc + '/') && cur.length > rc.length
  })
})

const parentBrowsePath = computed(() => {
  const clean = browsePath.value.replace(/\/+$/, '')
  const root = browseRootPath.value.replace(/\/+$/, '')
  if (!clean || clean === '/' || (root && clean === root)) return ''
  const idx = clean.lastIndexOf('/')
  return idx <= 0 ? '/' : clean.slice(0, idx)
})

let eventSource: EventSource | null = null
const passTimers: Record<string, ReturnType<typeof setTimeout>> = {}

function scrollChatToBottom() {
  nextTick(() => {
    const el = chatScrollRef.value
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  })
}

function dirBasename(pathStr: string): string {
  const clean = (pathStr || '').replace(/\/+$/, '')
  const parts = clean.split('/').filter(Boolean)
  return parts[parts.length - 1] || ''
}

function formatSessionTime(iso: string): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function resolveResumeCommand(agent: WorkspaceAgentItem): string {
  const sid = agent.external_session_id
  if (!sid) return ''
  const dev = devices.value.find((d) => d.id === agent.device_id)
  const prov = dev?.providers_report.find((p) => p.provider_id === agent.provider_id)
  const tpl = prov?.resume_cmd_template
  if (tpl && tpl.includes('{session_id}')) {
    return tpl.replace('{session_id}', sid)
  }
  return sid
}

async function copyResumeCommand() {
  if (!selectedAgent.value?.external_session_id) return
  const cmd = resolveResumeCommand(selectedAgent.value)
  await navigator.clipboard.writeText(cmd)
  copiedResumeId.value = true
  setTimeout(() => {
    copiedResumeId.value = false
  }, 1500)
}

async function refreshMountSessions() {
  loadingSessions.value = true
  try {
    const { data } = await api.get('/sessions', { params: { limit: 50 } })
    aggregatedProviders.value = data.providers || []
    discoveredSessions.value = data.items || []
    // 自动关联新会话模式下的默认在线节点
    syncNewModeTargetDevice()
  } catch {
    discoveredSessions.value = []
  } finally {
    loadingSessions.value = false
  }
}

function syncNewModeTargetDevice() {
  let dev = devices.value.find((d) => d.id === newAgent.value.device_id && d.status === 'online')
  if (!dev) {
    dev = devices.value.find((d) => d.status === 'online') || devices.value[0]
  }
  if (!dev) return
  newAgent.value.device_id = dev.id
  const curProv = dev.providers_report.find(
    (p) => p.provider_id === newAgent.value.provider_id && p.available,
  )
  if (!curProv) {
    const firstReady = dev.providers_report.find((p) => p.available) || dev.providers_report[0]
    if (firstReady) newAgent.value.provider_id = firstReady.provider_id
  }
  if (!newAgent.value.working_dir || !dev.allowed_roots.some((r) => newAgent.value.working_dir.startsWith(r))) {
    newAgent.value.working_dir = dev.allowed_roots?.[0] || ''
  }
  newAutoBaseRoot.value = dev.allowed_roots?.[0] || ''
}

function onNewDeviceSelectChange() {
  const dev = selectedNewDevice.value
  if (!dev) return
  const curProv = dev.providers_report.find(
    (p) => p.provider_id === newAgent.value.provider_id && p.available,
  )
  if (!curProv) {
    const firstReady = dev.providers_report.find((p) => p.available) || dev.providers_report[0]
    if (firstReady) newAgent.value.provider_id = firstReady.provider_id
  }
  const root = dev.allowed_roots?.[0] || ''
  newAutoBaseRoot.value = root
  newAgent.value.working_dir = root
  newDirBrowserOpen.value = false
  newBrowsedDirs.value = []
}

async function browseNewAgentDir(targetPath?: string) {
  if (!newAgent.value.device_id) return
  const queryPath = targetPath ?? (newAgent.value.working_dir.trim() || candidateAllowedRoots.value[0] || '')
  if (!queryPath) return
  newDirBrowserOpen.value = true
  loadingNewDirs.value = true
  try {
    const { data } = await api.get(`/devices/${newAgent.value.device_id}/dirs`, {
      params: { path: queryPath },
    })
    newBrowsedPath.value = data.path || queryPath
    newBrowsedDirs.value = data.directories || []
    newAgent.value.working_dir = newBrowsedPath.value
  } finally {
    loadingNewDirs.value = false
  }
}

async function createNewAgentWorkerDir() {
  const folder = newAgentFolderName.value.trim().replace(/^\/+|\/+$/g, '')
  if (!newAgent.value.device_id || !folder) return
  const baseDir = (
    (newDirBrowserOpen.value ? newBrowsedPath.value : newAgent.value.working_dir.trim()) ||
    candidateAllowedRoots.value[0] ||
    ''
  ).replace(/\/+$/, '')
  if (!baseDir) return
  creatingNewAgentFolder.value = true
  try {
    const targetPath = `${baseDir}/${folder}`
    const { data } = await api.post(`/devices/${newAgent.value.device_id}/dirs`, { path: targetPath })
    const createdPath = data.path || targetPath
    newAgent.value.working_dir = createdPath
    newAgentFolderName.value = ''
    newAgentFolderOpen.value = false
    onWorkingDirInput()
    if (newDirBrowserOpen.value) {
      await browseNewAgentDir(createdPath)
    }
  } finally {
    creatingNewAgentFolder.value = false
  }
}

function browseNewParentDir() {
  const cur = newBrowsedPath.value.replace(/\/+$/, '')
  const idx = cur.lastIndexOf('/')
  if (idx > 0) {
    browseNewAgentDir(cur.slice(0, idx))
  }
}

function pickDiscoveredSession(item: DiscoveredSessionItem) {
  if (item.device_id) {
    newAgent.value.device_id = item.device_id
  }
  newAgent.value.provider_id = item.provider_id
  newAgent.value.external_session_id = item.external_session_id
  newAgent.value.session_title = item.title
  newAgent.value.working_dir = item.working_dir
  const base = dirBasename(item.working_dir) || item.provider_id
  const chosenName = item.name || item.title || `${item.provider_id} (${base})`
  newAgentSlugManual.value = false
  newAgent.value.display_name = chosenName
  newAgentSlugBase.value = toDnsSlug(chosenName, 28) || toDnsSlug(item.provider_id, 28)
}

function onWorkingDirInput() {
  // manual working_dir edited
}

watch(
  () => addDialogOpen.value,
  (isOpen) => {
    if (isOpen) {
      refreshMountSessions()
    }
  },
)

async function loadWorkspace() {
  const [wsResp, msgResp, devResp, bbResp, taskResp, schedResp] = await Promise.all([
    api.get(`/workspaces/${workspaceId.value}`),
    api.get(`/workspaces/${workspaceId.value}/messages`),
    api.get('/devices'),
    api.get(`/workspaces/${workspaceId.value}/blackboard`),
    api.get(`/workspaces/${workspaceId.value}/tasks`),
    api.get(`/workspaces/${workspaceId.value}/schedules`),
  ])
  workspaceName.value = wsResp.data.name
  agents.value = wsResp.data.agents || []
  corridors.value = wsResp.data.corridors || wsResp.data.layout_config?.corridors || []
  messages.value = msgResp.data.items || []
  devices.value = devResp.data.items || []
  const rawBb = bbResp.data.content || ''
  blackboardText.value = rawBb.trim() === '<slot />' ? '' : rawBb
  blackboardVersion.value = bbResp.data.version || 1
  tasks.value = taskResp.data.items || []
  schedules.value = schedResp.data.items || []

  scrollChatToBottom()
}

async function connectSse() {
  let url = `/api/v1/workspaces/${workspaceId.value}/events`
  if (auth.authRequired && getStoredToken()) {
    const { data } = await api.post('/auth/sse-token')
    if (data.sse_token) {
      url += `?sse_token=${encodeURIComponent(data.sse_token)}`
    }
  }
  eventSource = new EventSource(url)
  eventSource.addEventListener('message.created', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const item = parsed.data as ChatMessage
    if (!messages.value.some((m) => m.id === item.id)) {
      messages.value.push(item)
    }
    if (item.sender_id && streamingBuffers.value[item.sender_id]) {
      delete streamingBuffers.value[item.sender_id]
    }
    if (item.sender_type === 'agent' && item.sender_id && item.content) {
      for (const peer of agents.value) {
        if (peer.id === item.sender_id) continue
        const hitSlug = peer.slug && item.content.toLowerCase().includes(`@${peer.slug.toLowerCase()}`)
        const hitName = peer.display_name && item.content.includes(`@${peer.display_name}`)
        if (hitSlug || hitName) {
          recordPeerCommunication(item.sender_id, peer.id, 6500)
        }
      }
    }
    scrollChatToBottom()
  })
  eventSource.addEventListener('agent.state', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data
    const target = agents.value.find((a) => a.id === d.agent_id)
    if (!target) return

    if (d.passed) {
      delete streamingBuffers.value[d.agent_id]
      target.runtime_state = 'passed'
      target.last_error = ''
      if (passTimers[target.id]) clearTimeout(passTimers[target.id])
      passTimers[target.id] = setTimeout(() => {
        if (target.runtime_state === 'passed') {
          target.runtime_state = 'idle'
        }
      }, 1800)
      return
    }

    target.runtime_state = d.state
    target.last_error = d.error || ''
    if (d.state === 'idle' || d.state === 'error') {
      delete streamingBuffers.value[d.agent_id]
      scheduleDelegationSweep()
    }
  })
  eventSource.addEventListener('agent.delegated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data || {}
    const fromAg = agents.value.find((a) => a.slug.toLowerCase() === String(d.from_slug || '').toLowerCase())
    const toAg = agents.value.find((a) => a.slug.toLowerCase() === String(d.to_slug || '').toLowerCase())
    if (fromAg && toAg) {
      recordPeerCommunication(fromAg.id, toAg.id, 8000)
    }
  })
  eventSource.addEventListener('agent.updated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data
    const target = agents.value.find((a) => a.id === d.agent_id)
    if (target && d.external_session_id !== undefined) {
      target.external_session_id = d.external_session_id
    }
  })
  eventSource.addEventListener('agent.stream', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data
    if (!streamingBuffers.value[d.agent_id]) {
      streamingBuffers.value[d.agent_id] = { text: '', thoughts: '' }
    }
    if (d.kind === 'text') {
      streamingBuffers.value[d.agent_id].text += d.delta || ''
    } else if (d.kind === 'thought') {
      streamingBuffers.value[d.agent_id].thoughts += d.delta || ''
    }
    scrollChatToBottom()
  })
  eventSource.addEventListener('blackboard.updated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    blackboardText.value = parsed.data.content
    blackboardVersion.value = parsed.data.version
  })
  eventSource.addEventListener('corridor.updated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    corridors.value = parsed.data?.corridors || []
  })
}

function openBlackboardDialog() {
  blackboardDraft.value = blackboardText.value
  blackboardError.value = ''
  blackboardDialogOpen.value = true
}

function openTaskDialog() {
  taskError.value = ''
  taskDialogOpen.value = true
}

function openScheduleDialog() {
  scheduleError.value = ''
  scheduleDialogOpen.value = true
}

function syncWorkerFileContext(agent: WorkspaceAgentItem | null) {
  if (!agent || !agent.device_id || !agent.working_dir) {
    fileDrawerOpen.value = false
    return
  }
  browseDeviceId.value = agent.device_id
  browseRootPath.value = agent.working_dir
  browsePath.value = agent.working_dir
  previewPath.value = ''
  previewContent.value = ''
  fileFilterQuery.value = ''
  loadFiles(agent.working_dir)
}

function toggleWorkerFiles() {
  if (fileDrawerOpen.value) {
    fileDrawerOpen.value = false
    return
  }
  if (!selectedAgent.value?.device_id || !selectedAgent.value?.working_dir) return
  fileDrawerOpen.value = true
  syncWorkerFileContext(selectedAgent.value)
}

watch(
  () => selectedAgent.value?.id || null,
  (newId, oldId) => {
    if (!newId) {
      fileDrawerOpen.value = false
      return
    }
    if (fileDrawerOpen.value && newId !== oldId) {
      syncWorkerFileContext(selectedAgent.value)
    }
  },
)

function insertFileRefIntoChat(entryPath: string, isDir = false) {
  const rel = relativeToWorkerRoot(entryPath)
  const cleanRef = isDir ? `${rel.replace(/\/+$/, '')}/` : rel
  const workerLabel = selectedAgent.value?.display_name || selectedAgent.value?.slug || ''
  let prefix = chatInput.value.trim()
  if (workerLabel && !prefix.includes(`@${workerLabel}`)) {
    prefix = prefix ? `${prefix} @${workerLabel}` : `@${workerLabel}`
  }
  chatInput.value = `${prefix ? prefix + ' ' : ''}${cleanRef} `
}

async function copyCurrentWorkerPath(pathStr: string) {
  if (!pathStr) return
  await navigator.clipboard.writeText(pathStr)
  copiedFilePath.value = true
  setTimeout(() => {
    copiedFilePath.value = false
  }, 1400)
}

async function sendMessage() {
  const text = chatInput.value.trim()
  if (!text) return
  chatInput.value = ''
  await api.post(`/workspaces/${workspaceId.value}/chat`, { content: text })
}

function insertMention(label: string) {
  chatInput.value = `${chatInput.value ? chatInput.value + ' ' : ''}@${label} `
}

function startRenameSelected() {
  if (!selectedAgent.value) return
  renameSelectedDraft.value = selectedAgent.value.display_name || selectedAgent.value.slug
  renamingSelected.value = true
}

async function saveSelectedRename() {
  if (!selectedAgent.value) return
  const clean = renameSelectedDraft.value.trim()
  if (!clean) return
  savingSelectedRename.value = true
  try {
    await api.patch(`/agents/${selectedAgent.value.id}`, { display_name: clean })
    if (selectedAgent.value.external_session_id) {
      await api.put('/sessions/name', {
        name: clean,
        agent_id: selectedAgent.value.id,
        device_id: selectedAgent.value.device_id,
        provider_id: selectedAgent.value.provider_id,
        external_session_id: selectedAgent.value.external_session_id,
      })
    }
    selectedAgent.value.display_name = clean
    renamingSelected.value = false
  } finally {
    savingSelectedRename.value = false
  }
}

async function cancelTurn(agentId: string) {
  await api.post(`/agents/${agentId}/cancel`)
}

function openCreateAt(coord: { q: number; r: number }) {
  const firstOnline = devices.value.find((d) => d.status === 'online') || devices.value[0]
  const defaultProv =
    firstOnline?.providers_report.find((p) => p.available) || firstOnline?.providers_report[0]
  const defaultRoot = firstOnline?.allowed_roots?.[0] || ''
  const provId = defaultProv?.provider_id || 'claude'
  mountMode.value = 'existing'
  mountProviderFilter.value = ''
  showAdvancedPrompt.value = false
  newDirBrowserOpen.value = false
  newAgentFolderOpen.value = false
  newAgentFolderName.value = ''
  newAutoCreateDir.value = true
  newAutoBaseRoot.value = defaultRoot
  newAgentSlugBase.value = ''
  newAgentSlugSuffix.value = generateSafeSuffix(6)
  newAgentSlugManual.value = false

  newAgent.value = {
    slug: '',
    display_name: '',
    system_prompt: '',
    device_id: firstOnline?.id || '',
    provider_id: provId,
    driver_id: '',
    external_session_id: '',
    session_title: '',
    working_dir: defaultRoot,
    is_coordinator: agents.value.length === 0,
    hex_q: coord.q,
    hex_r: coord.r,
  }
  addDialogOpen.value = true
}

async function submitNewAgent() {
  const dispName = newAgent.value.display_name.trim()
  const slug = newAgentFullSlug.value
  if (!dispName || !newAgentSlugValid.value || newAgentSlugConflict.value || !slug) return
  const extSid = mountMode.value === 'existing' ? newAgent.value.external_session_id.trim() : ''
  creatingSeat.value = true
  try {
    let finalWorkingDir = newAgent.value.working_dir.trim()

    if (mountMode.value === 'new' && newAutoCreateDir.value) {
      finalWorkingDir = computedNewAutoWorkingDir.value
      if (newAgent.value.device_id && finalWorkingDir) {
        const { data: dirRes } = await api.post(`/devices/${newAgent.value.device_id}/dirs`, {
          path: finalWorkingDir,
        })
        finalWorkingDir = dirRes.path || finalWorkingDir
      }
    }

    if (extSid && newAgent.value.device_id) {
      await api.put('/sessions/name', {
        name: dispName,
        device_id: newAgent.value.device_id,
        provider_id: newAgent.value.provider_id,
        external_session_id: extSid,
      })
    }

    const { data: createdAgent } = await api.post(`/workspaces/${workspaceId.value}/agents`, {
      slug,
      display_name: dispName,
      system_prompt: newAgent.value.system_prompt,
      device_id: newAgent.value.device_id || null,
      provider_id: newAgent.value.provider_id,
      driver_id: newAgent.value.driver_id || null,
      external_session_id: extSid || null,
      session_title: extSid ? newAgent.value.session_title : '',
      working_dir: finalWorkingDir,
      is_coordinator: newAgent.value.is_coordinator,
      hex_q: newAgent.value.hex_q,
      hex_r: newAgent.value.hex_r,
    })
    addDialogOpen.value = false
    await loadWorkspace()
    const landed = agents.value.find((a) => a.id === createdAgent?.id)
    if (landed) {
      celebrateWorkerArrival(landed)
    }
  } finally {
    creatingSeat.value = false
  }
}

async function openRebindDialog() {
  if (!selectedAgent.value) return
  rebindExternalId.value = selectedAgent.value.external_session_id || ''
  rebindTitle.value = selectedAgent.value.session_title || ''
  rebindWorkingDir.value = selectedAgent.value.working_dir || ''
  rebindDialogOpen.value = true

  loadingRebindSessions.value = true
  try {
    const { data } = await api.get('/sessions', {
      params: { provider_id: selectedAgent.value.provider_id, limit: 40 },
    })
    rebindSessions.value = data.items || []
  } catch {
    rebindSessions.value = []
  } finally {
    loadingRebindSessions.value = false
  }
}

function selectRebindCandidate(item: DiscoveredSessionItem) {
  rebindExternalId.value = item.external_session_id
  rebindTitle.value = item.title
  rebindWorkingDir.value = item.working_dir
}

async function submitRebindSession() {
  if (!selectedAgent.value) return
  await api.post(`/agents/${selectedAgent.value.id}/bind-session`, {
    external_session_id: rebindExternalId.value.trim() || null,
    session_title: rebindTitle.value.trim(),
    working_dir: rebindWorkingDir.value.trim() || null,
    display_name: rebindTitle.value.trim() || null,
  })
  rebindDialogOpen.value = false
  await loadWorkspace()
}

async function resetToCleanSession() {
  if (!selectedAgent.value) return
  await api.post(`/agents/${selectedAgent.value.id}/reset-session`)
  rebindDialogOpen.value = false
  await loadWorkspace()
}

async function removeAgent(id: string) {
  await api.delete(`/agents/${id}`)
  if (selectedAgentId.value === id) selectedAgentId.value = null
  await loadWorkspace()
}

async function saveBlackboard() {
  savingBb.value = true
  blackboardError.value = ''
  try {
    const { data } = await api.put(`/workspaces/${workspaceId.value}/blackboard`, {
      content: blackboardDraft.value,
    })
    blackboardText.value = blackboardDraft.value
    blackboardVersion.value = data.version
    blackboardDialogOpen.value = false
  } catch (err: unknown) {
    blackboardError.value = extractApiError(err, '保存黑板失败')
  } finally {
    savingBb.value = false
  }
}

async function createTask() {
  if (!newTaskTitle.value.trim() || creatingTask.value) return
  creatingTask.value = true
  taskError.value = ''
  try {
    await api.post(`/workspaces/${workspaceId.value}/tasks`, {
      title: newTaskTitle.value.trim(),
      assignee_agent_id: newTaskAssignee.value || null,
    })
    newTaskTitle.value = ''
    const { data } = await api.get(`/workspaces/${workspaceId.value}/tasks`)
    tasks.value = data.items || []
  } catch (err: unknown) {
    taskError.value = extractApiError(err, '创建任务失败')
  } finally {
    creatingTask.value = false
  }
}

async function setTaskStatus(taskId: string, statusVal: string) {
  taskError.value = ''
  try {
    await api.patch(`/workspaces/${workspaceId.value}/tasks/${taskId}`, { status: statusVal })
    const { data } = await api.get(`/workspaces/${workspaceId.value}/tasks`)
    tasks.value = data.items || []
  } catch (err: unknown) {
    taskError.value = extractApiError(err, '更新任务状态失败')
  }
}

async function removeTask(taskId: string) {
  taskError.value = ''
  try {
    await api.delete(`/workspaces/${workspaceId.value}/tasks/${taskId}`)
    const { data } = await api.get(`/workspaces/${workspaceId.value}/tasks`)
    tasks.value = data.items || []
  } catch (err: unknown) {
    taskError.value = extractApiError(err, '删除任务失败')
  }
}

async function dispatchTask(taskId: string) {
  taskError.value = ''
  try {
    await api.post(`/workspaces/${workspaceId.value}/tasks/${taskId}/dispatch`)
  } catch (err: unknown) {
    taskError.value = extractApiError(err, '派发任务失败')
  }
}

async function loadFiles(targetPath?: string) {
  if (!browseDeviceId.value) return
  const pathToUse = targetPath ?? browsePath.value
  if (!pathToUse) return
  fileError.value = ''
  loadingFiles.value = true
  try {
    const { data } = await api.get(`/workspaces/${workspaceId.value}/files`, {
      params: { device_id: browseDeviceId.value, path: pathToUse },
    })
    browsePath.value = data.path
    fileEntries.value = data.entries || []
  } catch (err: unknown) {
    fileError.value = extractApiError(err, '读取目录失败，请确认所属设备在线')
  } finally {
    loadingFiles.value = false
  }
}

async function openEntry(entry: FileEntry) {
  if (entry.is_dir) {
    previewPath.value = ''
    previewContent.value = ''
    await loadFiles(entry.path)
    return
  }
  loadingPreview.value = true
  fileError.value = ''
  try {
    const { data } = await api.get(`/workspaces/${workspaceId.value}/files/read`, {
      params: { device_id: browseDeviceId.value, path: entry.path },
    })
    previewPath.value = data.path
    previewContent.value = data.content || ''
  } catch (err: unknown) {
    fileError.value = extractApiError(err, '暂无法预览该文件')
  } finally {
    loadingPreview.value = false
  }
}

async function createSchedule() {
  if (!newSched.value.name.trim() || !newSched.value.prompt.trim() || creatingSchedule.value) return
  creatingSchedule.value = true
  scheduleError.value = ''
  try {
    await api.post(`/workspaces/${workspaceId.value}/schedules`, {
      ...newSched.value,
      name: newSched.value.name.trim(),
      cron_expr: newSched.value.cron_expr.trim(),
      prompt: newSched.value.prompt.trim(),
      target_agent_id: newSched.value.target_agent_id || null,
    })
    newSched.value.name = ''
    newSched.value.prompt = ''
    const { data } = await api.get(`/workspaces/${workspaceId.value}/schedules`)
    schedules.value = data.items || []
  } catch (err: unknown) {
    scheduleError.value = extractApiError(err, '创建定时失败，请检查 Cron 表达式格式')
  } finally {
    creatingSchedule.value = false
  }
}

async function removeSchedule(id: string) {
  scheduleError.value = ''
  try {
    await api.delete(`/workspaces/${workspaceId.value}/schedules/${id}`)
    const { data } = await api.get(`/workspaces/${workspaceId.value}/schedules`)
    schedules.value = data.items || []
  } catch (err: unknown) {
    scheduleError.value = extractApiError(err, '删除定时失败')
  }
}

async function openAgentSkills() {
  if (!selectedAgent.value) return
  skillError.value = ''
  skillDialogOpen.value = true
  loadingSkills.value = true
  try {
    const { data } = await api.get('/skills')
    allSkills.value = data.items || []
  } catch (err: unknown) {
    skillError.value = extractApiError(err, '加载共享技能失败')
  } finally {
    loadingSkills.value = false
  }
}

async function syncSharedSkillToSeat(sk: SkillSummary) {
  if (!selectedAgent.value || !sk.device_id) return
  syncingSkillId.value = sk.id
  skillError.value = ''
  try {
    const { data } = await api.post(`/agents/${selectedAgent.value.id}/skills/sync-shared`, {
      source_device_id: sk.device_id,
      slug: sk.slug,
    })
    syncedSkillSlugs.value[`${selectedAgent?.value?.id || ''}:${sk.slug}`] = data.synced_path || 'synced'
  } catch (err: unknown) {
    skillError.value = extractApiError(err, '同步技能失败')
  } finally {
    syncingSkillId.value = ''
  }
}

onMounted(async () => {
  window.addEventListener('keydown', onHexActionKeydown)
  await loadWorkspace()
  await connectSse()

  const spawnId = typeof route.query.spawn === 'string' ? route.query.spawn : ''
  if (spawnId) {
    const landed = agents.value.find((a) => a.id === spawnId)
    if (landed) {
      celebrateWorkerArrival(landed)
    }
    router.replace({ path: route.path, query: {} })
  }
})

onUnmounted(() => {
  window.removeEventListener('keydown', onHexActionKeydown)
  eventSource?.close()
  if (spawnBannerTimer) clearTimeout(spawnBannerTimer)
  if (spawnHighlightTimer) clearTimeout(spawnHighlightTimer)
  if (delegationSweepTimer) clearTimeout(delegationSweepTimer)
  for (const timer of Object.values(passTimers)) clearTimeout(timer)
})
</script>

<template>
  <div class="flex-1 flex flex-col h-[calc(100vh-3rem)] overflow-hidden bg-[#0a0a0b]">
    <!-- Top Workspace Bar -->
    <div class="h-11 border-b border-zinc-800/80 px-3.5 flex items-center justify-between bg-zinc-950 shrink-0">
      <div class="flex items-center gap-2">
        <button
          type="button"
          class="p-1.5 rounded-md text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 transition-colors"
          title="返回蜂巢"
          @click="router.push('/')"
        >
          <ArrowLeft class="w-4 h-4" />
        </button>
        <span class="font-semibold text-sm text-zinc-100 ml-0.5">{{ workspaceName || '工作区' }}</span>
        <span class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ agents.length }} 工蜂
        </span>
        <span
          v-if="corridors.length > 0"
          class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-amber-500/25 text-amber-400/90"
        >
          {{ corridors.length }} 过道
        </span>
      </div>

      <div class="flex items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          class="h-7 px-2.5 text-xs gap-1.5 border-zinc-800 bg-zinc-900/70 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300"
          @click="openTaskDialog"
        >
          <LayoutGrid class="w-3.5 h-3.5 text-amber-400" />
          <span>任务</span>
          <span
            v-if="tasks.length > 0"
            class="text-[10px] font-mono px-1 rounded bg-amber-500/15 text-amber-300"
          >
            {{ openTaskCount }}/{{ tasks.length }}
          </span>
        </Button>

        <Button
          variant="outline"
          size="sm"
          class="h-7 px-2.5 text-xs gap-1.5 border-zinc-800 bg-zinc-900/70 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300"
          @click="openScheduleDialog"
        >
          <Clock class="w-3.5 h-3.5 text-amber-400" />
          <span>定时</span>
          <span
            v-if="schedules.length > 0"
            class="text-[10px] font-mono px-1 rounded bg-amber-500/15 text-amber-300"
          >
            {{ schedules.length }}
          </span>
        </Button>

        <Button size="sm" class="h-7 px-2.5 text-xs gap-1" @click="openCreateAt(pickNextEmptyRoomHex())">
          <Plus class="w-3.5 h-3.5" /> 添加工蜂
        </Button>
      </div>
    </div>

    <!-- Main Body: [Full-Stage 3D Hex Tactical Map] | [Right Collaboration Chat] -->
    <div class="flex-1 flex min-h-0 overflow-hidden">
      <!-- FULL-STAGE 3D HEXAGONAL WORKSPACE -->
      <div class="flex-1 bg-[#0a0a0b] flex flex-col min-w-0 min-h-0 relative overflow-hidden">
        <!-- Division-Style Frameless Translucent Top-Left Blackboard HUD -->
        <button
          type="button"
          title="编辑房间黑板"
          class="absolute top-3.5 left-3.5 z-10 max-w-[260px] sm:max-w-[310px] text-left px-3 py-2 rounded bg-zinc-950/55 hover:bg-zinc-950/85 backdrop-blur-sm transition-colors cursor-pointer group select-none"
          @click="openBlackboardDialog"
        >
          <div class="flex items-center gap-1.5 text-xs">
            <span class="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" />
            <span class="font-medium text-zinc-200 group-hover:text-amber-300 transition-colors">黑板</span>
            <span class="text-[10px] font-mono text-zinc-500">v{{ blackboardVersion }}</span>
            <Pencil class="w-3 h-3 text-zinc-500 group-hover:text-amber-400 ml-auto transition-colors shrink-0" />
          </div>
          <div v-if="blackboardHudLines.length > 0" class="mt-1 space-y-0.5">
            <div
              v-for="(line, idx) in blackboardHudLines"
              :key="idx"
              class="text-[11px] leading-snug text-zinc-400 group-hover:text-zinc-300 truncate font-mono"
            >
              {{ line }}
            </div>
          </div>
          <div v-else class="mt-1 text-[11px] text-zinc-500 group-hover:text-zinc-400">
            点击编辑共享目标
          </div>
        </button>

        <!-- Tactical HUD Arrival Banner -->
        <Transition
          enter-active-class="transition-all duration-300 ease-out"
          enter-from-class="opacity-0 -translate-y-2 scale-95"
          enter-to-class="opacity-100 translate-y-0 scale-100"
          leave-active-class="transition-all duration-200 ease-in"
          leave-from-class="opacity-100 translate-y-0 scale-100"
          leave-to-class="opacity-0 -translate-y-1 scale-95"
        >
          <div
            v-if="spawnBanner"
            class="absolute top-4 left-1/2 -translate-x-1/2 z-20 w-max max-w-[calc(100%-24px)] whitespace-nowrap px-3.5 py-2 rounded bg-zinc-950/92 backdrop-blur-md border border-amber-500/40 shadow-[0_8px_28px_rgba(0,0,0,0.65)] flex items-center gap-3 cursor-pointer"
            @click="spawnBanner = null"
          >
            <ProviderGlyph :provider-id="spawnBanner.providerId" class="w-4 h-4 shrink-0" />
            <div class="min-w-0 text-xs">
              <div class="flex items-center gap-2">
                <span class="text-[10px] font-mono uppercase tracking-wider text-amber-400">工蜂已落位</span>
                <span class="font-semibold text-zinc-100 truncate">{{ spawnBanner.name }}</span>
                <span class="text-[10px] font-mono text-zinc-500">({{ spawnBanner.hexQ }}, {{ spawnBanner.hexR }})</span>
              </div>
              <div v-if="spawnBanner.workingDir" class="text-[11px] font-mono text-zinc-400 truncate max-w-xs">
                {{ spawnBanner.workingDir }}
              </div>
            </div>
          </div>
        </Transition>

        <HexWorkspace3D
          ref="hex3dRef"
          :agents="agents"
          :corridors="corridors"
          :delegations="activeDelegations"
          :selected-agent-id="selectedAgent?.id || null"
          :selected-slot="activeSlotCoord"
          :selected-corridor-id="activeCorridorId"
          @agent-click="
            (a) => {
              selectedAgentId = a.id;
              activeHexAction = null;
              renamingSelected = false
            }
          "
          @empty-click="onEmptyHexClick"
          @empty-dblclick="onEmptyHexDblClick"
          @corridor-click="onCorridorHexClick"
          @blackboard-click="
            () => {
              activeHexAction = null;
              openBlackboardDialog()
            }
          "
        />

        <!-- Division-Style Bottom Tactical Hex Action Bar (Reserves right-28 for Zoom Controls; Zero Drawer Overlap) -->
        <Transition
          enter-active-class="transition-all duration-200 ease-out"
          enter-from-class="opacity-0 translate-y-3"
          enter-to-class="opacity-100 translate-y-0"
          leave-active-class="transition-all duration-150 ease-in"
          leave-from-class="opacity-100 translate-y-0"
          leave-to-class="opacity-0 translate-y-2"
        >
          <div
            v-if="activeHexAction"
            class="absolute bottom-3.5 left-3 right-28 z-20 flex flex-col items-center gap-1.5 pointer-events-none"
          >
            <div
              v-if="hexActionError"
              class="pointer-events-auto px-2.5 py-1 rounded border border-red-500/35 bg-zinc-950/95 text-[11px] text-red-300 shadow-lg"
            >
              {{ hexActionError }}
            </div>
            <div
              class="pointer-events-auto w-max max-w-full overflow-x-auto whitespace-nowrap px-3 py-1.5 rounded bg-zinc-950/92 backdrop-blur-md border border-zinc-800 shadow-[0_12px_32px_rgba(0,0,0,0.72)] flex items-center gap-2 text-xs"
            >
              <template v-if="activeHexAction.kind === 'empty'">
                <div class="flex items-center gap-1.5 pr-2 border-r border-zinc-800 shrink-0">
                  <Hexagon class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  <span class="font-medium text-zinc-200 shrink-0">空工位</span>
                  <span class="text-[11px] font-mono text-zinc-500 shrink-0">({{ activeHexAction.q }}, {{ activeHexAction.r }})</span>
                </div>

                <Button
                  size="sm"
                  class="h-7 px-2.5 text-xs gap-1.5 shrink-0"
                  @click="
                    () => {
                      const c = { q: activeHexAction!.q, r: activeHexAction!.r };
                      activeHexAction = null;
                      openCreateAt(c)
                    }
                  "
                >
                  <Plus class="w-3.5 h-3.5 shrink-0" />
                  <span>添加工蜂</span>
                  <kbd class="text-[10px] font-mono px-1 rounded bg-zinc-950/40">A</kbd>
                </Button>

                <Button
                  variant="outline"
                  size="sm"
                  class="h-7 px-2.5 text-xs gap-1.5 shrink-0 border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20 hover:text-amber-200"
                  :disabled="placingCorridor"
                  @click="placeCorridorAtActiveSlot"
                >
                  <Route class="w-3.5 h-3.5 shrink-0" />
                  <span>{{ placingCorridor ? '铺设中...' : '铺设过道' }}</span>
                  <kbd class="text-[10px] font-mono px-1 rounded bg-zinc-950/60 text-amber-400">C</kbd>
                </Button>
              </template>

              <template v-else>
                <div class="flex items-center gap-1.5 pr-2 border-r border-zinc-800 shrink-0">
                  <Route class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  <template v-if="renamingCorridor">
                    <Input
                      v-model="corridorLabelDraft"
                      placeholder="过道名称（如：研发主干道）"
                      class="h-6 w-36 text-xs px-2 bg-zinc-900 border-amber-500/50 shrink-0"
                      @keydown.enter.prevent="saveCorridorRename"
                      @keydown.esc.prevent="renamingCorridor = false"
                    />
                    <button
                      type="button"
                      class="p-1 rounded text-emerald-400 hover:bg-zinc-800 shrink-0"
                      title="保存"
                      @click="saveCorridorRename"
                    >
                      <Check class="w-3.5 h-3.5" />
                    </button>
                  </template>
                  <template v-else>
                    <span class="font-medium text-amber-300 max-w-36 truncate shrink-0">{{ activeHexAction.corridor.label || '过道节点' }}</span>
                    <span class="text-[11px] font-mono text-zinc-500 shrink-0">({{ activeHexAction.q }}, {{ activeHexAction.r }})</span>
                    <button
                      type="button"
                      title="重命名过道 (R)"
                      class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800 transition-colors shrink-0"
                      @click="startCorridorRename"
                    >
                      <Pencil class="w-3 h-3" />
                    </button>
                  </template>
                </div>

                <Button
                  variant="outline"
                  size="sm"
                  class="h-7 px-2.5 text-xs gap-1 shrink-0"
                  @click="
                    () => {
                      const c = { q: activeHexAction!.q, r: activeHexAction!.r };
                      activeHexAction = null;
                      openCreateAt(c)
                    }
                  "
                >
                  <Plus class="w-3 h-3 text-amber-400 shrink-0" />
                  <span>改建工蜂</span>
                </Button>

                <Button
                  variant="outline"
                  size="sm"
                  class="h-7 px-2 text-xs gap-1 shrink-0 text-red-400 border-zinc-800 hover:bg-red-950/30 hover:text-red-300"
                  @click="removeActiveCorridor"
                >
                  <Trash2 class="w-3 h-3 shrink-0" />
                  <span>移除</span>
                </Button>
              </template>

              <button
                type="button"
                title="关闭 (Esc)"
                class="p-1 rounded text-zinc-500 hover:text-zinc-200 hover:bg-zinc-800 transition-colors shrink-0"
                @click="
                  activeHexAction = null;
                  renamingCorridor = false;
                  hexActionError = ''
                "
              >
                <X class="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </Transition>
      </div>

      <!-- WORKER-BOUND FILE INSPECTOR COLUMN (Flex Sibling: Resizes 3D Stage Cleanly With Zero Overlap) -->
      <aside
        v-if="fileDrawerOpen && selectedAgent"
        class="w-80 sm:w-[340px] xl:w-[390px] shrink-0 border-l border-zinc-800 bg-zinc-950 flex flex-col min-h-0 text-xs"
      >
        <!-- Bound Worker & Device Header -->
        <div class="px-3 py-2.5 border-b border-zinc-800/90 bg-zinc-950 space-y-2 shrink-0">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5 min-w-0">
              <FolderOpen class="w-3.5 h-3.5 text-amber-400 shrink-0" />
              <span class="font-semibold text-zinc-100 truncate">
                {{ selectedAgent.display_name || selectedAgent.slug }}
              </span>
              <span
                v-if="selectedAgentDevice"
                class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 font-mono text-[10px] text-zinc-300 shrink-0"
              >
                <span
                  class="w-1.5 h-1.5 rounded-full"
                  :class="selectedAgentDevice.status === 'online' ? 'bg-emerald-500' : 'bg-zinc-600'"
                />
                <Monitor class="w-2.5 h-2.5 text-zinc-400" />
                {{ selectedAgentDevice.name }}
              </span>
            </div>

            <div class="flex items-center gap-1 shrink-0">
              <button
                type="button"
                title="复制当前目录完整路径"
                class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-900 transition-colors"
                @click="copyCurrentWorkerPath(browsePath)"
              >
                <Check v-if="copiedFilePath" class="w-3.5 h-3.5 text-emerald-400" />
                <Copy v-else class="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                title="刷新目录"
                class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-900 transition-colors"
                @click="loadFiles()"
              >
                <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loadingFiles }" />
              </button>
              <button
                type="button"
                title="关闭文件查看器"
                class="p-1 rounded text-zinc-500 hover:text-zinc-200 hover:bg-zinc-900 transition-colors"
                @click="fileDrawerOpen = false"
              >
                <X class="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <!-- Interactive Working-Directory Breadcrumbs -->
          <div class="flex items-center gap-1 overflow-x-auto font-mono text-[11px] py-0.5">
            <template v-for="(crumb, idx) in workerDirBreadcrumbs" :key="crumb.path">
              <span v-if="idx > 0" class="text-zinc-600 select-none">/</span>
              <button
                type="button"
                class="px-1.5 py-0.5 rounded transition-colors shrink-0"
                :class="
                  idx === workerDirBreadcrumbs.length - 1
                    ? 'bg-amber-500/15 text-amber-300 font-medium'
                    : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900'
                "
                @click="
                  previewPath = '';
                  loadFiles(crumb.path)
                "
              >
                {{ crumb.label }}
              </button>
            </template>
          </div>

          <!-- Filter & Cache Noise Toggle -->
          <div class="flex items-center gap-1.5">
            <Input
              v-model="fileFilterQuery"
              placeholder="筛选当前目录文件名"
              class="h-7 text-xs font-mono bg-zinc-900/80 border-zinc-800 flex-1"
            />
            <button
              type="button"
              class="h-7 px-2 rounded border text-[11px] transition-colors shrink-0 whitespace-nowrap"
              :class="
                hideNoiseFiles
                  ? 'border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200'
                  : 'border-amber-500/40 bg-amber-500/10 text-amber-300'
              "
              @click="hideNoiseFiles = !hideNoiseFiles"
            >
              {{
                hideNoiseFiles
                  ? hiddenNoiseCount > 0
                    ? `已滤缓存 (${hiddenNoiseCount})`
                    : '过滤缓存'
                  : '显示全部'
              }}
            </button>
          </div>
        </div>

        <!-- File List or File Content Preview -->
        <div class="flex-1 overflow-y-auto min-h-0 flex flex-col">
          <div v-if="fileError" class="m-3 p-2.5 rounded border border-red-500/30 bg-red-950/20 text-red-300 text-[11px]">
            {{ fileError }}
          </div>

          <!-- Active File Preview -->
          <div v-if="previewPath" class="flex-1 flex flex-col min-h-0">
            <div class="px-3 py-2 border-b border-zinc-800/80 bg-zinc-900/60 flex items-center justify-between gap-2 shrink-0">
              <button
                type="button"
                class="inline-flex items-center gap-1 text-[11px] text-zinc-400 hover:text-amber-300 shrink-0"
                @click="previewPath = ''"
              >
                <ArrowLeft class="w-3 h-3" />
                返回列表
              </button>
              <span class="font-mono text-[11px] text-amber-300 truncate">
                {{ relativeToWorkerRoot(previewPath) }}
              </span>
              <button
                type="button"
                class="px-2 py-0.5 rounded border border-amber-500/40 bg-amber-500/10 hover:bg-amber-500/20 text-amber-300 text-[11px] shrink-0"
                @click="insertFileRefIntoChat(previewPath, false)"
              >
                引用到对话
              </button>
            </div>
            <pre class="flex-1 overflow-auto p-3 text-[11px] leading-relaxed font-mono whitespace-pre-wrap break-words text-zinc-200 bg-zinc-950">{{ previewContent }}</pre>
          </div>

          <!-- Directory Entries -->
          <template v-else>
            <div v-if="loadingFiles || loadingPreview" class="p-6 text-center text-zinc-500">
              读取目录中...
            </div>
            <div
              v-else-if="visibleFileEntries.length === 0"
              class="p-6 text-center text-zinc-500 space-y-2"
            >
              <div>{{ fileFilterQuery.trim() ? '无匹配文件' : '当前目录为空' }}</div>
              <button
                v-if="hideNoiseFiles && hiddenNoiseCount > 0"
                type="button"
                class="text-[11px] text-amber-400 hover:text-amber-300"
                @click="hideNoiseFiles = false"
              >
                显示已过滤的 {{ hiddenNoiseCount }} 个隐藏或缓存项
              </button>
            </div>
            <div v-else class="divide-y divide-zinc-800/50">
              <button
                v-if="parentBrowsePath"
                type="button"
                class="w-full text-left px-3 py-1.5 hover:bg-zinc-900/80 flex items-center gap-2 font-mono text-[11px] text-zinc-400"
                @click="loadFiles(parentBrowsePath)"
              >
                <ArrowUp class="w-3.5 h-3.5 text-zinc-500 shrink-0" />
                <span>上级目录</span>
              </button>

              <div
                v-for="entry in visibleFileEntries"
                :key="entry.path"
                class="group px-3 py-1.5 hover:bg-zinc-900/75 flex items-center justify-between gap-2"
              >
                <button
                  type="button"
                  class="flex-1 min-w-0 text-left flex items-center gap-2 font-mono text-[11px]"
                  @click="openEntry(entry)"
                >
                  <Folder v-if="entry.is_dir" class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  <FileText v-else class="w-3.5 h-3.5 text-zinc-500 shrink-0" />
                  <span
                    class="truncate"
                    :class="entry.is_dir ? 'text-zinc-100 font-medium' : 'text-zinc-300'"
                  >
                    {{ entry.is_dir ? `${entry.name}/` : entry.name }}
                  </span>
                </button>

                <div class="flex items-center gap-1.5 shrink-0">
                  <span v-if="!entry.is_dir" class="text-[10px] font-mono text-zinc-500">
                    {{ formatFileSize(entry.size) }}
                  </span>
                  <button
                    type="button"
                    title="将相对路径插入右侧对话框"
                    class="opacity-0 group-hover:opacity-100 focus:opacity-100 px-1.5 py-0.5 rounded border border-zinc-700 bg-zinc-900 hover:border-amber-500/50 text-[10px] text-zinc-300 hover:text-amber-300 transition-all"
                    @click.stop="insertFileRefIntoChat(entry.path, entry.is_dir)"
                  >
                    引用
                  </button>
                </div>
              </div>
            </div>
          </template>
        </div>
      </aside>

      <!-- RIGHT DEDICATED GROUP CHAT PANEL -->
      <section
        class="w-96 lg:w-[440px] xl:w-[500px] shrink-0 border-l border-zinc-800/80 flex flex-col min-h-0 bg-zinc-950/85"
      >
        <div class="h-10 px-3.5 border-b border-zinc-800/80 flex items-center justify-between shrink-0 bg-zinc-950">
          <div class="flex items-center gap-2">
            <MessageSquare class="w-3.5 h-3.5 text-amber-400" />
            <span class="text-xs font-semibold text-zinc-100">对话</span>
            <span class="text-[10px] font-mono text-zinc-500">{{ messages.length }}</span>
          </div>
        </div>

        <!-- Selected Session Strip -->
        <div
          v-if="selectedAgent"
          class="px-3.5 py-2.5 border-b space-y-1.5 text-xs shrink-0 transition-all duration-500"
          :class="
            recentlySpawnedId === selectedAgent.id
              ? 'border-amber-500/60 bg-amber-500/10'
              : 'border-zinc-800/80 bg-zinc-900/60'
          "
        >
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5 min-w-0">
              <Hexagon class="w-3.5 h-3.5 text-amber-400 shrink-0" />
              <div v-if="renamingSelected" class="inline-flex items-center gap-1 min-w-[160px]">
                <Input
                  v-model="renameSelectedDraft"
                  class="h-6 text-xs px-2 bg-zinc-950 border-amber-500/50"
                  placeholder="工蜂名称"
                  @keydown.enter.prevent="saveSelectedRename"
                  @keydown.esc.prevent="renamingSelected = false"
                />
                <button
                  type="button"
                  class="p-0.5 rounded text-emerald-400 hover:bg-zinc-800"
                  :disabled="savingSelectedRename"
                  @click="saveSelectedRename"
                >
                  <Check class="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  class="p-0.5 rounded text-zinc-400 hover:bg-zinc-800"
                  @click="renamingSelected = false"
                >
                  <X class="w-3.5 h-3.5" />
                </button>
              </div>
              <template v-else>
                <span class="font-semibold text-zinc-100 truncate">{{ selectedAgent.display_name || selectedAgent.slug }}</span>
                <button
                  type="button"
                  title="重命名工蜂"
                  class="p-0.5 rounded text-zinc-500 hover:text-amber-400 transition-colors shrink-0"
                  @click="startRenameSelected"
                >
                  <Pencil class="w-3 h-3" />
                </button>
              </template>
              <Badge :variant="selectedAgent.device_online ? 'default' : 'outline'" class="text-[10px] h-4.5 shrink-0">
                {{ selectedAgent.runtime_state === 'passed' ? '已阅跳过' : selectedAgent.runtime_state }}
              </Badge>
            </div>

            <div class="flex items-center gap-1 shrink-0">
              <button
                v-if="selectedAgent.working_dir && selectedAgent.device_id"
                type="button"
                title="查看该工蜂工作目录文件"
                class="px-1.5 py-0.5 rounded border transition-colors flex items-center gap-1 text-[11px]"
                :class="
                  fileDrawerOpen
                    ? 'border-amber-500/60 bg-amber-500/15 text-amber-300'
                    : 'border-zinc-700 bg-zinc-900 hover:border-amber-500/50 text-zinc-300 hover:text-amber-300'
                "
                @click="toggleWorkerFiles"
              >
                <FolderOpen class="w-3 h-3" />
                文件
              </button>
              <button
                type="button"
                title="换绑或重开 Session"
                class="px-1.5 py-0.5 rounded border border-zinc-700 bg-zinc-900 hover:border-amber-500/50 text-zinc-300 hover:text-amber-300 transition-colors flex items-center gap-1 text-[11px]"
                @click="openRebindDialog"
              >
                <ArrowLeftRight class="w-3 h-3" />
                换绑
              </button>
              <button
                type="button"
                title="技能装配"
                class="px-1.5 py-0.5 rounded border border-zinc-700 bg-zinc-900 hover:border-zinc-600 text-zinc-300 transition-colors flex items-center gap-1 text-[11px]"
                @click="openAgentSkills"
              >
                <BookOpen class="w-3 h-3" />
                技能
              </button>
              <Button
                v-if="selectedAgent.runtime_state === 'thinking' || selectedAgent.runtime_state === 'tool_running'"
                variant="destructive"
                size="sm"
                class="h-6 px-2 text-[11px] gap-1"
                @click="cancelTurn(selectedAgent.id)"
              >
                <Square class="w-2.5 h-2.5" /> 停止
              </Button>
              <button
                type="button"
                title="卸载工位"
                class="p-1 rounded text-zinc-500 hover:text-red-400 transition-colors"
                @click="removeAgent(selectedAgent.id)"
              >
                <Trash2 class="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                title="关闭状态条"
                class="p-1 rounded text-zinc-500 hover:text-zinc-200 transition-colors"
                @click="selectedAgentId = null"
              >
                <X class="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <!-- Native Session Identity, Bound Device + Working Dir & One-Click Copy Resume -->
          <div class="flex items-center justify-between gap-2 text-[11px] font-mono text-zinc-400">
            <div class="flex items-center gap-1.5 min-w-0">
              <span class="inline-flex items-center gap-1.5 px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-zinc-300 shrink-0">
                <ProviderGlyph :provider-id="selectedAgent.provider_id" class="w-3.5 h-3.5 shrink-0" />
                {{ selectedAgent.provider_id }}
              </span>
              <span v-if="selectedAgent.external_session_id" class="text-zinc-300 shrink-0">
                #{{ selectedAgent.external_session_id.slice(0, 8) }}
              </span>
              <span v-else class="text-zinc-500 shrink-0">待激活</span>
              <button
                v-if="selectedAgent.working_dir"
                type="button"
                :title="`${selectedAgentDevice ? selectedAgentDevice.name + ': ' : ''}${selectedAgent.working_dir}`"
                class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-zinc-800/90 bg-zinc-950/70 hover:border-amber-500/40 text-zinc-400 hover:text-amber-300 transition-colors min-w-0"
                @click="toggleWorkerFiles"
              >
                <Folder class="w-3 h-3 text-amber-400/80 shrink-0" />
                <span v-if="selectedAgentDevice" class="text-zinc-500 truncate max-w-28">{{ selectedAgentDevice.name }}:</span>
                <span class="truncate text-zinc-300">{{ formatCompactPath(selectedAgent.working_dir, 2) }}</span>
              </button>
            </div>

            <button
              v-if="selectedAgent.external_session_id"
              type="button"
              :title="`复制本机续接命令: ${resolveResumeCommand(selectedAgent)}`"
              class="shrink-0 px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 hover:border-amber-500/40 text-zinc-400 hover:text-amber-300 transition-colors flex items-center gap-1"
              @click="copyResumeCommand"
            >
              <Check v-if="copiedResumeId" class="w-3 h-3 text-emerald-400" />
              <Copy v-else class="w-3 h-3" />
              <span>{{ copiedResumeId ? '已复制' : '续接命令' }}</span>
            </button>
          </div>
        </div>

        <!-- Unified Room Chat Stream -->
        <div ref="chatScrollRef" class="flex-1 overflow-y-auto p-3.5 space-y-2.5">
          <div
            v-if="messages.length === 0 && Object.keys(streamingBuffers).length === 0"
            class="h-full flex items-center justify-center p-4"
          >
            <div
              v-if="selectedAgent"
              class="w-full max-w-sm rounded-lg border border-zinc-800/90 bg-zinc-900/45 p-4 space-y-3"
            >
              <div class="flex items-center gap-2.5">
                <div class="w-8 h-8 rounded-md bg-zinc-950 border border-zinc-800 flex items-center justify-center shrink-0">
                  <ProviderGlyph :provider-id="selectedAgent.provider_id" class="w-4 h-4" />
                </div>
                <div class="min-w-0">
                  <div class="text-xs font-semibold text-zinc-100 truncate">
                    {{ selectedAgent.display_name || selectedAgent.slug }} 已就绪
                  </div>
                  <div class="text-[11px] font-mono text-zinc-500 truncate">
                    {{ selectedAgent.working_dir || selectedAgent.provider_id }}
                  </div>
                </div>
              </div>

              <div class="space-y-1.5">
                <button
                  v-for="qPrompt in quickStarterPrompts"
                  :key="qPrompt"
                  type="button"
                  class="w-full text-left px-2.5 py-1.5 rounded border border-zinc-800 bg-zinc-950/70 hover:border-amber-500/45 hover:bg-amber-500/10 hover:text-amber-200 text-zinc-300 text-xs transition-colors flex items-center justify-between gap-2"
                  @click="sendQuickPromptToAgent(selectedAgent, qPrompt)"
                >
                  <span class="truncate">{{ qPrompt }}</span>
                  <Send class="w-3 h-3 text-amber-400 shrink-0" />
                </button>
              </div>
            </div>
            <span v-else class="text-xs text-zinc-500">
              点击中央六边形工位选择或添加工蜂开始协作
            </span>
          </div>

          <div
            v-for="m in messages"
            :key="m.id"
            class="rounded-md border p-3 text-sm space-y-1.5"
            :class="
              m.sender_type === 'human' || m.sender_type === 'user'
                ? 'border-amber-500/25 bg-amber-500/5'
                : 'border-zinc-800/90 bg-zinc-900/70'
            "
          >
            <div class="flex items-center justify-between gap-2 text-xs text-zinc-500">
              <div class="flex items-center gap-1.5 min-w-0">
                <span class="font-medium text-zinc-200 truncate">{{ m.sender_name }}</span>
                <span
                  v-if="m.meta?.source === 'terminal_sync'"
                  class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-950 border border-amber-500/30 text-amber-300 shrink-0"
                >
                  <Terminal class="w-2.5 h-2.5" />
                  终端同步
                </span>
              </div>
              <span v-if="m.meta?.provider_id" class="inline-flex items-center gap-1.5 font-mono text-[11px] shrink-0">
                <ProviderGlyph :provider-id="m.meta.provider_id" class="w-3.5 h-3.5 shrink-0" />
                {{ m.meta.provider_id }}
              </span>
            </div>
            <details
              v-if="m.meta?.thoughts"
              class="text-xs text-zinc-400 bg-zinc-950/70 rounded p-2 border border-zinc-800/70"
            >
              <summary class="cursor-pointer select-none">思考过程</summary>
              <pre class="whitespace-pre-wrap mt-1.5 font-mono text-[11px]">{{ m.meta.thoughts }}</pre>
            </details>
            <div class="whitespace-pre-wrap leading-relaxed text-zinc-100">{{ m.content }}</div>
          </div>

          <div
            v-for="(buf, aid) in streamingBuffers"
            :key="aid"
            class="rounded-md border border-amber-500/40 p-3 text-sm space-y-1 bg-amber-500/5"
          >
            <div class="text-xs text-amber-400 font-medium flex items-center gap-1.5">
              <span class="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
              {{ agents.find((a) => a.id === aid)?.display_name || agents.find((a) => a.id === aid)?.slug || '工蜂' }}
            </div>
            <div v-if="buf.thoughts" class="whitespace-pre-wrap text-xs text-zinc-400 font-mono">
              {{ buf.thoughts }}
            </div>
            <div class="whitespace-pre-wrap text-zinc-100">{{ buf.text }}</div>
          </div>
        </div>

        <!-- Quick Launch Strip for Newly Stationed Unactivated Worker in Active Rooms -->
        <div
          v-if="messages.length > 0 && selectedAgent && !selectedAgent.external_session_id && selectedAgent.runtime_state === 'idle'"
          class="border-t border-amber-500/25 bg-amber-500/5 px-3 py-2 space-y-1.5 shrink-0"
        >
          <div class="flex items-center justify-between text-[11px]">
            <span class="font-medium text-amber-300 flex items-center gap-1.5">
              <ProviderGlyph :provider-id="selectedAgent.provider_id" class="w-3.5 h-3.5" />
              {{ selectedAgent.display_name || selectedAgent.slug }} 待首条指令激活
            </span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="qPrompt in quickStarterPrompts"
              :key="qPrompt"
              type="button"
              class="text-[11px] px-2 py-1 rounded border border-zinc-800 bg-zinc-950/90 hover:border-amber-500/50 hover:text-amber-200 text-zinc-300 transition-colors"
              @click="sendQuickPromptToAgent(selectedAgent, qPrompt)"
            >
              {{ qPrompt }}
            </button>
          </div>
        </div>

        <!-- Chat Composer -->
        <div class="border-t border-zinc-800/80 p-3 space-y-2 shrink-0 bg-zinc-950">
          <div v-if="agents.length" class="flex flex-wrap gap-1">
            <button
              v-for="a in agents"
              :key="a.id"
              type="button"
              class="text-[11px] px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300 transition-colors"
              @click="insertMention(a.display_name || a.slug)"
            >
              @{{ a.display_name || a.slug }}
            </button>
          </div>
          <form class="flex gap-2" @submit.prevent="sendMessage">
            <Input
              v-model="chatInput"
              placeholder="发消息由相关工蜂自主响应，或 @工蜂名称 定向调用"
              class="h-8 text-xs"
            />
            <Button type="submit" size="sm" class="h-8 px-3 text-xs gap-1 shrink-0">
              <Send class="w-3.5 h-3.5" /> 发送
            </Button>
          </form>
        </div>
      </section>
    </div>

    <!-- Mount Session Dialog (Zero Device Selection) -->
    <Dialog v-model:open="addDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>添加工蜂 ({{ newAgent.hex_q }}, {{ newAgent.hex_r }})</DialogTitle>
        </DialogHeader>

        <div class="grid gap-3 py-1 text-xs">
          <!-- Mount Mode Switch -->
          <div class="grid grid-cols-2 gap-1.5 p-0.5 rounded-md bg-zinc-900 border border-zinc-800">
            <button
              type="button"
              class="py-1.5 rounded text-xs font-medium transition-colors"
              :class="
                mountMode === 'existing'
                  ? 'bg-amber-500 text-zinc-950'
                  : 'text-zinc-400 hover:text-zinc-200'
              "
              @click="mountMode = 'existing'"
            >
              挂载已分享 Session
            </button>
            <button
              type="button"
              class="py-1.5 rounded text-xs font-medium transition-colors"
              :class="
                mountMode === 'new'
                  ? 'bg-amber-500 text-zinc-950'
                  : 'text-zinc-400 hover:text-zinc-200'
              "
              @click="
                mountMode = 'new';
                syncNewModeTargetDevice()
              "
            >
              新建空 Session
            </button>
          </div>

          <!-- Primary Worker Bee Name + Live Pinyin DNS-Safe Slug with Random Suffix -->
          <div class="space-y-1">
            <Label class="text-xs">工蜂名称</Label>
            <Input
              v-model="newAgent.display_name"
              placeholder="支持中文或英文，例如：你好 / 前端重构 / Payment API"
              class="h-8 text-xs"
            />
          </div>

          <div class="space-y-1">
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                <Label class="text-xs">工蜂标识 (Slug)</Label>
                <span
                  v-if="newAgentSlugBase && !newAgentSlugManual"
                  class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
                >
                  自动生成
                </span>
              </div>
              <button
                v-if="newAgentSlugManual"
                type="button"
                class="text-[11px] text-amber-400 hover:text-amber-300"
                @click="resetNewAgentAutoSlug"
              >
                恢复自动生成
              </button>
            </div>
            <div class="flex items-center">
              <Input
                v-model="newAgentSlugBase"
                placeholder="ni-hao"
                class="h-8 font-mono text-xs rounded-r-none flex-1"
                :class="
                  (newAgentSlugBase && !newAgentSlugValid) || newAgentSlugConflict
                    ? 'border-destructive'
                    : newAgentSlugBase && newAgentSlugValid
                      ? 'border-emerald-500/50'
                      : ''
                "
                @input="newAgentSlugManual = true"
              />
              <span class="h-8 px-2.5 flex items-center gap-1.5 rounded-r-md border border-l-0 border-zinc-800 bg-zinc-900 font-mono text-xs text-zinc-400 select-none whitespace-nowrap shrink-0">
                -{{ newAgentSlugSuffix }}
                <Check
                  v-if="newAgentSlugBase && newAgentSlugValid && !newAgentSlugConflict"
                  class="w-3.5 h-3.5 text-emerald-400"
                />
              </span>
            </div>
            <p v-if="newAgentSlugBase && !newAgentSlugValid" class="text-[11px] text-destructive">
              仅允许小写字母、数字和连字符 (-)，且需以字母或数字开头结尾
            </p>
            <p v-else-if="newAgentSlugConflict" class="text-[11px] text-destructive">
              当前楼层已存在相同标识，请修改前缀
            </p>
          </div>

          <!-- Mode A: Aggregated Shared Sessions Pool (No Device Dropdown) -->
          <template v-if="mountMode === 'existing'">
            <div class="space-y-1.5">
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-1 flex-wrap">
                  <button
                    type="button"
                    class="px-2 py-0.5 rounded text-[11px] border transition-colors"
                    :class="
                      mountProviderFilter === ''
                        ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
                        : 'border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200'
                    "
                    @click="mountProviderFilter = ''"
                  >
                    全部
                  </button>
                  <button
                    v-for="p in aggregatedProviders"
                    :key="p.provider_id"
                    type="button"
                    class="px-2 py-0.5 rounded text-[11px] border transition-colors"
                    :class="
                      mountProviderFilter === p.provider_id
                        ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
                        : 'border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200'
                    "
                    @click="mountProviderFilter = p.provider_id"
                  >
                    <span class="inline-flex items-center gap-1.5">
                      <ProviderGlyph :provider-id="p.provider_id" class="w-3 h-3 shrink-0" />
                      {{ p.display_name }}
                    </span>
                  </button>
                </div>

                <button
                  type="button"
                  class="text-[11px] text-zinc-400 hover:text-amber-400 flex items-center gap-1 shrink-0"
                  @click="refreshMountSessions"
                >
                  <RefreshCw class="w-3 h-3" :class="{ 'animate-spin': loadingSessions }" />
                  刷新
                </button>
              </div>

              <div
                v-if="loadingSessions"
                class="border border-zinc-800 rounded-md p-4 text-center text-zinc-500"
              >
                正在获取分享会话...
              </div>
              <div
                v-else-if="filteredMountSessions.length === 0"
                class="border border-dashed border-zinc-800 rounded-md p-3 text-center text-zinc-500"
              >
                暂无已分享会话，可切换至「新建空 Session」或手填 Session ID
              </div>
              <div
                v-else
                class="max-h-48 overflow-y-auto border border-zinc-800 rounded-md divide-y divide-zinc-800/70 bg-zinc-950/60"
              >
                <button
                  v-for="item in filteredMountSessions"
                  :key="`${item.device_id}:${item.provider_id}:${item.external_session_id}`"
                  type="button"
                  class="w-full text-left px-2.5 py-2 transition-colors space-y-0.5"
                  :class="
                    newAgent.external_session_id === item.external_session_id
                      ? 'bg-amber-500/15 text-zinc-100'
                      : 'hover:bg-zinc-900 text-zinc-300'
                  "
                  @click="pickDiscoveredSession(item)"
                >
                  <div class="flex items-center justify-between gap-2">
                    <div class="flex items-center gap-1.5 min-w-0">
                      <span class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-200 shrink-0">
                        <ProviderGlyph :provider-id="item.provider_id" class="w-3 h-3 shrink-0" />
                        {{ item.provider_id }}
                      </span>
                      <span
                        v-if="item.device_name"
                        class="text-[10px] font-mono px-1 rounded bg-zinc-900 border border-zinc-800 text-zinc-400 shrink-0"
                      >
                        {{ item.device_name }}
                      </span>
                      <span class="font-medium truncate">{{ item.name || item.title }}</span>
                    </div>
                    <span class="text-[10px] font-mono text-zinc-500 shrink-0">
                      {{ formatSessionTime(item.updated_at) }}
                    </span>
                  </div>
                  <div class="flex items-center justify-between gap-2 text-[10px] font-mono text-zinc-500">
                    <span class="truncate">{{ item.working_dir }}</span>
                    <span class="text-amber-400/80 shrink-0">#{{ item.external_session_id.slice(0, 8) }}</span>
                  </div>
                </button>
              </div>
            </div>

            <div class="grid grid-cols-2 gap-2.5">
              <div class="space-y-1">
                <Label class="text-xs">Session ID</Label>
                <Input
                  v-model="newAgent.external_session_id"
                  placeholder="点选上方会话或手填 ID"
                  class="h-8 font-mono text-xs"
                />
              </div>
              <div class="space-y-1">
                <Label class="text-xs">工蜂工作目录</Label>
                <Input
                  v-model="newAgent.working_dir"
                  placeholder="/Users/you/workspace/my-worker"
                  class="h-8 font-mono text-xs"
                />
              </div>
            </div>
          </template>

          <!-- Mode B: New Session on Specified Device + Specified Agent (Icon Status Indicators) -->
          <template v-else>
            <div class="grid grid-cols-2 gap-2.5">
              <div class="space-y-1">
                <Label class="text-xs">目标设备</Label>
                <Select v-model="newAgent.device_id" @update:model-value="onNewDeviceSelectChange">
                  <SelectTrigger size="sm" class="w-full h-8 text-xs bg-zinc-900 border-zinc-800 px-2.5">
                    <div v-if="selectedNewDevice" class="flex items-center gap-2 min-w-0">
                      <span
                        class="w-2 h-2 rounded-full shrink-0"
                        :class="
                          selectedNewDevice.status === 'online'
                            ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]'
                            : 'bg-zinc-600'
                        "
                        :title="selectedNewDevice.status === 'online' ? '在线' : '离线'"
                      />
                      <Monitor class="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                      <span class="truncate font-mono text-zinc-100">{{ selectedNewDevice.name }}</span>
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
                <Select v-model="newAgent.provider_id">
                  <SelectTrigger size="sm" class="w-full h-8 text-xs bg-zinc-900 border-zinc-800 px-2.5">
                    <div v-if="selectedNewProvider" class="flex items-center gap-2 min-w-0">
                      <span
                        class="w-2 h-2 rounded-full shrink-0"
                        :class="
                          selectedNewProvider.available
                            ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]'
                            : 'bg-zinc-600'
                        "
                        :title="selectedNewProvider.available ? '就绪' : '待机'"
                      />
                      <ProviderGlyph
                        :provider-id="selectedNewProvider.provider_id"
                        class="w-4 h-4 shrink-0"
                        :class="!selectedNewProvider.available ? 'opacity-40 grayscale' : ''"
                      />
                      <span class="truncate text-zinc-100">{{ selectedNewProvider.display_name }}</span>
                    </div>
                    <div v-else class="flex items-center gap-2 min-w-0">
                      <ProviderGlyph :provider-id="newAgent.provider_id" class="w-4 h-4 shrink-0" />
                      <span class="truncate text-zinc-100">{{ newAgent.provider_id }}</span>
                    </div>
                  </SelectTrigger>
                  <SelectContent class="bg-zinc-950 border-zinc-800">
                    <SelectItem
                      v-for="p in selectedNewDeviceProviders"
                      :key="p.provider_id"
                      :value="p.provider_id"
                      :disabled="!p.available"
                      class="text-xs"
                    >
                      <span class="inline-flex items-center gap-2">
                        <span
                          class="w-2 h-2 rounded-full shrink-0"
                          :class="
                            p.available
                              ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]'
                              : 'bg-zinc-600'
                          "
                        />
                        <ProviderGlyph
                          :provider-id="p.provider_id"
                          class="w-4 h-4 shrink-0"
                          :class="!p.available ? 'opacity-40 grayscale' : ''"
                        />
                        <span>{{ p.display_name }}</span>
                      </span>
                    </SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div class="space-y-1.5">
              <div class="flex items-center justify-between">
                <Label class="text-xs">工蜂工作目录</Label>
                <label class="inline-flex items-center gap-2 cursor-pointer select-none">
                  <span class="text-[11px] text-zinc-300">按名称自动建目录</span>
                  <Switch v-model="newAutoCreateDir" />
                </label>
              </div>

              <template v-if="newAutoCreateDir">
                <div class="h-8 px-2.5 rounded-md border border-zinc-800 bg-zinc-900/70 flex items-center gap-2 font-mono text-xs overflow-hidden">
                  <FolderPlus class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  <span class="truncate text-zinc-400">
                    {{ (newAutoBaseRoot || candidateAllowedRoots[0] || '').replace(/\/+$/, '') }}/<span
                      :class="safeNewAutoFolderSegment ? 'text-amber-300 font-medium' : 'text-zinc-500'"
                    >{{ safeNewAutoFolderSegment || `slug-${newAgentSlugSuffix}` }}</span>
                  </span>
                </div>

                <div v-if="candidateAllowedRoots.length > 1" class="flex flex-wrap gap-1 pt-0.5">
                  <button
                    v-for="root in candidateAllowedRoots"
                    :key="root"
                    type="button"
                    class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded border transition-colors"
                    :class="
                      newAutoBaseRoot === root
                        ? 'bg-amber-500/15 border-amber-500/40 text-amber-300'
                        : 'bg-zinc-900 border-zinc-800 text-zinc-400 hover:text-zinc-200'
                    "
                    @click="newAutoBaseRoot = root"
                  >
                    <Folder class="w-2.5 h-2.5" />
                    {{ root }}
                  </button>
                </div>
              </template>

              <template v-else>
                <div class="flex items-center gap-1.5">
                  <Input
                    v-model="newAgent.working_dir"
                    placeholder="/Users/you/workspace/existing-project"
                    class="h-8 font-mono text-xs flex-1"
                    @blur="onWorkingDirInput"
                  />
                  <Button
                    v-if="newAgent.device_id"
                    type="button"
                    variant="outline"
                    size="sm"
                    class="h-8 px-2.5 text-xs gap-1 shrink-0"
                    @click="newDirBrowserOpen ? (newDirBrowserOpen = false) : browseNewAgentDir()"
                  >
                    <FolderOpen class="w-3.5 h-3.5 text-amber-400" />
                    {{ newDirBrowserOpen ? '收起' : '选择目录' }}
                  </Button>
                  <Button
                    v-if="newAgent.device_id"
                    type="button"
                    variant="outline"
                    size="sm"
                    class="h-8 px-2 text-xs shrink-0"
                    title="手动新建目录"
                    @click="newAgentFolderOpen = !newAgentFolderOpen"
                  >
                    <FolderPlus class="w-3.5 h-3.5" />
                  </Button>
                </div>

                <div
                  v-if="newAgentFolderOpen"
                  class="flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-900/60 p-1.5"
                >
                  <Input
                    v-model="newAgentFolderName"
                    placeholder="输入新目录名"
                    class="h-7 font-mono text-xs bg-zinc-950"
                    @keydown.enter.prevent="createNewAgentWorkerDir"
                  />
                  <Button
                    type="button"
                    size="sm"
                    class="h-7 px-2.5 text-xs shrink-0"
                    :disabled="creatingNewAgentFolder || !newAgentFolderName.trim()"
                    @click="createNewAgentWorkerDir"
                  >
                    {{ creatingNewAgentFolder ? '创建中' : '创建并选用' }}
                  </Button>
                </div>
                <div v-if="visibleNewRootShortcuts.length" class="flex flex-wrap gap-1 pt-0.5">
                  <button
                    v-for="root in visibleNewRootShortcuts"
                    :key="root"
                    type="button"
                    class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-amber-300"
                    @click="
                      newAgent.working_dir = root;
                      onWorkingDirInput();
                      if (newDirBrowserOpen) browseNewAgentDir(root)
                    "
                  >
                    <Folder class="w-2.5 h-2.5 text-zinc-500" />
                    {{ root }}
                  </button>
                </div>

                <div
                  v-if="newDirBrowserOpen"
                  class="rounded-md border border-zinc-800 bg-zinc-950/80 divide-y divide-zinc-800/70 max-h-36 overflow-y-auto"
                >
                  <div class="px-2.5 py-1.5 flex items-center justify-between text-[11px] font-mono text-zinc-400 bg-zinc-900/50">
                    <span class="truncate">{{ newBrowsedPath }}</span>
                    <button
                      v-if="canBrowseNewParentDir"
                      type="button"
                      class="text-amber-400 hover:text-amber-300 inline-flex items-center gap-0.5 shrink-0 ml-2"
                      @click="browseNewParentDir"
                    >
                      <ArrowUp class="w-3 h-3" />
                      上级
                    </button>
                  </div>

                  <div v-if="loadingNewDirs" class="p-2.5 text-center text-zinc-500">正在读取目录...</div>
                  <div v-else-if="newBrowsedDirs.length === 0" class="p-2.5 text-center text-zinc-500">
                    当前目录下无子文件夹（已选中当前目录）
                  </div>
                  <button
                    v-for="d in newBrowsedDirs"
                    :key="d.path"
                    type="button"
                    class="w-full text-left px-2.5 py-1.5 hover:bg-zinc-900 flex items-center gap-2 font-mono text-[11px] text-zinc-300"
                    @click="browseNewAgentDir(d.path)"
                  >
                    <Folder class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                    <span class="truncate">{{ d.name }}</span>
                  </button>
                </div>
              </template>
            </div>
          </template>

          <!-- Optional Folded Supplement -->
          <div>
            <button
              type="button"
              class="text-[11px] text-zinc-500 hover:text-zinc-300 flex items-center gap-1"
              @click="showAdvancedPrompt = !showAdvancedPrompt"
            >
              <ChevronDown v-if="showAdvancedPrompt" class="w-3 h-3" />
              <ChevronRight v-else class="w-3 h-3" />
              附加房间约束（可选）
            </button>
            <div v-if="showAdvancedPrompt" class="mt-2">
              <Textarea
                v-model="newAgent.system_prompt"
                rows="2"
                placeholder="仅在需为该 Session 附加额外房间指令时填写"
                class="text-xs"
              />
            </div>
          </div>
        </div>

        <DialogFooter>
          <Button
            size="sm"
            :disabled="
              creatingSeat ||
              !newAgent.display_name.trim() ||
              !newAgentSlugValid ||
              newAgentSlugConflict ||
              (mountMode === 'existing' && !newAgent.external_session_id.trim()) ||
              (mountMode === 'new' && !newAutoCreateDir && !newAgent.working_dir.trim())
            "
            @click="submitNewAgent"
          >
            {{ creatingSeat ? '正在落位...' : '派驻上座' }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Rebind / Reset Native Session Dialog -->
    <Dialog v-model:open="rebindDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>切换绑定 Session ({{ selectedAgent?.display_name || selectedAgent?.slug }})</DialogTitle>
        </DialogHeader>

        <div class="space-y-3 py-1 text-xs">
          <div
            v-if="loadingRebindSessions"
            class="border border-zinc-800 rounded-md p-4 text-center text-zinc-500"
          >
            扫描本机会话中...
          </div>
          <div
            v-else-if="rebindSessions.length > 0"
            class="max-h-48 overflow-y-auto border border-zinc-800 rounded-md divide-y divide-zinc-800/70 bg-zinc-950/60"
          >
            <button
              v-for="item in rebindSessions"
              :key="item.external_session_id"
              type="button"
              class="w-full text-left px-2.5 py-2 transition-colors space-y-0.5"
              :class="
                rebindExternalId === item.external_session_id
                  ? 'bg-amber-500/15 text-zinc-100'
                  : 'hover:bg-zinc-900 text-zinc-300'
              "
              @click="selectRebindCandidate(item)"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="font-medium truncate">{{ item.title }}</span>
                <span class="text-[10px] font-mono text-zinc-500 shrink-0">
                  {{ formatSessionTime(item.updated_at) }}
                </span>
              </div>
              <div class="flex items-center justify-between gap-2 text-[10px] font-mono text-zinc-500">
                <span class="truncate">{{ item.working_dir }}</span>
                <span class="text-amber-400/80 shrink-0">#{{ item.external_session_id.slice(0, 8) }}</span>
              </div>
            </button>
          </div>

          <div class="grid grid-cols-2 gap-2.5">
            <div class="space-y-1">
              <Label class="text-xs">目标 Session ID</Label>
              <Input v-model="rebindExternalId" placeholder="粘贴或选择 Session ID" class="h-8 font-mono text-xs" />
            </div>
            <div class="space-y-1">
              <Label class="text-xs">工蜂工作目录</Label>
              <Input v-model="rebindWorkingDir" class="h-8 font-mono text-xs" />
            </div>
          </div>
        </div>

        <DialogFooter class="flex items-center justify-between sm:justify-between gap-2">
          <Button variant="outline" size="sm" class="gap-1.5 text-xs" @click="resetToCleanSession">
            <RotateCcw class="w-3.5 h-3.5" />
            重开干净 Session
          </Button>
          <Button size="sm" class="text-xs" @click="submitRebindSession">
            确认绑定
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Agent Skills Dialog (Sync Bridge-Shared Skills to Seat Working Dir) -->
    <Dialog v-model:open="skillDialogOpen">
      <DialogContent class="sm:max-w-md max-h-[80vh] flex flex-col">
        <DialogHeader>
          <DialogTitle>同步共享技能 (@{{ selectedAgent?.slug }})</DialogTitle>
        </DialogHeader>
        <div class="flex-1 overflow-y-auto space-y-2 py-1">
          <div
            v-if="skillError"
            class="rounded border border-red-500/35 bg-red-950/25 px-2.5 py-1.5 text-[11px] text-red-300"
          >
            {{ skillError }}
          </div>
          <div v-if="loadingSkills && allSkills.length === 0" class="text-xs text-zinc-500 text-center py-6">
            加载共享技能中...
          </div>
          <div v-else-if="allSkills.length === 0" class="text-xs text-zinc-500 text-center py-6">
            暂无在线 Bridge 共享技能
          </div>
          <div
            v-for="sk in allSkills"
            :key="sk.id"
            class="flex items-center justify-between gap-2 border border-zinc-800 rounded-md p-2.5 text-xs bg-zinc-900/50"
          >
            <div class="min-w-0">
              <div class="font-medium text-zinc-100 truncate">{{ sk.name }}</div>
              <div class="text-[11px] text-zinc-500 font-mono truncate">
                {{ sk.slug }}
                <span v-if="sk.device_name" class="text-zinc-600 ml-1">({{ sk.device_name }})</span>
              </div>
            </div>
            <Button
              size="sm"
              class="h-7 text-xs shrink-0"
              :disabled="syncingSkillId === sk.id || !selectedAgent?.working_dir"
              :variant="syncedSkillSlugs[`${selectedAgent?.id}:${sk.slug}`] ? 'secondary' : 'default'"
              @click="syncSharedSkillToSeat(sk)"
            >
              {{
                syncingSkillId === sk.id
                  ? '同步中...'
                  : syncedSkillSlugs[`${selectedAgent?.id}:${sk.slug}`]
                    ? '已同步'
                    : '同步到目录'
              }}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>

    <!-- Blackboard Editor Dialog -->
    <Dialog v-model:open="blackboardDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle class="flex items-center gap-2 text-sm">
            <FileText class="w-4 h-4 text-amber-400" />
            <span>黑板</span>
            <span class="text-xs font-mono font-normal text-zinc-500">v{{ blackboardVersion }}</span>
          </DialogTitle>
        </DialogHeader>
        <div class="py-1 space-y-2">
          <div
            v-if="blackboardError"
            class="rounded border border-red-500/35 bg-red-950/25 px-2.5 py-1.5 text-[11px] text-red-300"
          >
            {{ blackboardError }}
          </div>
          <Textarea
            v-model="blackboardDraft"
            rows="10"
            placeholder="# 当前协作目标"
            class="font-mono text-xs bg-zinc-900/70 border-zinc-800 min-h-[200px]"
            @input="blackboardError = ''"
            @keydown.meta.enter.prevent="saveBlackboard"
            @keydown.ctrl.enter.prevent="saveBlackboard"
          />
        </div>
        <DialogFooter>
          <Button variant="outline" size="sm" class="text-xs" @click="blackboardDialogOpen = false">
            取消
          </Button>
          <Button size="sm" class="text-xs gap-1.5" :disabled="savingBb" @click="saveBlackboard">
            <Save class="w-3.5 h-3.5" />
            {{ savingBb ? '保存中...' : '保存' }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Room Tasks Dialog -->
    <Dialog v-model:open="taskDialogOpen">
      <DialogContent class="sm:max-w-lg max-h-[82vh] flex flex-col">
        <DialogHeader>
          <DialogTitle class="flex items-center gap-2 text-sm">
            <LayoutGrid class="w-4 h-4 text-amber-400" />
            <span>任务</span>
            <span v-if="tasks.length > 0" class="text-xs font-mono font-normal text-zinc-500">
              {{ openTaskCount }} 进行 / 共 {{ tasks.length }}
            </span>
          </DialogTitle>
        </DialogHeader>

        <form class="flex items-center gap-2 pt-1 shrink-0" @submit.prevent="createTask">
          <Input
            v-model="newTaskTitle"
            placeholder="新增任务标题"
            class="h-8 text-xs flex-1"
            @input="taskError = ''"
          />
          <select
            v-model="newTaskAssignee"
            class="h-8 w-32 rounded-md border border-zinc-800 bg-zinc-900 px-2 text-xs text-zinc-200 shrink-0"
          >
            <option value="">未指派</option>
            <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.display_name || a.slug }}</option>
          </select>
          <Button
            type="submit"
            size="sm"
            class="h-8 px-3 text-xs shrink-0"
            :disabled="creatingTask || !newTaskTitle.trim()"
          >
            {{ creatingTask ? '添加中' : '添加' }}
          </Button>
        </form>

        <div
          v-if="taskError"
          class="rounded border border-red-500/35 bg-red-950/25 px-2.5 py-1.5 text-[11px] text-red-300 shrink-0"
        >
          {{ taskError }}
        </div>

        <div class="flex-1 overflow-y-auto space-y-2 py-2 min-h-[120px]">
          <div v-if="tasks.length === 0" class="text-xs text-zinc-500 text-center py-8">
            暂无任务
          </div>
          <div
            v-for="tk in tasks"
            :key="tk.id"
            class="border border-zinc-800 rounded-md p-2.5 text-xs space-y-2 bg-zinc-900/40"
          >
            <div class="flex items-start justify-between gap-2">
              <span
                class="font-medium leading-snug"
                :class="tk.status === 'done' ? 'text-zinc-500 line-through' : 'text-zinc-100'"
              >
                {{ tk.title }}
              </span>
              <button
                type="button"
                title="删除任务"
                class="p-1 rounded text-zinc-500 hover:text-red-400 transition-colors shrink-0"
                @click="removeTask(tk.id)"
              >
                <Trash2 class="w-3.5 h-3.5" />
              </button>
            </div>
            <div class="flex items-center justify-between gap-2">
              <span class="text-[11px] font-mono text-zinc-400 truncate">
                {{
                  tk.assignee_agent_id
                    ? `@${agents.find((a) => a.id === tk.assignee_agent_id)?.display_name || agents.find((a) => a.id === tk.assignee_agent_id)?.slug || '-'}`
                    : '未指派'
                }}
              </span>
              <div class="flex items-center gap-1.5 shrink-0">
                <select
                  :value="tk.status"
                  class="h-6 rounded border border-zinc-800 bg-zinc-950 px-1.5 text-[11px] text-zinc-300"
                  @change="setTaskStatus(tk.id, ($event.target as HTMLSelectElement).value)"
                >
                  <option value="todo">待办</option>
                  <option value="in_progress">进行中</option>
                  <option value="review">待审</option>
                  <option value="done">已完成</option>
                </select>
                <Button
                  variant="outline"
                  size="sm"
                  class="h-6 px-2 text-[11px] gap-1"
                  @click="dispatchTask(tk.id)"
                >
                  <Play class="w-2.5 h-2.5 text-amber-400" />
                  派发
                </Button>
              </div>
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>

    <!-- Room Schedules Dialog -->
    <Dialog v-model:open="scheduleDialogOpen">
      <DialogContent class="sm:max-w-lg max-h-[82vh] flex flex-col">
        <DialogHeader>
          <DialogTitle class="flex items-center gap-2 text-sm">
            <Clock class="w-4 h-4 text-amber-400" />
            <span>定时</span>
          </DialogTitle>
        </DialogHeader>

        <form class="space-y-2 rounded-md border border-zinc-800 bg-zinc-900/50 p-2.5 text-xs shrink-0" @submit.prevent="createSchedule">
          <div class="grid grid-cols-2 gap-2">
            <Input
              v-model="newSched.name"
              placeholder="定时名称"
              class="h-8 text-xs"
              @input="scheduleError = ''"
            />
            <Input
              v-model="newSched.cron_expr"
              placeholder="0 9 * * *"
              class="h-8 text-xs font-mono"
              @input="scheduleError = ''"
            />
          </div>
          <div class="flex items-center gap-1.5 flex-wrap">
            <button
              v-for="preset in cronPresets"
              :key="preset.expr"
              type="button"
              class="text-[11px] px-2 py-0.5 rounded border transition-colors"
              :class="
                newSched.cron_expr === preset.expr
                  ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
                  : 'border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
              "
              @click="
                newSched.cron_expr = preset.expr;
                scheduleError = ''
              "
            >
              {{ preset.label }}
            </button>
          </div>
          <Input
            v-model="newSched.prompt"
            placeholder="触发时发送的指令内容"
            class="h-8 text-xs"
            @input="scheduleError = ''"
          />
          <div class="flex items-center gap-2">
            <select
              v-model="newSched.target_agent_id"
              class="flex-1 h-8 rounded-md border border-zinc-800 bg-zinc-950 px-2 text-xs text-zinc-200"
            >
              <option value="">房间自动路由</option>
              <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.display_name || a.slug }}</option>
            </select>
            <Button
              type="submit"
              size="sm"
              class="h-8 px-3 text-xs shrink-0"
              :disabled="creatingSchedule || !newSched.name.trim() || !newSched.prompt.trim()"
            >
              {{ creatingSchedule ? '添加中' : '添加' }}
            </Button>
          </div>
          <div
            v-if="scheduleError"
            class="rounded border border-red-500/35 bg-red-950/25 px-2.5 py-1.5 text-[11px] text-red-300"
          >
            {{ scheduleError }}
          </div>
        </form>

        <div class="flex-1 overflow-y-auto space-y-2 py-2 min-h-[100px]">
          <div v-if="schedules.length === 0" class="text-xs text-zinc-500 text-center py-6">
            暂无定时
          </div>
          <div
            v-for="s in schedules"
            :key="s.id"
            class="border border-zinc-800 rounded-md p-2.5 text-xs flex items-start justify-between gap-2 bg-zinc-900/40"
          >
            <div class="space-y-1 min-w-0">
              <div class="flex items-center gap-2">
                <span class="font-medium text-zinc-100 truncate">{{ s.name }}</span>
                <span class="font-mono text-[10px] px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-amber-400 shrink-0">
                  {{ s.cron_expr }}
                </span>
              </div>
              <div class="text-[11px] text-zinc-400 truncate">{{ s.prompt }}</div>
            </div>
            <button
              type="button"
              title="删除定时"
              class="p-1 rounded text-zinc-500 hover:text-red-400 transition-colors shrink-0"
              @click="removeSchedule(s.id)"
            >
              <Trash2 class="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  </div>
</template>
