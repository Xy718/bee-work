<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  ArrowDown,
  ArrowLeft,
  ArrowLeftRight,
  ArrowRight,
  ArrowUp,
  AtSign,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  FileCode2,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  GitBranch,
  GripVertical,
  Hexagon,
  ListTodo,
  Loader2,
  MessageSquare,
  Monitor,
  Paperclip,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Route,
  Shield,
  SlidersHorizontal,
  Square,
  Target,
  Terminal,
  Trash2,
  Wrench,
  X,
} from 'lucide-vue-next'
import { api, extractApiError, getStoredToken } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import BlackboardCommandDialog, {
  type BlackboardFullState,
  type BlackboardObjectiveItem,
  type BlackboardRuleItem,
  type BlackboardTaskItem,
} from '@/components/BlackboardCommandDialog.vue'
import OfficeRulesDialog from '@/components/OfficeRulesDialog.vue'
import ChatMarkdown from '@/components/ChatMarkdown.vue'
import HexWorkspace3D, {
  type WorkspaceAgentItem,
  type WorkspaceCorridorItem,
  type WorkspaceCorridorPulse,
} from '@/components/hex3d/HexWorkspace3D.vue'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import { spiralLayout } from '@/composables/useHexLayout'
import { formatCompactPath } from '@/lib/path'
import { shortSessionId } from '@/lib/utils'
import { generateSafeSuffix, isValidDnsLabel, toDnsSlug } from '@/lib/slug'
import { computeWorkspaceTopology } from '@/lib/topology'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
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
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip'

interface ToolCallEntry {
  name?: string
  data?: Record<string, unknown>
  input?: Record<string, unknown>
  command?: string
  tool?: string
}

interface TaskProposalPayload {
  id: string
  title: string
  summary?: string
  instruction?: string
  proposer_type?: 'agent' | 'human'
  proposer_agent_id?: string | null
  proposer_slug?: string
  proposer_name?: string
  assignee_agent_id?: string
  assignee_slug?: string
  assignee_name?: string
  objective_id?: string | null
  confirm_mode?: 'human' | 'agent' | 'any_agent'
  confirm_agent_id?: string | null
  confirm_agent_slug?: string
  confirm_agent_name?: string
  rule_conflict?: boolean
  forced_human_confirm?: boolean
  state: 'pending' | 'executing' | 'done' | 'blocked' | 'rejected'
  decided_by_type?: string
  decided_by_name?: string
  decided_by_slug?: string
  decision_note?: string
  error_note?: string
  decided_at?: string
  linked_task_id?: string
}

interface ChatMessage {
  id: string
  sender_type: string
  sender_id: string | null
  sender_name: string
  content: string
  mentions?: string[]
  causation_id?: string | null
  meta?: {
    card_type?: 'task_proposal'
    proposal?: TaskProposalPayload
    source?: string
    terminal_role?: string
    execution_mode?: 'trunk' | 'shadow_fork'
    routing_mode?: 'trunk' | 'roundtable'
    turn_source?: string
    fork_tier?: string
    round_id?: string
    peer_origin_slug?: string
    contract_summary?: string
    thoughts?: string
    tool_calls?: ToolCallEntry[]
    provider_id?: string
    driver_id?: string
    model?: string
    external_session_id?: string
    usage?: {
      prompt_tokens?: number
      completion_tokens?: number
      cached_tokens?: number
    }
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

interface GitChangedFile {
  status: string
  path: string
}

interface WorkerGitStatus {
  is_git: boolean
  branch: string
  repo_root: string
  changed_count: number
  files: GitChangedFile[]
}

interface PendingAttachment {
  id: string
  name: string
  path: string
  relPath: string
  size: number
  previewUrl?: string
}

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const workspaceId = computed(() => String(route.params.id))

const loadingWorkspace = ref(true)
const workspaceName = ref('')
const agents = ref<WorkspaceAgentItem[]>([])
const messages = ref<ChatMessage[]>([])
const devices = ref<DeviceOption[]>([])
const selectedAgentId = ref<string | null>(null)
const chatInput = ref('')
const composerDockRef = ref<HTMLElement | null>(null)
const composerTextareaRef = ref<HTMLTextAreaElement | null>(null)
const composerPermMenuOpen = ref(false)
const attachmentInputRef = ref<HTMLInputElement | null>(null)
const pendingAttachments = ref<PendingAttachment[]>([])
const uploadingAttachment = ref(false)
const composerError = ref('')
interface StreamingBufferEntry {
  text: string
  targetText: string
  thoughts: string
  tools: Array<{ name: string; detail: string }>
  model?: string
  executionMode?: string
  streamDone?: boolean
  collapsing?: boolean
  pendingFinalMessage?: ChatMessage | null
}

type RoundParticipantStage = 'queued' | 'thinking' | 'replying' | 'replied' | 'passed' | 'error'

interface RoundParticipantState {
  agentId: string
  slug: string
  displayName: string
  providerId: string
  stage: RoundParticipantStage
  thoughtPreview: string
  toolPreview: string
}

const chatScrollRef = ref<HTMLElement | null>(null)
const streamingBuffers = ref<Record<string, StreamingBufferEntry>>({})
const copiedResumeId = ref(false)
const trunkQueueCounts = ref<Record<string, number>>({})
const activeCorridorPulses = ref<Array<WorkspaceCorridorPulse & { expiresAt: number }>>([])
let corridorPulseSweepTimer: ReturnType<typeof setTimeout> | null = null

// Task Proposal Card inline decision UI state
const decidingProposalId = ref('')
const rejectingProposalId = ref('')
const rejectReasonDraft = ref('')

// @ keyboard autocomplete & worker /skill autocomplete state
interface WorkerAvailableSkill {
  slug: string
  name: string
  description: string
  scopes: string[]
  location_scope: string
  is_builtin?: boolean
  is_worker_local?: boolean
}

const mentionOpen = ref(false)
const mentionQuery = ref('')
const mentionAnchorStart = ref(-1)
const mentionAnchorEnd = ref(-1)
const mentionHighlightIdx = ref(0)

const workerSkillsCache = ref<Record<string, WorkerAvailableSkill[]>>({})
const loadingWorkerSkillsId = ref('')
const skillMenuOpen = ref(false)
const skillMenuManual = ref(false)
const skillQuery = ref('')
const skillAnchorStart = ref(-1)
const skillAnchorEnd = ref(-1)
const skillHighlightIdx = ref(0)

const mentionCandidates = computed(() => {
  if (!mentionOpen.value) return []
  const q = mentionQuery.value.trim().toLowerCase()
  return agents.value.filter((a) => {
    if (!q) return true
    return (
      (a.display_name || '').toLowerCase().includes(q) ||
      a.slug.toLowerCase().includes(q)
    )
  })
})

const permissionOptions = computed(() => [
  { value: 'plan', label: t('permission.plan'), desc: t('permission.planDesc') },
  { value: 'acceptEdits', label: t('permission.acceptEdits'), desc: t('permission.acceptEditsDesc') },
  { value: 'bypassPermissions', label: t('permission.bypassPermissions'), desc: t('permission.bypassPermissionsDesc') },
  { value: 'default', label: t('permission.default'), desc: t('permission.defaultDesc') },
])

const createPermissionOptions = computed(() => permissionOptions.value.slice(0, 3))

function formatAgentRuntimeState(state: string): string {
  if (state === 'passed') return t('workspace.statePassed')
  if (state === 'thinking') return t('workspace.stateThinking')
  if (state === 'tool_running') return t('workspace.stateToolRunning')
  if (state === 'replying') return t('workspace.stateReplying')
  if (state === 'idle') return t('common.idle')
  if (state === 'offline') return t('common.offline')
  if (state === 'error') return t('common.error')
  return state
}

function summarizeToolCall(raw: ToolCallEntry | Record<string, unknown>): { name: string; detail: string } {
  const rec = raw as Record<string, unknown>
  const inner = (rec.data && typeof rec.data === 'object' ? rec.data : rec) as Record<string, unknown>
  const input = (inner.input && typeof inner.input === 'object' ? inner.input : {}) as Record<string, unknown>
  const name = String(rec.name || inner.name || inner.tool || 'tool').trim()
  const rawDetail = String(
    input.file_path ||
      input.path ||
      input.command ||
      input.pattern ||
      input.query ||
      inner.command ||
      '',
  ).trim()
  const compact = rawDetail.replace(/\s+/g, ' ')
  const detail = compact.length > 44 ? `${compact.slice(0, 44)}...` : compact
  return { name, detail }
}

const selectedAgent = computed(
  () => agents.value.find((a) => a.id === selectedAgentId.value) ?? null,
)

const selectedAgentDevice = computed(() => {
  if (!selectedAgent.value?.device_id) return null
  return devices.value.find((d) => d.id === selectedAgent.value?.device_id) ?? null
})

const hasMultipleWorkspaceDevices = computed(
  () => new Set(agents.value.map((a) => a.device_id).filter(Boolean)).size > 1,
)

// On-demand dialogs (zero permanent left sidebar)
const blackboardDialogOpen = ref(false)
const officeRulesDialogOpen = ref(false)
const scheduleDialogOpen = ref(false)

// Blackboard state (Office Rules + version snapshots) & Multi-Objective Progress
const blackboardState = ref<BlackboardFullState>({
  content: '',
  version: 1,
  updated_by: 'system',
  updated_at: null,
  rules: [],
  guardrails: [],
  decisions: [],
  history: [],
})

const enabledOfficeRuleCount = computed(
  () => (blackboardState.value.rules || []).filter((r) => r.enabled !== false).length,
)

const objectives = ref<BlackboardObjectiveItem[]>([])
const tasks = ref<BlackboardTaskItem[]>([])

const totalBlockedCount = computed(
  () => tasks.value.filter((tk) => tk.status === 'blocked').length,
)

const completedObjectiveCount = computed(
  () => objectives.value.filter((o) => o.status === 'done').length,
)

const hudObjectiveRows = computed(() => {
  const activeObjs = objectives.value.filter((o) => o.status !== 'done')
  const validObjIds = new Set(objectives.value.map((o) => o.id))
  const byObj = new Map<string, BlackboardTaskItem[]>()
  const orphans: BlackboardTaskItem[] = []

  for (const tk of tasks.value) {
    if (tk.objective_id && validObjIds.has(tk.objective_id)) {
      const arr = byObj.get(tk.objective_id) || []
      arr.push(tk)
      byObj.set(tk.objective_id, arr)
    } else if (tk.status !== 'done') {
      orphans.push(tk)
    }
  }

  const enriched = activeObjs.map((o) => {
    const child = byObj.get(o.id) || []
    const blockedCount = child.filter((c) => c.status === 'blocked').length
    const activeCount = child.filter((c) => c.status === 'in_progress').length
    const doneCount = child.filter((c) => c.status === 'done').length
    return {
      id: o.id,
      title: o.title,
      blockedCount,
      activeCount,
      doneCount,
      totalCount: child.length,
    }
  })

  if (orphans.length > 0) {
    if (activeObjs.length === 0) {
      for (const c of orphans) {
        enriched.push({
          id: c.id,
          title: c.title,
          blockedCount: c.status === 'blocked' ? 1 : 0,
          activeCount: c.status === 'in_progress' ? 1 : 0,
          doneCount: 0,
          totalCount: 0,
        })
      }
    } else {
      enriched.push({
        id: '__unclassified__',
        title: t('workspace.bbUnclassifiedGroup'),
        blockedCount: orphans.filter((c) => c.status === 'blocked').length,
        activeCount: orphans.filter((c) => c.status === 'in_progress').length,
        doneCount: 0,
        totalCount: orphans.length,
      })
    }
  }

  enriched.sort((a, b) => {
    if ((b.blockedCount > 0) !== (a.blockedCount > 0)) return b.blockedCount > 0 ? 1 : -1
    if ((b.activeCount > 0) !== (a.activeCount > 0)) return b.activeCount > 0 ? 1 : -1
    return 0
  })

  return enriched
})

const hudVisibleObjectives = computed(() => hudObjectiveRows.value.slice(0, 3))
const hudOverflowObjectiveCount = computed(() => Math.max(0, hudObjectiveRows.value.length - 3))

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
const inspectorTab = ref<'tasks' | 'files' | 'changes'>('tasks')
const drawerTaskError = ref('')
const dispatchingDrawerTaskId = ref('')
const updatingDrawerTaskId = ref('')
const resolvingDrawerTaskId = ref('')
const drawerBlockerDrafts = ref<Record<string, string>>({})
const showCompletedDrawerTasks = ref(false)
const loadingDrawerTasks = ref(false)
const fileEntries = ref<FileEntry[]>([])
const fileFilterQuery = ref('')
const hideNoiseFiles = ref(true)
const previewContent = ref('')
const previewPath = ref('')
const previewIsBinary = ref(false)
const previewSize = ref(0)
const loadingPreview = ref(false)
const copiedFilePath = ref(false)
const fileError = ref('')
const loadingFiles = ref(false)

// Worker Git Status & Unified Diff state
const workerGitStatus = ref<WorkerGitStatus | null>(null)
const loadingGitStatus = ref(false)
const selectedDiffFile = ref('')
const gitDiffText = ref('')
const gitDiffTruncated = ref(false)
const loadingGitDiff = ref(false)
const gitError = ref('')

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
const cronPresets = computed(() => [
  { label: t('workspace.cronDaily9'), expr: '0 9 * * *' },
  { label: t('workspace.cronWeekdays930'), expr: '30 9 * * 1-5' },
  { label: t('workspace.cronHourly'), expr: '0 * * * *' },
])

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
  permission_mode: 'acceptEdits',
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
const roundtableOrder = ref<string[]>([])
const roundtableOrderOpen = ref(false)
const draggingOrderAgentId = ref<string | null>(null)
const dragOverOrderAgentId = ref<string | null>(null)
const savingRoundtableOrder = ref(false)
const roundtableStatus = ref<{
  phase: 'idle' | 'evaluating' | 'fallback'
  count: number
  fallbackAgentId: string
}>({
  phase: 'idle',
  count: 0,
  fallbackAgentId: '',
})

const activeRound = ref<{
  roundId: string
  phase: 'idle' | 'active' | 'fallback' | 'completed'
  serverDone: boolean
  optimistic: boolean
  participants: RoundParticipantState[]
}>({
  roundId: '',
  phase: 'idle',
  serverDone: false,
  optimistic: false,
  participants: [],
})

let streamPacerTimer: ReturnType<typeof setTimeout> | null = null
let roundCompleteTimer: ReturnType<typeof setTimeout> | null = null
const MAX_VISIBLE_THINKING_CAPSULES = 4
const thinkingOverflowOpen = ref(false)

function toggleThinkingOverflow() {
  thinkingOverflowOpen.value = !thinkingOverflowOpen.value
  if (thinkingOverflowOpen.value) {
    scrollChatToBottom()
  }
}

function isSpeakingStreamingEntry(buf: StreamingBufferEntry): boolean {
  return Boolean(buf.targetText.length > 0 || buf.tools.length > 0 || buf.pendingFinalMessage)
}

const chatHeaderLiveCounts = computed(() => {
  let thinking = 0
  let replying = 0
  const roundActive =
    activeRound.value.phase !== 'idle' && activeRound.value.phase !== 'completed'
  const activeParticipantMap = new Map(
    roundActive ? activeRound.value.participants.map((p) => [p.agentId, p.stage]) : [],
  )
  const countedIds = new Set<string>()

  for (const ag of agents.value) {
    countedIds.add(ag.id)
    if (!ag.device_online || ag.runtime_state === 'offline') continue
    const buf = streamingBuffers.value[ag.id]
    const liveBuf = buf && !buf.collapsing ? buf : null
    const partStage = activeParticipantMap.get(ag.id)

    const isReplying =
      Boolean(liveBuf && (liveBuf.targetText.length > 0 || liveBuf.tools.length > 0)) ||
      ag.runtime_state === 'replying' ||
      ag.runtime_state === 'tool_running' ||
      partStage === 'replying'

    if (isReplying) {
      replying += 1
      continue
    }

    const isThinking =
      Boolean(liveBuf) ||
      ag.runtime_state === 'thinking' ||
      partStage === 'thinking' ||
      partStage === 'queued'

    if (isThinking) {
      thinking += 1
    }
  }

  for (const [aid, stage] of activeParticipantMap.entries()) {
    if (countedIds.has(aid)) continue
    const buf = streamingBuffers.value[aid]
    const liveBuf = buf && !buf.collapsing ? buf : null
    if (
      (liveBuf && (liveBuf.targetText.length > 0 || liveBuf.tools.length > 0)) ||
      stage === 'replying'
    ) {
      replying += 1
    } else if (liveBuf || stage === 'thinking' || stage === 'queued') {
      thinking += 1
    }
  }

  return { thinking, replying }
})

function resolveAgentByRef(
  id?: string | null,
  slug?: string | null,
  name?: string | null,
): WorkspaceAgentItem | null {
  if (id) {
    const byId = agents.value.find((a) => a.id === id)
    if (byId) return byId
  }
  const cleanSlug = (slug || '').trim().toLowerCase()
  if (cleanSlug) {
    const bySlug = agents.value.find((a) => a.slug.toLowerCase() === cleanSlug)
    if (bySlug) return bySlug
  }
  const cleanName = (name || '').trim()
  if (cleanName) {
    const byName = agents.value.find(
      (a) => a.display_name === cleanName || a.slug === cleanName,
    )
    if (byName) return byName
  }
  return null
}

function resolveMessageAgent(m: ChatMessage): WorkspaceAgentItem | null {
  if (m.sender_type === 'human' || m.sender_type === 'user') return null
  return resolveAgentByRef(m.sender_id, null, m.sender_name)
}

function resolveStreamingAgentLabel(agentId: string): string {
  const ag = agents.value.find((a) => a.id === agentId)
  if (ag) return ag.display_name || ag.slug || t('sessions.title')
  const part = activeRound.value.participants.find((p) => p.agentId === agentId)
  return part?.displayName || part?.slug || t('sessions.title')
}

function resolveStreamingAgentProvider(agentId: string): string {
  const ag = agents.value.find((a) => a.id === agentId)
  if (ag?.provider_id) return ag.provider_id
  const part = activeRound.value.participants.find((p) => p.agentId === agentId)
  return part?.providerId || ''
}

function selectWorkspaceAgent(agent: WorkspaceAgentItem | null | undefined) {
  if (!agent) return
  selectedAgentId.value = agent.id
  activeHexAction.value = null
  renamingSelected.value = false
}

function resolveMessageProviderId(m: ChatMessage): string {
  if (m.meta?.provider_id) return String(m.meta.provider_id)
  const matched = resolveMessageAgent(m)
  if (matched?.provider_id) return matched.provider_id
  return ''
}

const orderedWorkspaceAgents = computed<WorkspaceAgentItem[]>(() => {
  if (agents.value.length <= 1) return agents.value
  const rank = new Map<string, number>()
  roundtableOrder.value.forEach((id, idx) => rank.set(id, idx))
  // 未出现在已存顺位中的新加入工蜂保持排在最后
  return [...agents.value].sort((a, b) => {
    const ra = rank.has(a.id) ? rank.get(a.id)! : Number.MAX_SAFE_INTEGER
    const rb = rank.has(b.id) ? rank.get(b.id)! : Number.MAX_SAFE_INTEGER
    return ra - rb
  })
})

const orderedStreamingEntries = computed<Array<{ agentId: string; buf: StreamingBufferEntry }>>(() => {
  const rank = new Map<string, number>()
  orderedWorkspaceAgents.value.forEach((a, idx) => rank.set(a.id, idx))
  activeRound.value.participants.forEach((p, idx) => {
    if (!rank.has(p.agentId)) rank.set(p.agentId, orderedWorkspaceAgents.value.length + idx)
  })
  return Object.entries(streamingBuffers.value)
    .filter(([, buf]) => !buf.collapsing)
    .map(([agentId, buf]) => ({ agentId, buf }))
    .sort((a, b) => {
      const ra = rank.has(a.agentId) ? rank.get(a.agentId)! : Number.MAX_SAFE_INTEGER
      const rb = rank.has(b.agentId) ? rank.get(b.agentId)! : Number.MAX_SAFE_INTEGER
      return ra - rb
    })
})

const speakingStreamingEntries = computed(() =>
  orderedStreamingEntries.value.filter((entry) => isSpeakingStreamingEntry(entry.buf)),
)

const thinkingCapsuleEntries = computed(() =>
  orderedStreamingEntries.value.filter((entry) => !isSpeakingStreamingEntry(entry.buf)),
)

const visibleThinkingCapsules = computed(() =>
  thinkingCapsuleEntries.value.slice(0, MAX_VISIBLE_THINKING_CAPSULES),
)

const overflowThinkingCapsules = computed(() =>
  thinkingCapsuleEntries.value.slice(MAX_VISIBLE_THINKING_CAPSULES),
)

watch(
  () => overflowThinkingCapsules.value.length,
  (len) => {
    if (len === 0) {
      thinkingOverflowOpen.value = false
    }
  },
)

const workspaceTopology = computed(() => computeWorkspaceTopology(agents.value, corridors.value))
const seatedRoundtableAgents = computed(() =>
  orderedWorkspaceAgents.value.filter((a) => workspaceTopology.value.blackboardAgentIds.has(a.id)),
)
const firstOnlineSeatedAgentId = computed<string>(() => {
  const first = seatedRoundtableAgents.value.find(
    (a) => a.device_online !== false && a.runtime_state !== 'offline',
  )
  return first?.id || ''
})
const selectedAgentInRoundtable = computed(() =>
  selectedAgent.value ? workspaceTopology.value.blackboardAgentIds.has(selectedAgent.value.id) : false,
)
const selectedAgentPeerCount = computed(() =>
  selectedAgent.value ? (workspaceTopology.value.peerIdsByAgent[selectedAgent.value.id] || []).length : 0,
)
const selectedAgentQueueCount = computed(() =>
  selectedAgent.value ? trunkQueueCounts.value[selectedAgent.value.id] || 0 : 0,
)

const composerTargetedAgents = computed(() => {
  const txt = chatInput.value.trim()
  if (!txt) return []
  const lower = txt.toLowerCase()
  return agents.value.filter((a) => {
    const slugHit = a.slug && new RegExp(`(^|\\s)@${a.slug.toLowerCase()}(\\b|\\s|$)`).test(lower)
    const nameClean = (a.display_name || '').trim().toLowerCase()
    const nameHit = nameClean && lower.includes(`@${nameClean}`)
    return Boolean(slugHit || nameHit)
  })
})

const defaultObjectiveLeadWorker = computed<WorkspaceAgentItem | null>(() => {
  const onlineSeated = seatedRoundtableAgents.value.filter(
    (a) => a.device_online !== false && a.runtime_state !== 'offline',
  )
  const pool =
    onlineSeated.length > 0
      ? onlineSeated
      : seatedRoundtableAgents.value.length > 0
        ? seatedRoundtableAgents.value
        : orderedWorkspaceAgents.value
  return pool[0] || null
})

async function persistRoundtableOrder(nextIds: string[]) {
  const prevIds = [...roundtableOrder.value]
  roundtableOrder.value = nextIds
  savingRoundtableOrder.value = true
  composerError.value = ''
  try {
    const { data } = await api.put(`/workspaces/${workspaceId.value}/roundtable-order`, {
      agent_ids: nextIds,
    })
    if (Array.isArray(data?.roundtable_order)) {
      roundtableOrder.value = data.roundtable_order
    }
  } catch (err: unknown) {
    roundtableOrder.value = prevIds
    composerError.value = extractApiError(err, t('workspace.updateRoundtableOrderFailed'))
  } finally {
    savingRoundtableOrder.value = false
  }
}

async function moveRoundtableAgent(agentId: string, delta: -1 | 1) {
  const list = orderedWorkspaceAgents.value.map((a) => a.id)
  const idx = list.indexOf(agentId)
  const targetIdx = idx + delta
  if (idx < 0 || targetIdx < 0 || targetIdx >= list.length) return
  const swapped = [...list]
  const [picked] = swapped.splice(idx, 1)
  if (!picked) return
  swapped.splice(targetIdx, 0, picked)
  await persistRoundtableOrder(swapped)
}

function onOrderRowDragStart(e: DragEvent, agentId: string) {
  draggingOrderAgentId.value = agentId
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', agentId)
  }
}

function onOrderRowDragEnd() {
  draggingOrderAgentId.value = null
  dragOverOrderAgentId.value = null
}

async function onOrderRowDrop(e: DragEvent, targetAgentId: string) {
  e.preventDefault()
  const srcId = draggingOrderAgentId.value || e.dataTransfer?.getData('text/plain') || ''
  draggingOrderAgentId.value = null
  dragOverOrderAgentId.value = null
  if (!srcId || srcId === targetAgentId) return

  const list = orderedWorkspaceAgents.value.map((a) => a.id)
  const fromIdx = list.indexOf(srcId)
  const toIdx = list.indexOf(targetAgentId)
  if (fromIdx < 0 || toIdx < 0) return
  const next = [...list]
  const [moved] = next.splice(fromIdx, 1)
  if (!moved) return
  next.splice(toIdx, 0, moved)
  await persistRoundtableOrder(next)
}

const composerSkillWorker = computed<WorkspaceAgentItem | null>(() => {
  return composerTargetedAgents.value[0] || defaultObjectiveLeadWorker.value
})

const activeWorkerSkills = computed<WorkerAvailableSkill[]>(() => {
  const w = composerSkillWorker.value
  if (!w) return []
  return workerSkillsCache.value[w.id] || []
})

function displaySkillName(sk: WorkerAvailableSkill): string {
  if (sk.slug === 'bee-objective') return t('workspace.objectiveSkillName')
  return sk.name || sk.slug
}

function displaySkillDesc(sk: WorkerAvailableSkill): string {
  if (sk.slug === 'bee-objective') return t('workspace.objectiveSkillDesc')
  return sk.description || ''
}

const skillCandidates = computed<WorkerAvailableSkill[]>(() => {
  if (!skillMenuOpen.value) return []
  const q = skillQuery.value.trim().toLowerCase()
  return activeWorkerSkills.value.filter((sk) => {
    if (!q) return true
    return (
      sk.slug.toLowerCase().includes(q) ||
      displaySkillName(sk).toLowerCase().includes(q) ||
      displaySkillDesc(sk).toLowerCase().includes(q)
    )
  })
})

async function ensureWorkerSkillsLoaded(agentId: string) {
  if (!agentId || workerSkillsCache.value[agentId]) return
  loadingWorkerSkillsId.value = agentId
  try {
    const { data } = await api.get(`/agents/${agentId}/available-skills`)
    workerSkillsCache.value = {
      ...workerSkillsCache.value,
      [agentId]: data.items || [],
    }
  } catch {
    workerSkillsCache.value = {
      ...workerSkillsCache.value,
      [agentId]: [
        {
          slug: 'bee-objective',
          name: t('workspace.objectiveSkillName'),
          description: t('workspace.objectiveSkillDesc'),
          scopes: ['builtin'],
          location_scope: 'builtin',
          is_builtin: true,
        },
      ],
    }
  } finally {
    if (loadingWorkerSkillsId.value === agentId) {
      loadingWorkerSkillsId.value = ''
    }
  }
}

watch(
  () => composerSkillWorker.value?.id || '',
  (wid) => {
    if (wid) {
      ensureWorkerSkillsLoaded(wid)
    }
  },
  { immediate: true },
)

function recordCorridorPulse(kind: string, path: unknown, ttlMs = 4200) {
  if (!Array.isArray(path) || path.length < 2) return
  const cleanPath: number[][] = []
  for (const step of path) {
    if (Array.isArray(step) && step.length >= 2) {
      cleanPath.push([Number(step[0]), Number(step[1])])
    }
  }
  if (cleanPath.length < 2) return
  const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
  activeCorridorPulses.value = [
    ...activeCorridorPulses.value.slice(-10),
    { id, kind, path: cleanPath, expiresAt: Date.now() + ttlMs },
  ]
  scheduleCorridorPulseSweep()
}

function scheduleCorridorPulseSweep() {
  if (corridorPulseSweepTimer) clearTimeout(corridorPulseSweepTimer)
  if (activeCorridorPulses.value.length === 0) return
  corridorPulseSweepTimer = setTimeout(() => {
    const now = Date.now()
    activeCorridorPulses.value = activeCorridorPulses.value.filter((p) => p.expiresAt > now)
    if (activeCorridorPulses.value.length > 0) {
      scheduleCorridorPulseSweep()
    }
  }, 900)
}

function toggleRejectProposalInput(proposalId: string) {
  if (rejectingProposalId.value === proposalId) {
    rejectingProposalId.value = ''
    rejectReasonDraft.value = ''
  } else {
    rejectingProposalId.value = proposalId
    rejectReasonDraft.value = ''
  }
}

async function decideTaskProposal(proposalId: string, action: 'approve' | 'reject', note = '') {
  if (!proposalId || decidingProposalId.value) return
  decidingProposalId.value = proposalId
  composerError.value = ''
  try {
    const { data } = await api.post(
      `/workspaces/${workspaceId.value}/task-proposals/${proposalId}/decision`,
      {
        action,
        note: note.trim(),
      },
    )
    if (data?.message) {
      const idx = messages.value.findIndex((item) => item.id === proposalId)
      if (idx >= 0) {
        messages.value[idx] = data.message as ChatMessage
      }
    }
    if (rejectingProposalId.value === proposalId) {
      rejectingProposalId.value = ''
      rejectReasonDraft.value = ''
    }
  } catch (err: unknown) {
    composerError.value = extractApiError(err, t('workspace.taskDecisionFailed'))
  } finally {
    decidingProposalId.value = ''
  }
}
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
    hexActionError.value = extractApiError(err, t('workspace.placeCorridorFailed'))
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
    hexActionError.value = extractApiError(err, t('workspace.renameCorridorFailed'))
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
    hexActionError.value = extractApiError(err, t('workspace.removeCorridorFailed'))
  }
}

function onHexActionKeydown(e: KeyboardEvent) {
  if (
    addDialogOpen.value ||
    rebindDialogOpen.value ||
    skillDialogOpen.value ||
    blackboardDialogOpen.value ||
    officeRulesDialogOpen.value ||
    scheduleDialogOpen.value
  ) {
    return
  }
  const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase()
  if (tag === 'input' || tag === 'textarea' || (e.target as HTMLElement | null)?.isContentEditable) {
    return
  }
  if (e.key === 'Escape') {
    if (activeHexAction.value) {
      activeHexAction.value = null
      renamingCorridor.value = false
    } else if (selectedAgentId.value) {
      selectedAgentId.value = null
      renamingSelected.value = false
    }
    return
  }
  if (!activeHexAction.value) {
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
const passCollapseTimers: Record<string, ReturnType<typeof setTimeout>> = {}

function ensureAgentThinkingBuffer(
  agentId: string,
  opts?: { model?: string; executionMode?: string },
) {
  if (!agentId) return
  if (passCollapseTimers[agentId]) {
    clearTimeout(passCollapseTimers[agentId])
    delete passCollapseTimers[agentId]
  }
  const ag = agents.value.find((a) => a.id === agentId)
  const existing = streamingBuffers.value[agentId]
  if (!existing || existing.collapsing) {
    streamingBuffers.value[agentId] = {
      text: '',
      targetText: '',
      thoughts: '',
      tools: [],
      model: String(opts?.model || ag?.model || ''),
      executionMode: opts?.executionMode || 'trunk',
      collapsing: false,
    }
  } else {
    if (opts?.model) existing.model = opts.model
    if (opts?.executionMode) existing.executionMode = opts.executionMode
  }
}

function collapseStreamingBufferOnPass(agentId: string) {
  const buf = streamingBuffers.value[agentId]
  if (!buf || buf.pendingFinalMessage || buf.targetText.length > 0 || buf.tools.length > 0) return
  if (passCollapseTimers[agentId]) {
    clearTimeout(passCollapseTimers[agentId])
    delete passCollapseTimers[agentId]
  }
  delete streamingBuffers.value[agentId]
  maybeCompleteActiveRound()
}

function scrollChatToBottom(onlyIfNearBottom = false) {
  nextTick(() => {
    const el = chatScrollRef.value
    if (!el) return
    if (onlyIfNearBottom) {
      const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
      if (distFromBottom > 160) return
    }
    el.scrollTop = el.scrollHeight
  })
}

function summarizeThoughtPreview(raw: string): string {
  const lines = raw
    .split(/\r?\n/)
    .map((ln) => ln.replace(/^[\s#*>-]+/, '').trim())
    .filter(Boolean)
  const latest = lines[lines.length - 1] || ''
  return latest.length > 64 ? `${latest.slice(0, 64)}...` : latest
}

function ensureRoundParticipant(
  agentId: string,
  initialStage: RoundParticipantStage = 'thinking',
): RoundParticipantState | null {
  if (!agentId) return null
  if (roundCompleteTimer && activeRound.value.phase === 'completed') {
    clearTimeout(roundCompleteTimer)
    roundCompleteTimer = null
    activeRound.value = {
      roundId: '',
      phase: 'idle',
      serverDone: false,
      optimistic: false,
      participants: [],
    }
  }
  if (activeRound.value.phase === 'idle') {
    activeRound.value.phase = 'active'
    activeRound.value.serverDone = false
    activeRound.value.optimistic = false
  }
  let found = activeRound.value.participants.find((p) => p.agentId === agentId)
  if (!found) {
    const ag = agents.value.find((a) => a.id === agentId)
    found = {
      agentId,
      slug: ag?.slug || '',
      displayName: ag?.display_name || ag?.slug || t('sessions.title'),
      providerId: ag?.provider_id || '',
      stage: initialStage,
      thoughtPreview: '',
      toolPreview: '',
    }
    activeRound.value.participants.push(found)
  }
  return found
}

function startActiveRoundFromParticipants(
  roundId: string,
  rawList: Array<{ agent_id?: string; id?: string; slug?: string; display_name?: string; provider_id?: string }>,
  isOptimistic = false,
) {
  if (roundCompleteTimer) {
    clearTimeout(roundCompleteTimer)
    roundCompleteTimer = null
  }
  flushPendingStreamedMessages()

  const prevById = new Map(activeRound.value.participants.map((p) => [p.agentId, p]))
  const preserveExisting = Boolean(roundId && activeRound.value.roundId === roundId && !activeRound.value.optimistic)

  const nextParticipants: RoundParticipantState[] = []
  for (const item of rawList) {
    const aid = String(item.agent_id || item.id || '')
    if (!aid || nextParticipants.some((p) => p.agentId === aid)) continue
    const ag = agents.value.find((a) => a.id === aid)
    const prev = preserveExisting ? prevById.get(aid) : undefined
    const queued = (trunkQueueCounts.value[aid] || 0) > 0
    nextParticipants.push({
      agentId: aid,
      slug: String(item.slug || ag?.slug || ''),
      displayName: String(item.display_name || ag?.display_name || item.slug || ag?.slug || t('sessions.title')),
      providerId: String(item.provider_id || ag?.provider_id || ''),
      stage: prev?.stage || (queued ? 'queued' : 'thinking'),
      thoughtPreview: prev?.thoughtPreview || '',
      toolPreview: prev?.toolPreview || '',
    })
  }

  activeRound.value = {
    roundId,
    phase: nextParticipants.length > 0 ? 'active' : 'idle',
    serverDone: false,
    optimistic: isOptimistic,
    participants: nextParticipants,
  }
}

function maybeCompleteActiveRound() {
  if (activeRound.value.phase === 'idle' || activeRound.value.phase === 'completed') return
  const hasLiveStreaming = Object.values(streamingBuffers.value).some((b) => !b.collapsing)
  if (hasLiveStreaming && !activeRound.value.serverDone) return

  const list = activeRound.value.participants
  if (list.length === 0) return

  const allTerminal = list.every((p) => p.stage === 'replied' || p.stage === 'passed' || p.stage === 'error')
  if (!allTerminal && !activeRound.value.serverDone) return

  if (activeRound.value.serverDone) {
    for (const [aid, buf] of Object.entries(streamingBuffers.value)) {
      if (!buf.pendingFinalMessage && buf.targetText.length === 0 && !buf.collapsing) {
        collapseStreamingBufferOnPass(aid)
      }
    }
    const stillStreamingReply = Object.values(streamingBuffers.value).some(
      (b) => !b.collapsing && (Boolean(b.pendingFinalMessage) || b.targetText.length > 0),
    )
    if (stillStreamingReply) return
  }

  if (activeRound.value.serverDone && !allTerminal) {
    for (const p of list) {
      if (p.stage === 'thinking' || p.stage === 'queued') {
        p.stage = 'passed'
      } else if (p.stage === 'replying') {
        p.stage = 'replied'
      }
    }
  }

  activeRound.value.phase = 'completed'
  roundtableStatus.value = { phase: 'idle', count: 0, fallbackAgentId: '' }
  if (roundCompleteTimer) clearTimeout(roundCompleteTimer)
  roundCompleteTimer = setTimeout(() => {
    if (
      activeRound.value.phase === 'completed' &&
      !Object.values(streamingBuffers.value).some((b) => !b.collapsing)
    ) {
      activeRound.value = {
        roundId: '',
        phase: 'idle',
        serverDone: false,
        optimistic: false,
        participants: [],
      }
    }
    roundCompleteTimer = null
  }, 400)
}

function recordAgentReplyPeerHighlights(item: ChatMessage) {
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
}

function finalizeStreamedMessage(agentId: string, item: ChatMessage) {
  if (passCollapseTimers[agentId]) {
    clearTimeout(passCollapseTimers[agentId])
    delete passCollapseTimers[agentId]
  }
  if (!messages.value.some((m) => m.id === item.id)) {
    messages.value.push(item)
  }
  delete streamingBuffers.value[agentId]
  const ag = agents.value.find((a) => a.id === agentId)
  if (ag && ag.runtime_state === 'replying') {
    ag.runtime_state = 'idle'
  }
  const part = activeRound.value.participants.find((p) => p.agentId === agentId)
  if (part) {
    part.stage = 'replied'
    part.toolPreview = ''
  }
  recordAgentReplyPeerHighlights(item)
  maybeCompleteActiveRound()
  scrollChatToBottom(true)
}

function flushPendingStreamedMessages() {
  for (const [aid, buf] of Object.entries(streamingBuffers.value)) {
    if (buf.pendingFinalMessage) {
      finalizeStreamedMessage(aid, buf.pendingFinalMessage)
    }
  }
}

function runStreamPacerTick() {
  streamPacerTimer = null
  let hasActive = false
  let advancedAny = false

  for (const [aid, buf] of Object.entries(streamingBuffers.value)) {
    const remaining = buf.targetText.length - buf.text.length
    if (remaining > 0) {
      const ratio = buf.streamDone ? 0.16 : 0.28
      const minStep = buf.streamDone ? 3 : 2
      let nextLen = Math.min(buf.targetText.length, buf.text.length + Math.max(minStep, Math.ceil(remaining * ratio)))
      if (nextLen < buf.targetText.length) {
        const code = buf.targetText.charCodeAt(nextLen - 1)
        if (code >= 0xd800 && code <= 0xdbff) {
          nextLen += 1
        }
      }
      buf.text = buf.targetText.slice(0, nextLen)
      advancedAny = true
      if (buf.text.length < buf.targetText.length) {
        hasActive = true
      } else if (buf.pendingFinalMessage) {
        finalizeStreamedMessage(aid, buf.pendingFinalMessage)
      }
    } else if (buf.pendingFinalMessage) {
      finalizeStreamedMessage(aid, buf.pendingFinalMessage)
    }
  }

  if (advancedAny) {
    scrollChatToBottom(true)
  }
  if (hasActive) {
    streamPacerTimer = setTimeout(runStreamPacerTick, 20)
  }
}

function ensureStreamPacer() {
  if (streamPacerTimer !== null) return
  streamPacerTimer = setTimeout(runStreamPacerTick, 16)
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
  const chosenName = item.name || item.title || `${item.provider_id} / ${base}`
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
  loadingWorkspace.value = true
  try {
    const [wsResp, msgResp, devResp, bbResp, objResp, taskResp, schedResp] = await Promise.all([
      api.get(`/workspaces/${workspaceId.value}`),
      api.get(`/workspaces/${workspaceId.value}/messages`),
      api.get('/devices'),
      api.get(`/workspaces/${workspaceId.value}/blackboard`),
      api.get(`/workspaces/${workspaceId.value}/objectives`),
      api.get(`/workspaces/${workspaceId.value}/tasks`),
      api.get(`/workspaces/${workspaceId.value}/schedules`),
    ])
    workspaceName.value = wsResp.data.name
    agents.value = wsResp.data.agents || []
    roundtableOrder.value =
      wsResp.data.roundtable_order ||
      wsResp.data.layout_config?.roundtable_order ||
      (wsResp.data.agents || []).map((a: WorkspaceAgentItem) => a.id)
    corridors.value = wsResp.data.corridors || wsResp.data.layout_config?.corridors || []
    trunkQueueCounts.value = wsResp.data.trunk_queue_counts || {}
    messages.value = msgResp.data.items || []
    devices.value = devResp.data.items || []
    applyBlackboardPayload(bbResp.data)
    objectives.value = objResp.data.items || []
    tasks.value = taskResp.data.items || []
    schedules.value = schedResp.data.items || []

    scrollChatToBottom()
  } finally {
    loadingWorkspace.value = false
  }
}

function applyBlackboardPayload(raw: Record<string, unknown> | BlackboardFullState) {
  const rec = (raw || {}) as Record<string, unknown>
  const rawContent = String(rec.content || '')
  blackboardState.value = {
    content: rawContent.trim() === '<slot />' ? '' : rawContent,
    version: Number(rec.version || 1),
    updated_by: String(rec.updated_by || 'system'),
    updated_at: (rec.updated_at as string | null) || null,
    rules: Array.isArray(rec.rules) ? (rec.rules as BlackboardRuleItem[]) : [],
    guardrails: Array.isArray(rec.guardrails) ? (rec.guardrails as BlackboardFullState['guardrails']) : [],
    decisions: Array.isArray(rec.decisions) ? (rec.decisions as BlackboardFullState['decisions']) : [],
    history: Array.isArray(rec.history) ? (rec.history as BlackboardFullState['history']) : [],
  }
}

async function reloadObjectives() {
  const { data } = await api.get(`/workspaces/${workspaceId.value}/objectives`)
  objectives.value = data.items || []
}

async function reloadTasks() {
  const { data } = await api.get(`/workspaces/${workspaceId.value}/tasks`)
  tasks.value = data.items || []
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
    if (messages.value.some((m) => m.id === item.id)) {
      return
    }

    const isStreamableAgentReply =
      item.sender_type === 'agent' &&
      Boolean(item.sender_id) &&
      item.meta?.card_type !== 'task_proposal' &&
      item.meta?.source !== 'terminal_sync' &&
      Boolean((item.content || '').trim())

    if (isStreamableAgentReply && item.sender_id) {
      const aid = item.sender_id
      if (passCollapseTimers[aid]) {
        clearTimeout(passCollapseTimers[aid])
        delete passCollapseTimers[aid]
      }
      const part = ensureRoundParticipant(aid, 'replying')
      if (part) {
        part.stage = 'replying'
      }
      let buf = streamingBuffers.value[aid]
      const streamAg = agents.value.find((a) => a.id === aid)
      if (streamAg && streamAg.device_online !== false && streamAg.runtime_state === 'idle') {
        streamAg.runtime_state = 'replying'
      }
      if (!buf || buf.collapsing) {
        buf = {
          text: '',
          targetText: item.content,
          thoughts: String(item.meta?.thoughts || ''),
          tools: [],
          model: String(item.meta?.model || ''),
          executionMode: String(item.meta?.execution_mode || 'trunk'),
          streamDone: true,
          collapsing: false,
          pendingFinalMessage: item,
        }
        streamingBuffers.value[aid] = buf
      } else {
        buf.targetText = item.content
        if (item.meta?.model) {
          buf.model = String(item.meta.model)
        }
        buf.streamDone = true
        buf.pendingFinalMessage = item
      }
      if (buf.text.length >= buf.targetText.length) {
        finalizeStreamedMessage(aid, item)
      } else {
        ensureStreamPacer()
        scrollChatToBottom(true)
      }
      return
    }

    if (item.sender_type === 'human' || item.sender_type === 'user') {
      flushPendingStreamedMessages()
    }
    messages.value.push(item)
    if (item.sender_id && streamingBuffers.value[item.sender_id] && item.meta?.card_type !== 'task_proposal') {
      delete streamingBuffers.value[item.sender_id]
    }
    if (item.sender_type === 'system' && item.sender_id) {
      const part = activeRound.value.participants.find((p) => p.agentId === item.sender_id)
      if (part && part.stage !== 'replied') {
        part.stage = 'error'
      }
      maybeCompleteActiveRound()
    }
    recordAgentReplyPeerHighlights(item)
    scrollChatToBottom()
  })
  eventSource.addEventListener('message.updated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const updated = parsed.data as ChatMessage
    if (!updated?.id) return
    const idx = messages.value.findIndex((m) => m.id === updated.id)
    if (idx >= 0) {
      messages.value[idx] = updated
    } else {
      messages.value.push(updated)
    }
  })
  eventSource.addEventListener('agent.state', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data
    const target = agents.value.find((a) => a.id === d.agent_id)
    if (!target) return

    if (d.passed) {
      collapseStreamingBufferOnPass(d.agent_id)
      const part = activeRound.value.participants.find((p) => p.agentId === d.agent_id)
      if (part && part.stage !== 'replied') {
        part.stage = 'passed'
        part.thoughtPreview = ''
        part.toolPreview = ''
      }
      target.runtime_state = 'passed'
      target.last_error = ''
      if (passTimers[target.id]) clearTimeout(passTimers[target.id])
      passTimers[target.id] = setTimeout(() => {
        if (target.runtime_state === 'passed') {
          target.runtime_state = 'idle'
        }
      }, 1800)
      maybeCompleteActiveRound()
      return
    }

    const activeBuf = streamingBuffers.value[d.agent_id]
    const keepReplyingUntilPaced =
      d.state === 'idle' &&
      Boolean(activeBuf && !activeBuf.collapsing && (activeBuf.targetText.length > 0 || activeBuf.pendingFinalMessage))
    target.runtime_state = keepReplyingUntilPaced ? 'replying' : d.state
    target.last_error = d.error || ''
    if (d.state === 'thinking') {
      const part = ensureRoundParticipant(d.agent_id, 'thinking')
      if (part && part.stage !== 'replying' && part.stage !== 'replied') {
        part.stage = 'thinking'
      }
      ensureAgentThinkingBuffer(d.agent_id, {
        model: String(d.model || target.model || ''),
        executionMode: d.execution_mode || 'trunk',
      })
      scrollChatToBottom(true)
    } else if (d.state === 'tool_running') {
      const part = ensureRoundParticipant(d.agent_id, 'replying')
      if (part && part.stage !== 'replied') {
        part.stage = 'replying'
      }
    } else if (d.state === 'error') {
      if (passCollapseTimers[d.agent_id]) {
        clearTimeout(passCollapseTimers[d.agent_id])
        delete passCollapseTimers[d.agent_id]
      }
      const buf = streamingBuffers.value[d.agent_id]
      if (!buf?.pendingFinalMessage) {
        delete streamingBuffers.value[d.agent_id]
      }
      const part = activeRound.value.participants.find((p) => p.agentId === d.agent_id)
      if (part && part.stage !== 'replied') {
        part.stage = 'error'
      }
      maybeCompleteActiveRound()
    } else if (d.state === 'idle') {
      if (!keepReplyingUntilPaced) {
        if (passCollapseTimers[d.agent_id]) {
          clearTimeout(passCollapseTimers[d.agent_id])
        }
        passCollapseTimers[d.agent_id] = setTimeout(() => {
          delete passCollapseTimers[d.agent_id]
          collapseStreamingBufferOnPass(d.agent_id)
          maybeCompleteActiveRound()
        }, 120)
      }
      maybeCompleteActiveRound()
      scheduleDelegationSweep()
      if (selectedAgent.value?.id === d.agent_id) {
        loadWorkerGitStatus(selectedAgent.value)
      }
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
    const streamAgent = agents.value.find((a) => a.id === d.agent_id)
    const streamModel = String(d.model || streamAgent?.model || '')

    if (d.kind === 'model') {
      if (streamingBuffers.value[d.agent_id] && d.model) {
        streamingBuffers.value[d.agent_id].model = String(d.model)
      }
      return
    }

    if (d.kind === 'thought') {
      const part = ensureRoundParticipant(d.agent_id, 'thinking')
      if (streamAgent && (streamAgent.runtime_state === 'idle' || streamAgent.runtime_state === 'passed')) {
        streamAgent.runtime_state = 'thinking'
      }
      ensureAgentThinkingBuffer(d.agent_id, {
        model: streamModel,
        executionMode: d.execution_mode || 'trunk',
      })
      const existingBuf = streamingBuffers.value[d.agent_id]
      const nextThoughts = `${existingBuf?.thoughts || ''}${d.delta || ''}`
      if (part) {
        part.thoughtPreview = summarizeThoughtPreview(nextThoughts || String(d.delta || ''))
      }
      if (existingBuf) {
        existingBuf.thoughts = nextThoughts
        if (streamModel) existingBuf.model = streamModel
      }
      scrollChatToBottom(true)
      return
    }

    const part = ensureRoundParticipant(d.agent_id, 'replying')
    if (part && part.stage !== 'replied') {
      part.stage = 'replying'
    }

    ensureAgentThinkingBuffer(d.agent_id, {
      model: streamModel,
      executionMode: d.execution_mode || 'trunk',
    })
    const buf = streamingBuffers.value[d.agent_id]
    if (!buf) return
    if (d.kind === 'text') {
      if (streamAgent && streamAgent.runtime_state !== 'offline') {
        streamAgent.runtime_state = 'replying'
      }
      buf.targetText += d.delta || ''
      ensureStreamPacer()
    } else if (d.kind === 'tool_call') {
      if (streamAgent && streamAgent.runtime_state !== 'offline') {
        streamAgent.runtime_state = 'tool_running'
      }
      const summary = summarizeToolCall(d)
      if (part) {
        part.toolPreview = summary.name
      }
      const prev = buf.tools[buf.tools.length - 1]
      if (!prev || prev.name !== summary.name || prev.detail !== summary.detail) {
        buf.tools.push(summary)
      }
      scrollChatToBottom(true)
    }
  })
  eventSource.addEventListener('agent.queue', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data || {}
    if (!d.agent_id) return
    const next = { ...trunkQueueCounts.value }
    const count = Number(d.queued_count || 0)
    if (count > 0) {
      next[d.agent_id] = count
      const part = activeRound.value.participants.find((p) => p.agentId === d.agent_id)
      if (part && part.stage === 'thinking') {
        part.stage = 'queued'
      }
    } else {
      delete next[d.agent_id]
      const part = activeRound.value.participants.find((p) => p.agentId === d.agent_id)
      if (part && part.stage === 'queued') {
        part.stage = 'thinking'
      }
    }
    trunkQueueCounts.value = next
  })
  eventSource.addEventListener('corridor.pulse', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data || {}
    recordCorridorPulse(String(d.kind || 'pulse'), d.path, 4500)
  })
  eventSource.addEventListener('blackboard.updated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    if (parsed.data) {
      applyBlackboardPayload(parsed.data)
    }
  })
  eventSource.addEventListener('objective.updated', () => {
    reloadObjectives()
  })
  eventSource.addEventListener('task.updated', () => {
    reloadTasks()
  })
  eventSource.addEventListener('corridor.updated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    corridors.value = parsed.data?.corridors || []
  })
  eventSource.addEventListener('roundtable.order_updated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    if (Array.isArray(parsed.data?.roundtable_order)) {
      roundtableOrder.value = parsed.data.roundtable_order
    }
  })
  eventSource.addEventListener('roundtable.status', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data || {}
    const phase = String(d.phase || 'idle')
    const rid = String(d.round_id || '')
    if (phase === 'evaluating' || phase === 'active') {
      roundtableStatus.value = {
        phase: 'evaluating',
        count: Number(d.count || 0),
        fallbackAgentId: '',
      }
      const rawParticipants = Array.isArray(d.participants) && d.participants.length > 0
        ? d.participants
        : seatedRoundtableAgents.value
            .filter((a) => a.device_online !== false && a.runtime_state !== 'offline')
            .map((a) => ({
              agent_id: a.id,
              slug: a.slug,
              display_name: a.display_name,
              provider_id: a.provider_id,
            }))
      startActiveRoundFromParticipants(rid, rawParticipants, false)
      for (const item of rawParticipants) {
        const aid = String((item as { agent_id?: string; id?: string }).agent_id || (item as { id?: string }).id || '')
        if (!aid) continue
        const ag = agents.value.find((a) => a.id === aid)
        if (ag && ag.device_online !== false && (ag.runtime_state === 'idle' || ag.runtime_state === 'passed')) {
          ag.runtime_state = 'thinking'
        }
        ensureAgentThinkingBuffer(aid, { model: ag?.model || '', executionMode: 'trunk' })
      }
      scrollChatToBottom()
    } else if (phase === 'fallback') {
      const fbId = String(d.agent_id || '')
      roundtableStatus.value = {
        phase: 'fallback',
        count: 1,
        fallbackAgentId: fbId,
      }
      activeRound.value.phase = 'fallback'
      if (fbId) {
        const part = ensureRoundParticipant(fbId, 'replying')
        if (part) {
          part.stage = 'replying'
        }
        const fbAg = agents.value.find((a) => a.id === fbId)
        if (fbAg && fbAg.device_online !== false && (fbAg.runtime_state === 'idle' || fbAg.runtime_state === 'passed')) {
          fbAg.runtime_state = 'thinking'
        }
        ensureAgentThinkingBuffer(fbId, { model: fbAg?.model || '', executionMode: 'trunk' })
      }
      scrollChatToBottom(true)
    } else if (phase === 'done') {
      roundtableStatus.value = { phase: 'idle', count: 0, fallbackAgentId: '' }
      if (!rid || !activeRound.value.roundId || activeRound.value.roundId === rid) {
        activeRound.value.serverDone = true
        for (const p of activeRound.value.participants) {
          const ag = agents.value.find((a) => a.id === p.agentId)
          if (ag && ag.runtime_state === 'thinking') {
            const buf = streamingBuffers.value[p.agentId]
            if (!buf || (!buf.pendingFinalMessage && buf.targetText.length === 0)) {
              ag.runtime_state = 'idle'
            }
          }
        }
        maybeCompleteActiveRound()
      }
    } else {
      roundtableStatus.value = { phase: 'idle', count: 0, fallbackAgentId: '' }
    }
  })
}

function openBlackboardDialog() {
  blackboardDialogOpen.value = true
}

function openOfficeRulesDialog() {
  officeRulesDialogOpen.value = true
}

function openScheduleDialog() {
  scheduleError.value = ''
  scheduleDialogOpen.value = true
}

async function loadWorkerGitStatus(agent: WorkspaceAgentItem | null) {
  if (!agent || !agent.device_id || !agent.working_dir || !agent.device_online) {
    workerGitStatus.value = null
    return
  }
  loadingGitStatus.value = true
  gitError.value = ''
  try {
    const { data } = await api.get(`/workspaces/${workspaceId.value}/git-status`, {
      params: { device_id: agent.device_id, path: agent.working_dir },
    })
    if (selectedAgent.value?.id === agent.id) {
      workerGitStatus.value = data
      if (inspectorTab.value === 'changes' && data.is_git && data.changed_count > 0) {
        await loadWorkerGitDiff(selectedDiffFile.value)
      } else if (!data.is_git || data.changed_count === 0) {
        gitDiffText.value = ''
        gitDiffTruncated.value = false
      }
    }
  } catch (err: unknown) {
    gitError.value = extractApiError(err, t('workspace.readGitFailed'))
  } finally {
    loadingGitStatus.value = false
  }
}

async function loadWorkerGitDiff(filePath = '') {
  const agent = selectedAgent.value
  if (!agent?.device_id || !agent.working_dir || !agent.device_online) return
  selectedDiffFile.value = filePath
  loadingGitDiff.value = true
  gitError.value = ''
  try {
    const { data } = await api.get(`/workspaces/${workspaceId.value}/git-diff`, {
      params: {
        device_id: agent.device_id,
        path: agent.working_dir,
        file: filePath,
      },
    })
    gitDiffText.value = data.diff || ''
    gitDiffTruncated.value = Boolean(data.truncated)
  } catch (err: unknown) {
    gitError.value = extractApiError(err, t('workspace.readGitFailed'))
  } finally {
    loadingGitDiff.value = false
  }
}

function diffLineStyle(line: string): string {
  if (line.startsWith('diff --git') || line.startsWith('+++') || line.startsWith('---')) {
    return 'text-zinc-400 font-semibold'
  }
  if (line.startsWith('@@')) {
    return 'text-amber-300 bg-amber-500/10'
  }
  if (line.startsWith('+')) {
    return 'text-emerald-300 bg-emerald-500/10'
  }
  if (line.startsWith('-')) {
    return 'text-red-300 bg-red-500/10'
  }
  return 'text-zinc-300'
}

function gitStatusBadgeClass(st: string): string {
  if (st === 'A' || st === 'U') return 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
  if (st === 'D') return 'border-red-500/40 bg-red-500/15 text-red-300'
  if (st === 'R') return 'border-zinc-700 bg-zinc-800 text-zinc-300'
  return 'border-amber-500/40 bg-amber-500/15 text-amber-300'
}

function syncWorkerFileContext(agent: WorkspaceAgentItem | null) {
  if (!agent || !agent.device_id || !agent.working_dir) {
    return
  }
  browseDeviceId.value = agent.device_id
  browseRootPath.value = agent.working_dir
  browsePath.value = agent.working_dir
  previewPath.value = ''
  previewContent.value = ''
  previewIsBinary.value = false
  previewSize.value = 0
  selectedDiffFile.value = ''
  fileFilterQuery.value = ''
  loadFiles(agent.working_dir)
  loadWorkerGitStatus(agent)
}

const objectiveById = computed(() => {
  const map = new Map<string, BlackboardObjectiveItem>()
  for (const obj of objectives.value) {
    map.set(obj.id, obj)
  }
  return map
})

function getDrawerObjectiveTitle(objectiveId: string | null | undefined): string {
  if (!objectiveId) return ''
  return objectiveById.value.get(objectiveId)?.title || ''
}

const selectedAgentPendingProposals = computed<ChatMessage[]>(() => {
  const ag = selectedAgent.value
  if (!ag) return []
  return messages.value.filter((m) => {
    const prop = m.meta?.card_type === 'task_proposal' ? m.meta.proposal : undefined
    if (!prop || prop.state !== 'pending') return false
    return (
      prop.assignee_agent_id === ag.id ||
      prop.proposer_agent_id === ag.id ||
      prop.confirm_agent_id === ag.id
    )
  })
})

function taskStatusUrgencyRank(status: string): number {
  if (status === 'blocked') return 0
  if (status === 'in_progress') return 1
  return 2
}

const selectedAgentActiveTasks = computed<BlackboardTaskItem[]>(() => {
  const ag = selectedAgent.value
  if (!ag) return []
  return tasks.value
    .filter((tk) => tk.assignee_agent_id === ag.id && tk.status !== 'done')
    .sort((a, b) => taskStatusUrgencyRank(a.status) - taskStatusUrgencyRank(b.status))
})

const selectedAgentDoneTasks = computed<BlackboardTaskItem[]>(() => {
  const ag = selectedAgent.value
  if (!ag) return []
  return [...tasks.value.filter((tk) => tk.assignee_agent_id === ag.id && tk.status === 'done')].reverse()
})

const selectedAgentBlockedTaskCount = computed(
  () => selectedAgentActiveTasks.value.filter((tk) => tk.status === 'blocked').length,
)

const selectedAgentOpenTaskCount = computed(
  () => selectedAgentPendingProposals.value.length + selectedAgentActiveTasks.value.length,
)

async function dispatchDrawerTask(card: BlackboardTaskItem) {
  if (dispatchingDrawerTaskId.value) return
  dispatchingDrawerTaskId.value = card.id
  drawerTaskError.value = ''
  try {
    await api.post(`/workspaces/${workspaceId.value}/tasks/${card.id}/dispatch`)
    await Promise.all([reloadTasks(), reloadObjectives()])
  } catch (err: unknown) {
    drawerTaskError.value = extractApiError(err, t('workspace.dispatchTaskFailed'))
  } finally {
    dispatchingDrawerTaskId.value = ''
  }
}

async function updateDrawerTaskStatus(card: BlackboardTaskItem, nextStatus: 'todo' | 'in_progress' | 'done') {
  if (updatingDrawerTaskId.value) return
  updatingDrawerTaskId.value = card.id
  drawerTaskError.value = ''
  try {
    await api.patch(`/workspaces/${workspaceId.value}/tasks/${card.id}`, { status: nextStatus })
    await Promise.all([reloadTasks(), reloadObjectives()])
  } catch (err: unknown) {
    drawerTaskError.value = extractApiError(err, t('workspace.updateTaskFailed'))
  } finally {
    updatingDrawerTaskId.value = ''
  }
}

async function removeDrawerTask(taskId: string) {
  if (updatingDrawerTaskId.value) return
  updatingDrawerTaskId.value = taskId
  drawerTaskError.value = ''
  try {
    await api.delete(`/workspaces/${workspaceId.value}/tasks/${taskId}`)
    await Promise.all([reloadTasks(), reloadObjectives()])
  } catch (err: unknown) {
    drawerTaskError.value = extractApiError(err, t('workspace.deleteTaskFailed'))
  } finally {
    updatingDrawerTaskId.value = ''
  }
}

async function resolveDrawerTaskBlocker(card: BlackboardTaskItem) {
  const ruling = (drawerBlockerDrafts.value[card.id] || '').trim()
  if (!ruling || resolvingDrawerTaskId.value) return
  resolvingDrawerTaskId.value = card.id
  drawerTaskError.value = ''
  try {
    await api.post(`/workspaces/${workspaceId.value}/tasks/${card.id}/resolve-blocker`, {
      resolution: ruling,
      dispatch: Boolean(card.assignee_agent_id),
    })
    const nextDrafts = { ...drawerBlockerDrafts.value }
    delete nextDrafts[card.id]
    drawerBlockerDrafts.value = nextDrafts
    await Promise.all([reloadTasks(), reloadObjectives()])
  } catch (err: unknown) {
    drawerTaskError.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    resolvingDrawerTaskId.value = ''
  }
}

function switchInspectorTab(tab: 'tasks' | 'files' | 'changes') {
  inspectorTab.value = tab
  const ag = selectedAgent.value
  if (!ag) return
  if (tab === 'changes') {
    loadWorkerGitStatus(ag)
  } else if (tab === 'files') {
    if (ag.device_id && ag.working_dir) {
      if (browseRootPath.value !== ag.working_dir || browseDeviceId.value !== ag.device_id) {
        syncWorkerFileContext(ag)
      } else {
        loadFiles()
      }
    }
  }
}

async function refreshInspector() {
  if (inspectorTab.value === 'changes') {
    await loadWorkerGitStatus(selectedAgent.value)
  } else if (inspectorTab.value === 'files') {
    await Promise.all([loadFiles(), loadWorkerGitStatus(selectedAgent.value)])
  } else {
    loadingDrawerTasks.value = true
    try {
      await Promise.all([reloadTasks(), reloadObjectives(), loadWorkerGitStatus(selectedAgent.value)])
    } finally {
      loadingDrawerTasks.value = false
    }
  }
}

watch(
  () => selectedAgent.value?.id || null,
  (newId, oldId) => {
    if (!newId) {
      workerGitStatus.value = null
      gitDiffText.value = ''
      drawerTaskError.value = ''
      return
    }
    if (newId !== oldId) {
      inspectorTab.value = 'tasks'
      selectedDiffFile.value = ''
      gitDiffText.value = ''
      drawerTaskError.value = ''
      showCompletedDrawerTasks.value = false
      loadWorkerGitStatus(selectedAgent.value)
    }
  },
)

function mentionSelectedAgentInGroupChat() {
  const ag = selectedAgent.value
  if (!ag) return
  const token = `@${ag.display_name || ag.slug}`
  const cur = chatInput.value.trim()
  if (!cur.includes(token)) {
    chatInput.value = cur ? `${token} ${cur}` : `${token} `
  }
  nextTick(() => {
    composerTextareaRef.value?.focus()
  })
}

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

async function updateWorkerPermissionMode(worker: WorkspaceAgentItem | null, nextMode: string) {
  if (!worker) return
  const prevMode = worker.permission_mode || 'default'
  worker.permission_mode = nextMode
  try {
    await api.patch(`/agents/${worker.id}`, { permission_mode: nextMode })
  } catch (err: unknown) {
    worker.permission_mode = prevMode
    composerError.value = extractApiError(err, t('permission.updateFailed'))
  }
}

async function updateSelectedPermissionMode(nextMode: string) {
  await updateWorkerPermissionMode(selectedAgent.value, nextMode)
}

const hasObjectiveSkillInDraft = computed(
  () => chatInput.value.includes('/bee-objective') || chatInput.value.includes('$bee-objective'),
)

const activeComposerPermissionWorker = computed<WorkspaceAgentItem | null>(() => {
  if (composerTargetedAgents.value.length === 1) {
    return composerTargetedAgents.value[0] ?? null
  }
  return null
})

const activeComposerPermLabel = computed<string>(() => {
  const w = activeComposerPermissionWorker.value
  if (!w) return ''
  const mode = w.permission_mode || 'default'
  return permissionOptions.value.find((o) => o.value === mode)?.label || t('permission.default')
})

const canSubmitComposer = computed<boolean>(
  () => !uploadingAttachment.value && (chatInput.value.trim().length > 0 || pendingAttachments.value.length > 0),
)

function getComposerInputEl(): HTMLTextAreaElement | null {
  return composerTextareaRef.value
}

function syncComposerTextareaHeight() {
  const el = composerTextareaRef.value
  if (!el) return
  el.style.height = 'auto'
  const rawH = el.scrollHeight
  const maxH = 148
  const nextHeight = Math.min(Math.max(rawH, 42), maxH)
  el.style.height = `${nextHeight}px`
  el.style.overflowY = rawH > maxH ? 'auto' : 'hidden'
}

watch(chatInput, () => {
  nextTick(syncComposerTextareaHeight)
})

function closeAllComposerMenus() {
  mentionOpen.value = false
  skillMenuOpen.value = false
  skillMenuManual.value = false
  composerPermMenuOpen.value = false
}

function onComposerOutsidePointerDown(e: MouseEvent) {
  if (!composerDockRef.value) return
  if (e.target instanceof Node && !composerDockRef.value.contains(e.target)) {
    closeAllComposerMenus()
  }
}

function onComposerInput() {
  syncComposerTextareaHeight()
  updateMentionAutocomplete()
}

function updateMentionAutocomplete() {
  const el = getComposerInputEl()
  const val = chatInput.value
  const cursor = el && typeof el.selectionStart === 'number' ? el.selectionStart : val.length
  const before = val.slice(0, cursor)

  const m = before.match(/(?:^|\s)@([^\s@]*)$/)
  if (m && agents.value.length > 0) {
    const query = m[1] || ''
    const atPos = before.lastIndexOf('@')
    mentionAnchorStart.value = atPos
    mentionAnchorEnd.value = cursor
    mentionQuery.value = query
    mentionOpen.value = true
    skillMenuOpen.value = false
    skillMenuManual.value = false
    composerPermMenuOpen.value = false
    if (mentionHighlightIdx.value >= mentionCandidates.value.length) {
      mentionHighlightIdx.value = 0
    }
    return
  }
  mentionOpen.value = false

  const sm = before.match(/(?:^|\s)[/$]([^\s/$@]*)$/)
  if (sm && composerSkillWorker.value) {
    ensureWorkerSkillsLoaded(composerSkillWorker.value.id)
    const sQuery = sm[1] || ''
    const slashPos = Math.max(before.lastIndexOf('/'), before.lastIndexOf('$'))
    skillAnchorStart.value = slashPos
    skillAnchorEnd.value = cursor
    skillQuery.value = sQuery
    skillMenuManual.value = false
    skillMenuOpen.value = true
    composerPermMenuOpen.value = false
    if (skillHighlightIdx.value >= skillCandidates.value.length) {
      skillHighlightIdx.value = 0
    }
    return
  }

  if (!skillMenuManual.value) {
    skillMenuOpen.value = false
  }
}

function selectMentionCandidate(agent: WorkspaceAgentItem) {
  const label = agent.display_name || agent.slug
  const val = chatInput.value
  const start = mentionAnchorStart.value >= 0 ? mentionAnchorStart.value : val.length
  const end = mentionAnchorEnd.value >= start ? mentionAnchorEnd.value : val.length
  const replacement = `@${label} `
  chatInput.value = `${val.slice(0, start)}${replacement}${val.slice(end)}`
  mentionOpen.value = false
  ensureWorkerSkillsLoaded(agent.id)
  nextTick(() => {
    const el = getComposerInputEl()
    if (el) {
      el.focus()
      const pos = start + replacement.length
      el.setSelectionRange(pos, pos)
    }
  })
}

function selectSkillCandidate(sk: WorkerAvailableSkill, explicitWorker?: WorkspaceAgentItem | null) {
  const targetWorker = explicitWorker || composerSkillWorker.value
  let val = chatInput.value
  let start =
    !skillMenuManual.value && skillAnchorStart.value >= 0 ? skillAnchorStart.value : val.length
  let end = !skillMenuManual.value && skillAnchorEnd.value >= start ? skillAnchorEnd.value : val.length

  let prefixNeeded = ''
  if (targetWorker && composerTargetedAgents.value.length === 0) {
    const wLabel = targetWorker.display_name || targetWorker.slug
    prefixNeeded = `@${wLabel} `
  }

  const needsLeadingSpace = start > 0 && !/\s$/.test(val.slice(0, start))
  const token = `${needsLeadingSpace ? ' ' : ''}${prefixNeeded}/${sk.slug} `
  if (prefixNeeded && start > 0 && val.slice(0, start).trim().length === 0) {
    start = 0
    end = Math.max(end, start)
  }
  chatInput.value = `${val.slice(0, start)}${token}${val.slice(end)}`
  skillMenuOpen.value = false
  skillMenuManual.value = false
  skillAnchorStart.value = -1
  skillAnchorEnd.value = -1
  nextTick(() => {
    const el = getComposerInputEl()
    if (el) {
      el.focus()
      const pos = start + token.length
      el.setSelectionRange(pos, pos)
    }
  })
}

function toggleComposerSkillMenu() {
  const w = composerSkillWorker.value
  if (!w) return
  if (skillMenuOpen.value) {
    skillMenuOpen.value = false
    skillMenuManual.value = false
    return
  }
  mentionOpen.value = false
  composerPermMenuOpen.value = false
  ensureWorkerSkillsLoaded(w.id)
  skillQuery.value = ''
  skillAnchorStart.value = -1
  skillAnchorEnd.value = -1
  skillHighlightIdx.value = 0
  skillMenuManual.value = true
  skillMenuOpen.value = true
  nextTick(() => getComposerInputEl()?.focus())
}

function toggleComposerPermMenu() {
  if (!activeComposerPermissionWorker.value) return
  const next = !composerPermMenuOpen.value
  closeAllComposerMenus()
  composerPermMenuOpen.value = next
}

async function selectComposerPermissionMode(mode: string) {
  const target = activeComposerPermissionWorker.value
  composerPermMenuOpen.value = false
  await updateWorkerPermissionMode(target, mode)
  nextTick(() => getComposerInputEl()?.focus())
}

function triggerQuickMentionMenu() {
  if (agents.value.length === 0) return
  if (mentionOpen.value) {
    mentionOpen.value = false
    return
  }
  closeAllComposerMenus()
  const el = getComposerInputEl()
  const cur = chatInput.value
  const pos = el && typeof el.selectionStart === 'number' ? el.selectionStart : cur.length
  const before = cur.slice(0, pos)
  const after = cur.slice(pos)
  const insert = before.length > 0 && !/\s$/.test(before) ? ' @' : '@'
  chatInput.value = `${before}${insert}${after}`
  const nextCursor = before.length + insert.length
  nextTick(() => {
    const inputEl = getComposerInputEl()
    if (inputEl) {
      inputEl.focus()
      inputEl.setSelectionRange(nextCursor, nextCursor)
    }
    updateMentionAutocomplete()
  })
}

function quickInsertObjectiveSkill() {
  const w = composerSkillWorker.value
  if (!w) return
  closeAllComposerMenus()
  const existing = chatInput.value
  if (existing.includes('/bee-objective') || existing.includes('$bee-objective')) {
    nextTick(() => getComposerInputEl()?.focus())
    return
  }
  selectSkillCandidate(
    {
      slug: 'bee-objective',
      name: t('workspace.objectiveSkillName'),
      description: t('workspace.objectiveSkillDesc'),
      scopes: ['builtin'],
      location_scope: 'builtin',
      is_builtin: true,
    },
    w,
  )
}

function onComposerKeydown(e: KeyboardEvent) {
  if (e.isComposing || e.keyCode === 229) return

  if (mentionOpen.value && mentionCandidates.value.length > 0) {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      mentionHighlightIdx.value = (mentionHighlightIdx.value + 1) % mentionCandidates.value.length
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      mentionHighlightIdx.value =
        (mentionHighlightIdx.value - 1 + mentionCandidates.value.length) % mentionCandidates.value.length
    } else if (e.key === 'Enter' || e.key === 'Tab') {
      e.preventDefault()
      const picked = mentionCandidates.value[mentionHighlightIdx.value]
      if (picked) selectMentionCandidate(picked)
    } else if (e.key === 'Escape') {
      e.preventDefault()
      mentionOpen.value = false
    }
    return
  }

  if (skillMenuOpen.value && skillCandidates.value.length > 0) {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      skillHighlightIdx.value = (skillHighlightIdx.value + 1) % skillCandidates.value.length
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      skillHighlightIdx.value =
        (skillHighlightIdx.value - 1 + skillCandidates.value.length) % skillCandidates.value.length
    } else if (e.key === 'Enter' || e.key === 'Tab') {
      e.preventDefault()
      const pickedSkill = skillCandidates.value[skillHighlightIdx.value]
      if (pickedSkill) selectSkillCandidate(pickedSkill)
    } else if (e.key === 'Escape') {
      e.preventDefault()
      skillMenuOpen.value = false
      skillMenuManual.value = false
    }
    return
  }

  if (e.key === 'Escape' && composerPermMenuOpen.value) {
    e.preventDefault()
    closeAllComposerMenus()
    return
  }

  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    if (canSubmitComposer.value) {
      void sendMessage()
    }
  }
}

function resolveAttachmentTargetWorker(): WorkspaceAgentItem | null {
  if (
    selectedAgent.value?.device_id &&
    selectedAgent.value.working_dir &&
    selectedAgent.value.device_online
  ) {
    return selectedAgent.value
  }
  const text = chatInput.value
  for (const ag of agents.value) {
    if (!ag.device_id || !ag.working_dir || !ag.device_online) continue
    const hitName = ag.display_name && text.includes(`@${ag.display_name}`)
    const hitSlug = ag.slug && text.toLowerCase().includes(`@${ag.slug.toLowerCase()}`)
    if (hitName || hitSlug) return ag
  }
  return (
    agents.value.find((a) => a.is_coordinator && a.device_id && a.working_dir && a.device_online) ||
    agents.value.find((a) => a.device_id && a.working_dir && a.device_online) ||
    null
  )
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error('File read failed'))
    reader.readAsDataURL(file)
  })
}

async function uploadComposerFile(file: File) {
  composerError.value = ''
  const target = resolveAttachmentTargetWorker()
  if (!target || !target.device_id || !target.working_dir) {
    composerError.value = t('workspace.noOnlineWorkerForUpload')
    return
  }
  uploadingAttachment.value = true
  try {
    const dataUrl = await readFileAsDataUrl(file)
    const { data } = await api.post(`/workspaces/${workspaceId.value}/attachments`, {
      device_id: target.device_id,
      working_dir: target.working_dir,
      filename: file.name || 'clipboard.png',
      content_base64: dataUrl,
    })
    const previewUrl = file.type.startsWith('image/') ? URL.createObjectURL(file) : undefined
    pendingAttachments.value.push({
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      name: data.name || file.name || 'attachment',
      path: data.path,
      relPath: data.rel_path || data.path,
      size: data.size || file.size,
      previewUrl,
    })
    const label = target.display_name || target.slug
    if (
      label &&
      !chatInput.value.includes(`@${label}`) &&
      !chatInput.value.toLowerCase().includes(`@${target.slug.toLowerCase()}`)
    ) {
      chatInput.value = chatInput.value.trim() ? `@${label} ${chatInput.value}` : `@${label} `
    }
  } catch (err: unknown) {
    composerError.value = extractApiError(err, t('workspace.uploadAttachmentFailed'))
  } finally {
    uploadingAttachment.value = false
  }
}

async function onComposerPaste(e: ClipboardEvent) {
  const items = e.clipboardData?.items
  if (!items) return
  const imageFiles: File[] = []
  for (const item of Array.from(items)) {
    if (item.kind === 'file' && item.type.startsWith('image/')) {
      const f = item.getAsFile()
      if (f) imageFiles.push(f)
    }
  }
  if (imageFiles.length === 0) return
  e.preventDefault()
  for (const f of imageFiles) {
    await uploadComposerFile(f)
  }
}

async function onAttachmentFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  for (const f of files) {
    await uploadComposerFile(f)
  }
}

function removePendingAttachment(id: string) {
  const idx = pendingAttachments.value.findIndex((a) => a.id === id)
  if (idx >= 0) {
    const [removed] = pendingAttachments.value.splice(idx, 1)
    if (removed?.previewUrl) URL.revokeObjectURL(removed.previewUrl)
  }
}

async function sendMessage() {
  const rawInput = chatInput.value
  const rawText = rawInput.trim()
  if (!rawText && pendingAttachments.value.length === 0) return
  closeAllComposerMenus()
  composerError.value = ''

  let finalContent = rawText
  if (pendingAttachments.value.length > 0) {
    const attLines = pendingAttachments.value.map((a) => `[Attached file: ${a.path}]`).join('\n')
    finalContent = finalContent
      ? `${finalContent}\n\n${attLines}`
      : `${t('workspace.attachedFilePrompt')}\n${attLines}`
  }

  const targetedSnapshot = [...composerTargetedAgents.value]
  const sentAttachments = [...pendingAttachments.value]
  chatInput.value = ''
  pendingAttachments.value = []
  syncComposerTextareaHeight()

  const optimisticTargets =
    targetedSnapshot.length > 0
      ? targetedSnapshot
      : seatedRoundtableAgents.value.filter((a) => a.device_online !== false && a.runtime_state !== 'offline')
  if (optimisticTargets.length > 0) {
    startActiveRoundFromParticipants(
      '',
      optimisticTargets.map((a) => ({
        agent_id: a.id,
        slug: a.slug,
        display_name: a.display_name,
        provider_id: a.provider_id,
      })),
      true,
    )
    scrollChatToBottom()
  }

  try {
    await api.post(`/workspaces/${workspaceId.value}/chat`, { content: finalContent })
    for (const a of sentAttachments) {
      if (a.previewUrl) URL.revokeObjectURL(a.previewUrl)
    }
  } catch (err: unknown) {
    if (activeRound.value.optimistic) {
      activeRound.value = {
        roundId: '',
        phase: 'idle',
        serverDone: false,
        optimistic: false,
        participants: [],
      }
    }
    if (!chatInput.value) {
      chatInput.value = rawInput
      syncComposerTextareaHeight()
    }
    if (pendingAttachments.value.length === 0 && sentAttachments.length > 0) {
      pendingAttachments.value = sentAttachments
    }
    composerError.value = extractApiError(err, t('workspace.sendMessageFailed'))
  }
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
    permission_mode: 'acceptEdits',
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
      permission_mode: newAgent.value.permission_mode || 'acceptEdits',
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
    fileError.value = extractApiError(err, t('workspace.readFilesFailed'))
  } finally {
    loadingFiles.value = false
  }
}

async function openEntry(entry: FileEntry) {
  if (entry.is_dir) {
    previewPath.value = ''
    previewContent.value = ''
    previewIsBinary.value = false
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
    previewIsBinary.value = Boolean(data.is_binary)
    previewSize.value = Number(data.size || entry.size || 0)
    previewContent.value = data.is_binary ? '' : data.content || ''
  } catch (err: unknown) {
    fileError.value = extractApiError(err, t('workspace.previewFileFailed'))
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
    scheduleError.value = extractApiError(err, t('workspace.createScheduleFailed'))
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
    scheduleError.value = extractApiError(err, t('workspace.deleteScheduleFailed'))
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
    skillError.value = extractApiError(err, t('workspace.loadSharedSkillsFailed'))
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
    skillError.value = extractApiError(err, t('workspace.syncSkillFailed'))
  } finally {
    syncingSkillId.value = ''
  }
}

onMounted(async () => {
  window.addEventListener('keydown', onHexActionKeydown)
  document.addEventListener('pointerdown', onComposerOutsidePointerDown)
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
  document.removeEventListener('pointerdown', onComposerOutsidePointerDown)
  eventSource?.close()
  if (spawnBannerTimer) clearTimeout(spawnBannerTimer)
  if (spawnHighlightTimer) clearTimeout(spawnHighlightTimer)
  if (delegationSweepTimer) clearTimeout(delegationSweepTimer)
  if (corridorPulseSweepTimer) clearTimeout(corridorPulseSweepTimer)
  if (streamPacerTimer) clearTimeout(streamPacerTimer)
  if (roundCompleteTimer) clearTimeout(roundCompleteTimer)
  for (const a of pendingAttachments.value) {
    if (a.previewUrl) URL.revokeObjectURL(a.previewUrl)
  }
  for (const timer of Object.values(passTimers)) clearTimeout(timer)
  for (const timer of Object.values(passCollapseTimers)) clearTimeout(timer)
})
</script>

<template>
  <div class="flex-none w-full h-[calc(100dvh-3rem)] flex flex-col overflow-hidden bg-[#0a0a0b]">
    <!-- Top Workspace Bar -->
    <div class="h-11 border-b border-zinc-800/80 px-3.5 flex items-center justify-between bg-zinc-950 shrink-0">
      <div class="flex items-center gap-2">
        <button
          type="button"
          class="p-1.5 rounded-md text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 transition-colors"
          :aria-label="t('workspace.backToHive')"
          @click="router.push('/')"
        >
          <ArrowLeft class="w-4 h-4" />
        </button>
        <Skeleton v-if="loadingWorkspace && !workspaceName" class="h-5 w-[124px] ml-0.5" />
        <span v-else class="font-semibold text-sm text-zinc-100 ml-0.5">{{ workspaceName || t('workspace.defaultName') }}</span>
        <Skeleton v-if="loadingWorkspace && agents.length === 0" class="h-[23px] w-[50px] rounded" />
        <span v-else class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ t('workspace.workerCount', { count: agents.length }) }}
        </span>
        <span
          v-if="corridors.length > 0"
          class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-amber-500/25 text-amber-400/90"
        >
          {{ t('workspace.corridorCount', { count: corridors.length }) }}
        </span>
      </div>

      <div class="flex items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          class="h-7 px-2.5 text-xs gap-1.5 border-zinc-800 bg-zinc-900/70 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300"
          @click="openOfficeRulesDialog"
        >
          <Shield class="w-3.5 h-3.5 text-amber-400" />
          <span>{{ t('workspace.officeRulesBtn') }}</span>
          <Skeleton
            v-if="loadingWorkspace && enabledOfficeRuleCount === 0"
            class="w-4 h-4 rounded"
          />
          <span
            v-else-if="enabledOfficeRuleCount > 0"
            class="text-[10px] font-mono px-1 rounded bg-amber-500/15 text-amber-300"
          >
            {{ enabledOfficeRuleCount }}
          </span>
        </Button>

        <Button
          variant="outline"
          size="sm"
          class="h-7 px-2.5 text-xs gap-1.5 border-zinc-800 bg-zinc-900/70 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300"
          @click="openScheduleDialog"
        >
          <Clock class="w-3.5 h-3.5 text-amber-400" />
          <span>{{ t('workspace.schedules') }}</span>
          <span
            v-if="schedules.length > 0"
            class="text-[10px] font-mono px-1 rounded bg-amber-500/15 text-amber-300"
          >
            {{ schedules.length }}
          </span>
        </Button>

        <Button size="sm" class="h-7 px-2.5 text-xs gap-1" @click="openCreateAt(pickNextEmptyRoomHex())">
          <Plus class="w-3.5 h-3.5" /> {{ t('workspace.addWorker') }}
        </Button>
      </div>
    </div>

    <!-- Main Body: [Left Group Chat] | [Center 3D Hex Tactical Map] | [Right Slide-In Agent Drawer] -->
    <div class="flex-1 flex min-h-0 overflow-hidden">
      <!-- LEFT DEDICATED GROUP CHAT PANEL -->
      <section
        class="w-80 md:w-[360px] lg:w-[410px] xl:w-[460px] h-full shrink-0 border-r border-zinc-800/80 flex flex-col min-h-0 overflow-hidden bg-zinc-950/85 relative"
      >
        <div class="h-10 px-3.5 border-b border-zinc-800/80 flex items-center justify-between gap-2 shrink-0 bg-zinc-950 relative">
          <div class="flex items-center gap-2 min-w-0">
            <MessageSquare class="w-3.5 h-3.5 text-amber-400 shrink-0" />
            <span class="text-xs font-semibold text-zinc-100 shrink-0">{{ t('workspace.chatTitle') }}</span>
            <Skeleton v-if="loadingWorkspace && messages.length === 0" class="h-3.5 w-5 shrink-0" />
            <span v-else class="text-[10px] font-mono text-zinc-500 tabular-nums shrink-0">{{ messages.length }}</span>

            <span
              v-if="chatHeaderLiveCounts.thinking > 0"
              class="inline-flex items-center gap-1 h-5 px-1.5 rounded border border-amber-500/30 bg-amber-500/10 text-[10px] leading-none text-amber-200 shrink-0"
            >
              <Loader2 class="w-2.5 h-2.5 text-amber-400 animate-spin shrink-0" />
              <span>{{ t('workspace.stateThinking') }}</span>
              <span class="font-mono font-semibold text-amber-300 tabular-nums">{{ chatHeaderLiveCounts.thinking }}</span>
            </span>

            <span
              v-if="chatHeaderLiveCounts.replying > 0"
              class="inline-flex items-center gap-1 h-5 px-1.5 rounded border border-emerald-500/35 bg-emerald-500/10 text-[10px] leading-none text-emerald-200 shrink-0"
            >
              <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse shrink-0" />
              <span>{{ t('workspace.stateReplying') }}</span>
              <span class="font-mono font-semibold text-emerald-300 tabular-nums">{{ chatHeaderLiveCounts.replying }}</span>
            </span>
          </div>
          <Skeleton v-if="loadingWorkspace && agents.length === 0" class="h-[21px] w-[101px] rounded" />
          <div v-else-if="agents.length > 0" class="flex items-center gap-1.5 text-[10px] font-mono">
            <button
              type="button"
              :aria-label="t('workspace.roundtableOrderTitle')"
              class="px-2 py-0.5 rounded border inline-flex items-center gap-1.5 transition-colors cursor-pointer focus:outline-none"
              :class="
                roundtableOrderOpen
                  ? 'border-amber-500/60 bg-amber-500/20 text-amber-200'
                  : seatedRoundtableAgents.length > 0
                    ? 'border-amber-500/35 bg-amber-500/10 text-amber-300 hover:border-amber-500/55 hover:bg-amber-500/15'
                    : 'border-zinc-800 bg-zinc-900 text-zinc-500 hover:border-zinc-700 hover:text-zinc-300'
              "
              @click="roundtableOrderOpen = !roundtableOrderOpen"
            >
              <SlidersHorizontal class="w-3 h-3 shrink-0" />
              <span>{{ t('workspace.roundtableSeatedBadge', { seated: seatedRoundtableAgents.length, total: agents.length }) }}</span>
            </button>
          </div>

          <!-- Per-Group-Chat Roundtable Responder Order Popover -->
          <div
            v-if="roundtableOrderOpen && agents.length > 0"
            class="absolute right-3 top-10 mt-1 z-40 w-80 max-w-[calc(100%-24px)] rounded-[5px] border border-zinc-800 bg-[#0c0c0f] shadow-[0_20px_50px_rgba(0,0,0,0.85)] overflow-hidden text-xs"
          >
            <div class="h-px w-full bg-gradient-to-r from-amber-400/75 via-amber-500/20 to-transparent" />
            <div class="px-3 py-2 border-b border-zinc-800/80 bg-zinc-900/75 flex items-center justify-between gap-2">
              <span class="font-semibold text-zinc-100 inline-flex items-center gap-1.5">
                <SlidersHorizontal class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                <span>{{ t('workspace.roundtableOrderTitle') }}</span>
              </span>
              <button
                type="button"
                :aria-label="t('common.close')"
                class="p-0.5 rounded text-zinc-500 hover:text-zinc-200 cursor-pointer focus:outline-none"
                @click="roundtableOrderOpen = false"
              >
                <X class="w-3.5 h-3.5" />
              </button>
            </div>

            <div class="divide-y divide-zinc-800/60 max-h-64 overflow-y-auto">
              <div
                v-for="(ag, idx) in orderedWorkspaceAgents"
                :key="ag.id"
                draggable="true"
                class="group/ord px-2.5 py-2 flex items-center justify-between gap-2 transition-colors cursor-grab active:cursor-grabbing"
                :class="[
                  draggingOrderAgentId === ag.id ? 'opacity-45' : '',
                  dragOverOrderAgentId === ag.id ? 'bg-amber-500/10' : 'hover:bg-zinc-900/80',
                ]"
                @dragstart="onOrderRowDragStart($event, ag.id)"
                @dragend="onOrderRowDragEnd"
                @dragover.prevent="dragOverOrderAgentId = ag.id"
                @dragleave="dragOverOrderAgentId === ag.id ? (dragOverOrderAgentId = null) : undefined"
                @drop="onOrderRowDrop($event, ag.id)"
              >
                <div class="flex items-center gap-1.5 min-w-0">
                  <GripVertical class="w-3.5 h-3.5 text-zinc-600 group-hover/ord:text-zinc-400 shrink-0" />
                  <span
                    class="w-4 h-4 rounded-[3px] border font-mono text-[10px] inline-flex items-center justify-center shrink-0 tabular-nums"
                    :class="
                      ag.id === firstOnlineSeatedAgentId
                        ? 'border-amber-500/45 bg-amber-500/15 text-amber-300 font-semibold'
                        : 'border-zinc-800 bg-zinc-900 text-zinc-400'
                    "
                  >
                    {{ idx + 1 }}
                  </span>
                  <ProviderGlyph :provider-id="ag.provider_id" class="w-3.5 h-3.5 shrink-0" />
                  <span class="text-zinc-200 truncate font-medium">{{ ag.display_name || ag.slug }}</span>
                  <span
                    v-if="ag.id === firstOnlineSeatedAgentId"
                    class="px-1.5 py-0.5 rounded-[3px] border border-amber-500/40 bg-amber-500/15 text-[10px] leading-none text-amber-300 shrink-0"
                  >
                    {{ t('workspace.roundtableFirstResponder') }}
                  </span>
                  <span
                    v-else-if="!workspaceTopology.blackboardAgentIds.has(ag.id)"
                    class="px-1.5 py-0.5 rounded-[3px] border border-zinc-800 bg-zinc-950 text-[10px] leading-none text-zinc-500 shrink-0"
                  >
                    {{ t('workspace.isolatedFocus') }}
                  </span>
                </div>

                <div class="flex items-center gap-0.5 shrink-0">
                  <button
                    type="button"
                    :aria-label="t('workspace.roundtableMoveUp')"
                    :disabled="idx === 0 || savingRoundtableOrder"
                    class="p-1 rounded text-zinc-500 hover:text-zinc-200 hover:bg-zinc-800 disabled:opacity-25 disabled:pointer-events-none cursor-pointer focus:outline-none"
                    @click.stop="moveRoundtableAgent(ag.id, -1)"
                  >
                    <ArrowUp class="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    :aria-label="t('workspace.roundtableMoveDown')"
                    :disabled="idx === orderedWorkspaceAgents.length - 1 || savingRoundtableOrder"
                    class="p-1 rounded text-zinc-500 hover:text-zinc-200 hover:bg-zinc-800 disabled:opacity-25 disabled:pointer-events-none cursor-pointer focus:outline-none"
                    @click.stop="moveRoundtableAgent(ag.id, 1)"
                  >
                    <ArrowDown class="w-3 h-3" />
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- Unified Room Chat Stream (Pure Group Chat, Zero Selected-Agent Clutter) -->
        <div ref="chatScrollRef" class="flex-1 min-h-0 overflow-y-auto [scrollbar-gutter:stable] overscroll-contain p-3.5 space-y-2.5">
          <div
            v-if="loadingWorkspace && messages.length === 0"
            aria-busy="true"
            class="min-h-full flex flex-col justify-end space-y-2.5"
          >
            <div class="h-[71px] rounded-md border border-amber-500/20 bg-amber-500/[0.03] p-3 flex flex-col justify-between shrink-0">
              <Skeleton class="h-3.5 w-24" />
              <Skeleton class="h-4 w-28" />
            </div>
            <div
              v-for="cb in 2"
              :key="`chat-skel-s-${cb}`"
              class="h-[71px] rounded-md border border-zinc-800/90 bg-zinc-900/55 p-3 flex flex-col justify-between shrink-0"
            >
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-1.5">
                  <Skeleton class="w-3.5 h-3.5 rounded-full shrink-0" />
                  <Skeleton class="h-3.5" :class="cb % 2 === 1 ? 'w-24' : 'w-20'" />
                </div>
                <Skeleton class="h-3.5 w-32" />
              </div>
              <Skeleton class="h-4" :class="cb % 2 === 1 ? 'w-11/12' : 'w-4/5'" />
            </div>
            <div
              v-for="cb2 in 2"
              :key="`chat-skel-m-${cb2}`"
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

          <div
            v-else-if="messages.length === 0 && orderedStreamingEntries.length === 0"
            class="h-full flex items-center justify-center p-4"
          >
            <span class="text-xs text-zinc-500 text-center">
              {{ t('workspace.emptyGroupChatHint') }}
            </span>
          </div>

          <template v-for="m in messages" :key="m.id">
            <!-- Agent-Initiated Confirmable Task Proposal Card -->
            <div
              v-if="m.meta?.card_type === 'task_proposal' && m.meta.proposal"
              class="rounded-xl border overflow-hidden text-xs transition-colors"
              :class="
                m.meta.proposal.state === 'pending'
                  ? 'border-amber-500/45 bg-zinc-900/75 shadow-[0_8px_24px_rgba(0,0,0,0.45)]'
                  : m.meta.proposal.state === 'executing'
                    ? 'border-amber-500/35 bg-zinc-900/65'
                    : m.meta.proposal.state === 'done'
                      ? 'border-emerald-500/35 bg-zinc-900/55'
                      : m.meta.proposal.state === 'blocked'
                        ? 'border-red-500/35 bg-zinc-900/60'
                        : 'border-zinc-800 bg-zinc-950/75 opacity-85'
              "
            >
              <div class="px-3 py-2 border-b border-zinc-800/80 bg-zinc-950/60 flex items-center justify-between gap-2 flex-wrap">
                <div class="flex items-center gap-1.5 min-w-0">
                  <Target class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  <span class="font-semibold text-zinc-100">{{ t('workspace.taskProposalCardLabel') }}</span>
                  <span
                    v-if="m.meta.proposal.state === 'pending'"
                    class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-amber-500/40 bg-amber-500/12 text-[10px] font-medium text-amber-300"
                  >
                    <span class="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" />
                    <span>{{ t('workspace.taskStatePending') }}</span>
                  </span>
                  <span
                    v-else-if="m.meta.proposal.state === 'executing'"
                    class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-amber-500/40 bg-amber-500/15 text-[10px] font-medium text-amber-200"
                  >
                    <span class="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse shrink-0" />
                    <span>{{ t('workspace.taskStateExecuting') }}</span>
                  </span>
                  <span
                    v-else-if="m.meta.proposal.state === 'done'"
                    class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-emerald-500/35 bg-emerald-500/12 text-[10px] font-medium text-emerald-300"
                  >
                    <Check class="w-2.5 h-2.5 shrink-0" />
                    <span>{{ t('workspace.statusDone') }}</span>
                  </span>
                  <span
                    v-else-if="m.meta.proposal.state === 'blocked'"
                    class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-red-500/40 bg-red-500/12 text-[10px] font-medium text-red-300"
                  >
                    <span>{{ t('workspace.statusBlocked') }}</span>
                  </span>
                  <span
                    v-else
                    class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-zinc-800 bg-zinc-900 text-[10px] font-medium text-zinc-400"
                  >
                    <X class="w-2.5 h-2.5 shrink-0" />
                    <span>{{ t('workspace.taskStateRejected') }}</span>
                  </span>
                </div>

                <div class="inline-flex items-center gap-1 text-[11px] font-mono text-zinc-400 min-w-0">
                  <button
                    v-if="
                      resolveAgentByRef(
                        m.meta.proposal.proposer_agent_id,
                        m.meta.proposal.proposer_slug,
                        m.meta.proposal.proposer_name,
                      )
                    "
                    type="button"
                    class="truncate hover:text-amber-300 transition-colors cursor-pointer focus:outline-none"
                    @click="
                      selectWorkspaceAgent(
                        resolveAgentByRef(
                          m.meta.proposal.proposer_agent_id,
                          m.meta.proposal.proposer_slug,
                          m.meta.proposal.proposer_name,
                        ),
                      )
                    "
                  >
                    {{ m.meta.proposal.proposer_name || m.meta.proposal.proposer_slug }}
                  </button>
                  <span v-else class="truncate">
                    {{ m.meta.proposal.proposer_name || m.meta.proposal.proposer_slug }}
                  </span>
                  <ArrowRight class="w-3 h-3 text-zinc-600 shrink-0" />
                  <button
                    v-if="
                      resolveAgentByRef(
                        m.meta.proposal.assignee_agent_id,
                        m.meta.proposal.assignee_slug,
                        m.meta.proposal.assignee_name,
                      )
                    "
                    type="button"
                    class="text-amber-200 hover:text-amber-100 font-sans font-medium truncate transition-colors cursor-pointer focus:outline-none"
                    @click="
                      selectWorkspaceAgent(
                        resolveAgentByRef(
                          m.meta.proposal.assignee_agent_id,
                          m.meta.proposal.assignee_slug,
                          m.meta.proposal.assignee_name,
                        ),
                      )
                    "
                  >
                    @{{ m.meta.proposal.assignee_name || m.meta.proposal.assignee_slug }}
                  </button>
                  <span v-else class="text-amber-200 font-sans font-medium truncate">
                    @{{ m.meta.proposal.assignee_name || m.meta.proposal.assignee_slug }}
                  </span>
                </div>
              </div>

              <div class="px-3 py-2.5 space-y-1.5">
                <div class="text-[13px] font-semibold text-zinc-100 leading-snug">
                  {{ m.meta.proposal.title }}
                </div>
                <div
                  v-if="m.meta.proposal.summary"
                  class="text-xs text-zinc-400 leading-relaxed whitespace-pre-wrap"
                >
                  {{ m.meta.proposal.summary }}
                </div>
                <div
                  v-if="
                    m.meta.proposal.instruction &&
                    m.meta.proposal.instruction !== m.meta.proposal.title &&
                    m.meta.proposal.instruction !== m.meta.proposal.summary
                  "
                  class="rounded-lg border border-zinc-800/80 bg-zinc-950/70 px-2.5 py-1.5 text-[11px] font-mono text-zinc-300 whitespace-pre-wrap leading-relaxed"
                >
                  {{ m.meta.proposal.instruction }}
                </div>
              </div>

              <div class="px-3 py-2 border-t border-zinc-800/75 bg-zinc-950/45">
                <template v-if="m.meta.proposal.state === 'pending'">
                  <div class="flex items-center justify-between gap-2 flex-wrap">
                    <span
                      v-if="m.meta.proposal.forced_human_confirm"
                      class="inline-flex items-center gap-1 text-[11px] text-amber-300"
                    >
                      <Shield class="w-3 h-3 shrink-0" />
                      <span>{{ t('workspace.taskConfirmRuleHuman') }}</span>
                    </span>
                    <span
                      v-else-if="m.meta.proposal.confirm_mode === 'agent'"
                      class="text-[11px] text-amber-300/90"
                    >
                      {{
                        t('workspace.taskConfirmWaitAgent', {
                          name: m.meta.proposal.confirm_agent_name || m.meta.proposal.confirm_agent_slug,
                        })
                      }}
                    </span>
                    <span
                      v-else-if="m.meta.proposal.confirm_mode === 'any_agent'"
                      class="text-[11px] text-zinc-400"
                    >
                      {{ t('workspace.taskConfirmWaitAnyAgent') }}
                    </span>
                    <span v-else class="text-[11px] text-zinc-400">
                      {{ t('workspace.taskConfirmWaitHuman') }}
                    </span>

                    <div class="flex items-center gap-1.5 shrink-0 ml-auto">
                      <button
                        type="button"
                        :disabled="decidingProposalId === m.id"
                        class="h-7 px-2.5 rounded-md border border-zinc-800 bg-zinc-900 hover:border-zinc-700 hover:text-zinc-100 text-zinc-400 inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-45"
                        @click="toggleRejectProposalInput(m.id)"
                      >
                        <X class="w-3 h-3" />
                        <span>{{ t('workspace.taskRejectBtn') }}</span>
                      </button>
                      <button
                        type="button"
                        :disabled="decidingProposalId === m.id"
                        class="h-7 px-2.5 rounded-md bg-amber-500 hover:bg-amber-400 text-zinc-950 font-medium inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-45"
                        @click="decideTaskProposal(m.id, 'approve')"
                      >
                        <Check class="w-3.5 h-3.5" />
                        <span>{{ t('workspace.taskApproveBtn') }}</span>
                      </button>
                    </div>
                  </div>

                  <div v-if="rejectingProposalId === m.id" class="mt-2 flex items-center gap-1.5">
                    <Input
                      v-model="rejectReasonDraft"
                      :placeholder="t('workspace.taskRejectReasonPlaceholder')"
                      class="h-7 text-xs bg-zinc-950 border-zinc-800 flex-1"
                      @keydown.enter.prevent="decideTaskProposal(m.id, 'reject', rejectReasonDraft)"
                      @keydown.esc.prevent="toggleRejectProposalInput(m.id)"
                    />
                    <button
                      type="button"
                      :disabled="decidingProposalId === m.id"
                      class="h-7 px-2.5 rounded-md border border-red-500/40 bg-red-500/15 hover:bg-red-500/25 text-red-200 text-xs font-medium transition-colors cursor-pointer shrink-0 disabled:opacity-45"
                      @click="decideTaskProposal(m.id, 'reject', rejectReasonDraft)"
                    >
                      {{ t('workspace.taskConfirmRejectBtn') }}
                    </button>
                  </div>
                </template>

                <div v-else class="flex items-center justify-between gap-2 flex-wrap text-[11px]">
                  <div class="text-zinc-400 min-w-0 space-y-0.5">
                    <div>
                      <span v-if="m.meta.proposal.state === 'rejected'" class="text-zinc-400">
                        {{ t('workspace.taskRejectedBy', { name: m.meta.proposal.decided_by_name || '-' }) }}
                      </span>
                      <span v-else class="text-zinc-300">
                        {{ t('workspace.taskApprovedBy', { name: m.meta.proposal.decided_by_name || '-' }) }}
                      </span>
                      <span v-if="m.meta.proposal.decision_note" class="text-zinc-500 ml-1.5">
                        {{ m.meta.proposal.decision_note }}
                      </span>
                    </div>
                    <div v-if="m.meta.proposal.error_note" class="text-red-300/90">
                      {{ m.meta.proposal.error_note }}
                    </div>
                  </div>

                  <button
                    v-if="m.meta.proposal.linked_task_id"
                    type="button"
                    class="inline-flex items-center gap-1 text-amber-300 hover:text-amber-200 transition-colors cursor-pointer shrink-0 ml-auto"
                    @click="openBlackboardDialog"
                  >
                    <Hexagon class="w-3 h-3 shrink-0" />
                    <span>{{ t('workspace.viewOnBlackboardBtn') }}</span>
                  </button>
                </div>
              </div>
            </div>

            <!-- Standard Conversation Bubble (Clean, Zero Forced Commit Buttons) -->
            <div
              v-else
              class="rounded-md border p-3 text-sm space-y-2"
              :class="
                m.sender_type === 'human' || m.sender_type === 'user'
                  ? 'border-amber-500/25 bg-amber-500/5'
                  : 'border-zinc-800/90 bg-zinc-900/65'
              "
            >
              <div class="flex items-center justify-between gap-2 text-xs text-zinc-500">
                <div class="flex items-center gap-1.5 flex-wrap min-w-0">
                  <button
                    v-if="resolveMessageAgent(m)"
                    type="button"
                    class="inline-flex items-center gap-1.5 min-w-0 rounded px-1 -ml-1 py-0.5 -my-0.5 transition-colors cursor-pointer focus:outline-none"
                    :class="
                      selectedAgentId === resolveMessageAgent(m)?.id
                        ? 'text-amber-300 bg-amber-500/12'
                        : 'text-zinc-200 hover:text-amber-300 hover:bg-zinc-800/80'
                    "
                    @click="selectWorkspaceAgent(resolveMessageAgent(m))"
                  >
                    <ProviderGlyph
                      :provider-id="resolveMessageProviderId(m)"
                      class="w-3.5 h-3.5 shrink-0 block"
                    />
                    <span class="font-medium truncate">{{ m.sender_name }}</span>
                  </button>
                  <template v-else>
                    <ProviderGlyph
                      v-if="m.sender_type === 'agent' || resolveMessageProviderId(m)"
                      :provider-id="resolveMessageProviderId(m)"
                      class="w-3.5 h-3.5 shrink-0 block"
                    />
                    <span class="font-medium text-zinc-200 truncate">{{ m.sender_name }}</span>
                  </template>
                  <span
                    v-if="m.meta?.source === 'terminal_sync'"
                    class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-950 border border-amber-500/30 text-amber-300 shrink-0"
                  >
                    <Terminal class="w-2.5 h-2.5" />
                    {{ t('workspace.terminalSync') }}
                  </span>
                  <span
                    v-else-if="m.meta?.turn_source === 'corridor_consult'"
                    class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 shrink-0"
                  >
                    {{ t('workspace.badgeCorridorConsult') }}
                  </span>
                  <span
                    v-else-if="m.meta?.turn_source === 'corridor_handoff'"
                    class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/10 border border-amber-500/35 text-amber-300 shrink-0"
                  >
                    {{ t('workspace.badgeCorridorTicket') }}
                  </span>
                </div>
                <span
                  v-if="resolveMessageProviderId(m) || m.meta?.model"
                  class="inline-flex items-center gap-1 font-mono text-[11px] text-zinc-400 shrink-0 max-w-[60%]"
                >
                  <span v-if="resolveMessageProviderId(m)" class="shrink-0">{{ resolveMessageProviderId(m) }}</span>
                  <span
                    v-if="resolveMessageProviderId(m) && m.meta?.model"
                    class="text-zinc-700 select-none shrink-0"
                  >/</span>
                  <span v-if="m.meta?.model" class="text-zinc-300 truncate">{{ m.meta.model }}</span>
                </span>
              </div>

              <!-- Persisted Tool-Call Trajectory Pills -->
              <div v-if="m.meta?.tool_calls?.length" class="flex flex-wrap gap-1">
                <span
                  v-for="(tc, tIdx) in m.meta.tool_calls.slice(0, 12)"
                  :key="tIdx"
                  class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-zinc-950/90 border border-zinc-800 text-[10.5px] font-mono text-zinc-300 max-w-full"
                >
                  <Wrench class="w-2.5 h-2.5 text-amber-400 shrink-0" />
                  <span class="text-amber-300/95 shrink-0">{{ summarizeToolCall(tc).name }}</span>
                  <span v-if="summarizeToolCall(tc).detail" class="text-zinc-500 truncate">
                    {{ summarizeToolCall(tc).detail }}
                  </span>
                </span>
              </div>

              <details
                v-if="m.meta?.thoughts"
                class="text-xs text-zinc-400 bg-zinc-950/70 rounded p-2 border border-zinc-800/70"
              >
                <summary class="cursor-pointer select-none">{{ t('workspace.thoughtProcess') }}</summary>
                <pre class="whitespace-pre-wrap mt-1.5 font-mono text-[11px]">{{ m.meta.thoughts }}</pre>
              </details>
              <ChatMarkdown :content="m.content" />
            </div>
          </template>

          <!-- Stage 2: Speaking / Tool-Running Streaming Reply Bubbles -->
          <div
            v-for="entry in speakingStreamingEntries"
            :key="entry.agentId"
            class="rounded-md border border-amber-500/35 p-3 text-sm space-y-2 bg-zinc-900/75"
          >
            <div class="flex items-center justify-between gap-2 text-xs text-zinc-500">
              <div class="flex items-center gap-1.5 min-w-0">
                <button
                  v-if="agents.find((a) => a.id === entry.agentId)"
                  type="button"
                  class="inline-flex items-center gap-1.5 min-w-0 rounded px-1 -ml-1 py-0.5 -my-0.5 transition-colors cursor-pointer focus:outline-none"
                  :class="
                    selectedAgentId === entry.agentId
                      ? 'text-amber-300 bg-amber-500/12'
                      : 'text-zinc-100 hover:text-amber-300 hover:bg-zinc-800/80'
                  "
                  @click="selectWorkspaceAgent(agents.find((a) => a.id === entry.agentId))"
                >
                  <ProviderGlyph
                    :provider-id="agents.find((a) => a.id === entry.agentId)?.provider_id || ''"
                    class="w-3.5 h-3.5 shrink-0 block"
                  />
                  <span class="font-medium truncate">
                    {{
                      agents.find((a) => a.id === entry.agentId)?.display_name ||
                      agents.find((a) => a.id === entry.agentId)?.slug ||
                      t('sessions.title')
                    }}
                  </span>
                </button>
                <template v-else>
                  <ProviderGlyph
                    :provider-id="agents.find((a) => a.id === entry.agentId)?.provider_id || ''"
                    class="w-3.5 h-3.5 shrink-0 block"
                  />
                  <span class="font-medium text-zinc-100 truncate">
                    {{ t('sessions.title') }}
                  </span>
                </template>
                <span
                  v-if="entry.buf.executionMode === 'shadow_fork'"
                  class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 shrink-0"
                >
                  <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse shrink-0" />
                  <span>{{ t('workspace.badgeCorridorConsult') }}</span>
                </span>
                <span
                  v-else
                  class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/12 border border-amber-500/30 text-amber-300 shrink-0"
                >
                  <span class="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse shrink-0" />
                  <span>
                    {{
                      entry.buf.text
                        ? t('workspace.streamingReplyBadge')
                        : t('workspace.stateToolRunning')
                    }}
                  </span>
                </span>
              </div>

              <span
                v-if="agents.find((a) => a.id === entry.agentId)?.provider_id || entry.buf.model"
                class="inline-flex items-center gap-1 font-mono text-[11px] text-zinc-400 shrink-0 max-w-[60%]"
              >
                <span v-if="agents.find((a) => a.id === entry.agentId)?.provider_id" class="shrink-0">
                  {{ agents.find((a) => a.id === entry.agentId)?.provider_id }}
                </span>
                <span
                  v-if="
                    agents.find((a) => a.id === entry.agentId)?.provider_id &&
                    (entry.buf.model || agents.find((a) => a.id === entry.agentId)?.model)
                  "
                  class="text-zinc-700 select-none shrink-0"
                >/</span>
                <span
                  v-if="entry.buf.model || agents.find((a) => a.id === entry.agentId)?.model"
                  class="text-zinc-300 truncate"
                >
                  {{ entry.buf.model || agents.find((a) => a.id === entry.agentId)?.model }}
                </span>
              </span>
            </div>

            <div v-if="entry.buf.tools?.length" class="flex flex-wrap gap-1">
              <span
                v-for="(tc, tIdx) in entry.buf.tools"
                :key="tIdx"
                class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-zinc-950 border border-amber-500/30 text-[10.5px] font-mono text-amber-200 max-w-full"
              >
                <Wrench class="w-2.5 h-2.5 text-amber-400 shrink-0" />
                <span class="shrink-0">{{ tc.name }}</span>
                <span v-if="tc.detail" class="text-zinc-400 truncate">{{ tc.detail }}</span>
              </span>
            </div>

            <div
              v-if="entry.buf.thoughts && !entry.buf.text"
              class="whitespace-pre-wrap text-xs text-zinc-400 font-mono bg-zinc-950/70 rounded p-2 border border-zinc-800/70 max-h-28 overflow-y-auto"
            >
              {{ entry.buf.thoughts }}
            </div>

            <ChatMarkdown v-if="entry.buf.text" :content="entry.buf.text" :streaming="true" />
          </div>

          <!-- Stage 1: Compact Thinking Capsule Cluster (Capped Height, Scales to 100+ Workers) -->
          <div v-if="thinkingCapsuleEntries.length > 0" class="pt-0.5 space-y-1.5">
            <div class="flex flex-wrap items-center gap-1.5">
              <button
                v-for="item in visibleThinkingCapsules"
                :key="`think-pill-${item.agentId}`"
                type="button"
                class="h-[26px] px-2 rounded-md border inline-flex items-center gap-1.5 text-xs transition-colors cursor-pointer focus:outline-none max-w-[186px]"
                :class="
                  selectedAgentId === item.agentId
                    ? 'border-amber-500/55 bg-amber-500/15 text-amber-200'
                    : 'border-zinc-800/95 bg-zinc-900/80 text-zinc-200 hover:border-amber-500/40 hover:text-amber-200 hover:bg-zinc-900'
                "
                @click="selectWorkspaceAgent(agents.find((a) => a.id === item.agentId))"
              >
                <ProviderGlyph
                  :provider-id="resolveStreamingAgentProvider(item.agentId)"
                  class="w-3.5 h-3.5 shrink-0 block"
                />
                <span class="font-medium truncate">
                  {{ resolveStreamingAgentLabel(item.agentId) }}
                </span>
                <span
                  class="inline-flex items-center gap-1 text-[10.5px] shrink-0"
                  :class="item.buf.executionMode === 'shadow_fork' ? 'text-emerald-300' : 'text-amber-300/95'"
                >
                  <Loader2 class="w-2.5 h-2.5 animate-spin shrink-0" />
                  <span>{{ t('workspace.stateThinking') }}</span>
                </span>
              </button>

              <TooltipProvider v-if="overflowThinkingCapsules.length > 0" :delay-duration="220">
                <Tooltip>
                  <TooltipTrigger as-child>
                    <button
                      type="button"
                      :aria-label="
                        thinkingOverflowOpen
                          ? t('workspace.collapseThinkingWorkers')
                          : t('workspace.moreThinkingWorkers', { count: overflowThinkingCapsules.length })
                      "
                      class="h-[26px] px-2 rounded-md border font-mono text-[11px] tabular-nums inline-flex items-center gap-1 transition-colors cursor-pointer focus:outline-none shrink-0"
                      :class="
                        thinkingOverflowOpen
                          ? 'border-amber-500/55 bg-amber-500/18 text-amber-200'
                          : 'border-amber-500/30 bg-amber-500/8 text-amber-300 hover:border-amber-500/50 hover:bg-amber-500/15'
                      "
                      @click="toggleThinkingOverflow"
                    >
                      <span>+{{ overflowThinkingCapsules.length }}</span>
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="top">
                    {{
                      thinkingOverflowOpen
                        ? t('workspace.collapseThinkingWorkers')
                        : t('workspace.moreThinkingWorkers', { count: overflowThinkingCapsules.length })
                    }}
                  </TooltipContent>
                </Tooltip>
              </TooltipProvider>
            </div>

            <!-- On-Demand Bounded Scrollable Tray for Overflow Thinking Workers -->
            <div
              v-if="thinkingOverflowOpen && overflowThinkingCapsules.length > 0"
              class="w-full min-w-0 max-h-36 overflow-y-auto [scrollbar-gutter:stable] rounded-lg border border-zinc-800/90 bg-zinc-950/90 p-2 flex flex-wrap gap-1.5"
            >
              <button
                v-for="item in overflowThinkingCapsules"
                :key="`think-over-${item.agentId}`"
                type="button"
                class="h-[24px] px-2 rounded border inline-flex items-center gap-1.5 text-[11px] transition-colors cursor-pointer focus:outline-none max-w-[190px]"
                :class="
                  selectedAgentId === item.agentId
                    ? 'border-amber-500/55 bg-amber-500/15 text-amber-200'
                    : 'border-zinc-800 bg-zinc-900/80 text-zinc-300 hover:border-amber-500/40 hover:text-amber-200'
                "
                @click="selectWorkspaceAgent(agents.find((a) => a.id === item.agentId))"
              >
                <ProviderGlyph
                  :provider-id="resolveStreamingAgentProvider(item.agentId)"
                  class="w-3 h-3 shrink-0 block"
                />
                <span class="truncate">
                  {{ resolveStreamingAgentLabel(item.agentId) }}
                </span>
                <span
                  class="inline-flex items-center gap-1 text-[10px] shrink-0"
                  :class="item.buf.executionMode === 'shadow_fork' ? 'text-emerald-300' : 'text-amber-300/95'"
                >
                  <Loader2 class="w-2.5 h-2.5 animate-spin shrink-0" />
                  <span>{{ t('workspace.stateThinking') }}</span>
                </span>
              </button>
            </div>
          </div>
        </div>

        <!-- Modern Two-Tier Unified Chat Composer -->
        <div
          ref="composerDockRef"
          class="px-3 pb-3 pt-2 shrink-0 bg-zinc-950 relative space-y-2"
        >
          <!-- Floating @ Mention Keyboard Autocomplete Menu -->
          <div
            v-if="mentionOpen && mentionCandidates.length > 0"
            class="absolute left-3 right-3 bottom-full mb-1.5 z-30 rounded-xl border border-zinc-800 bg-zinc-950/98 backdrop-blur-md shadow-[0_18px_42px_rgba(0,0,0,0.85)] divide-y divide-zinc-800/60 max-h-52 overflow-y-auto"
          >
            <button
              v-for="(cand, cIdx) in mentionCandidates"
              :key="cand.id"
              type="button"
              class="w-full text-left px-3 py-2 text-xs flex items-center justify-between gap-2 transition-colors cursor-pointer"
              :class="
                cIdx === mentionHighlightIdx
                  ? 'bg-amber-500/15 text-amber-100'
                  : 'text-zinc-200 hover:bg-zinc-900/90'
              "
              @mousedown.prevent="selectMentionCandidate(cand)"
            >
              <span class="inline-flex items-center gap-2 min-w-0">
                <span
                  class="w-1.5 h-1.5 rounded-full shrink-0"
                  :class="
                    cand.device_online !== false && cand.runtime_state !== 'offline'
                      ? 'bg-emerald-400'
                      : 'bg-zinc-600'
                  "
                />
                <ProviderGlyph :provider-id="cand.provider_id" class="w-3.5 h-3.5 shrink-0" />
                <span class="font-medium truncate">{{ cand.display_name || cand.slug }}</span>
              </span>
              <span class="text-[10px] font-mono text-zinc-500 shrink-0">@{{ cand.slug }}</span>
            </button>
          </div>

          <!-- Floating @Worker Skill Autocomplete & Picker Menu -->
          <div
            v-else-if="skillMenuOpen && composerSkillWorker"
            class="absolute left-3 right-3 bottom-full mb-1.5 z-30 rounded-xl border border-zinc-800 bg-zinc-950/98 backdrop-blur-md shadow-[0_18px_42px_rgba(0,0,0,0.85)] overflow-hidden"
          >
            <div class="px-3 py-1.5 border-b border-zinc-800/80 bg-zinc-900/85 flex items-center justify-between gap-2 text-[11px]">
              <span class="inline-flex items-center gap-1.5 text-zinc-200 font-medium min-w-0">
                <BookOpen class="w-3 h-3 text-amber-400 shrink-0" />
                <span class="truncate">
                  {{
                    t('workspace.workerSkillsMenuTitle', {
                      name: composerSkillWorker.display_name || composerSkillWorker.slug,
                    })
                  }}
                </span>
              </span>
              <div class="flex items-center gap-2 shrink-0">
                <span class="text-[10px] font-mono text-zinc-500">{{ t('workspace.workerSkillsFilterHint') }}</span>
                <button
                  type="button"
                  :aria-label="t('common.close')"
                  class="p-0.5 rounded text-zinc-500 hover:text-zinc-200 cursor-pointer shrink-0"
                  @click="
                    skillMenuOpen = false;
                    skillMenuManual = false
                  "
                >
                  <X class="w-3 h-3" />
                </button>
              </div>
            </div>

            <div
              v-if="loadingWorkerSkillsId === composerSkillWorker.id && skillCandidates.length === 0"
              aria-busy="true"
              class="divide-y divide-zinc-800/60"
            >
              <div v-for="sk in 3" :key="`csk-skel-${sk}`" class="px-3 py-2 space-y-1.5">
                <div class="flex items-center justify-between gap-2">
                  <div class="flex items-center gap-1.5">
                    <Skeleton class="h-3.5 w-24" />
                    <Skeleton class="h-3.5 w-10" />
                  </div>
                  <Skeleton class="h-3 w-20" />
                </div>
                <Skeleton class="h-3 w-4/5" />
              </div>
            </div>
            <div
              v-else-if="skillCandidates.length === 0"
              class="px-3 py-3 text-center text-[11px] text-zinc-500"
            >
              {{ t('workspace.noMatchingWorkerSkills') }}
            </div>
            <div v-else class="divide-y divide-zinc-800/60 max-h-52 overflow-y-auto">
              <button
                v-for="(sk, sIdx) in skillCandidates"
                :key="sk.slug"
                type="button"
                class="w-full text-left px-3 py-2 text-xs transition-colors cursor-pointer space-y-0.5"
                :class="
                  sIdx === skillHighlightIdx
                    ? 'bg-amber-500/15 text-amber-100'
                    : 'text-zinc-200 hover:bg-zinc-900/90'
                "
                @mousedown.prevent="selectSkillCandidate(sk)"
              >
                <div class="flex items-center justify-between gap-2">
                  <div class="flex items-center gap-1.5 min-w-0">
                    <span class="font-medium truncate">{{ displaySkillName(sk) }}</span>
                    <span
                      v-if="sk.is_builtin"
                      class="px-1.5 py-0.5 rounded-[3px] border border-amber-500/40 bg-amber-500/15 text-[10px] leading-none text-amber-300 shrink-0"
                    >
                      {{ t('workspace.skillBadgeCollab') }}
                    </span>
                    <span
                      v-else-if="sk.is_worker_local"
                      class="px-1.5 py-0.5 rounded-[3px] border border-emerald-500/35 bg-emerald-500/10 text-[10px] leading-none text-emerald-300 shrink-0"
                    >
                      {{ t('workspace.skillBadgeLocal') }}
                    </span>
                  </div>
                  <span class="text-[10px] font-mono text-amber-300/90 shrink-0">/{{ sk.slug }}</span>
                </div>
                <div v-if="displaySkillDesc(sk)" class="text-[11px] text-zinc-500 truncate">
                  {{ displaySkillDesc(sk) }}
                </div>
              </button>
            </div>
          </div>

          <!-- Floating Target Worker Permission Policy Menu -->
          <div
            v-else-if="composerPermMenuOpen && activeComposerPermissionWorker"
            class="absolute right-3 bottom-full mb-1.5 z-30 w-64 max-w-[calc(100%-24px)] rounded-xl border border-zinc-800 bg-zinc-950/98 backdrop-blur-md shadow-[0_18px_42px_rgba(0,0,0,0.85)] overflow-hidden text-xs"
          >
            <div class="px-3 py-1.5 border-b border-zinc-800/80 bg-zinc-900/80 flex items-center justify-between gap-2 text-[11px]">
              <span class="inline-flex items-center gap-1.5 text-zinc-200 font-medium truncate">
                <Shield class="w-3 h-3 text-amber-400 shrink-0" />
                <span class="truncate">{{ activeComposerPermissionWorker.display_name || activeComposerPermissionWorker.slug }}</span>
              </span>
              <span class="text-[10px] text-zinc-500 shrink-0">{{ t('permission.label') }}</span>
            </div>
            <div class="p-1 space-y-0.5">
              <button
                v-for="opt in permissionOptions"
                :key="opt.value"
                type="button"
                class="w-full text-left px-2.5 py-1.5 rounded-lg transition-colors cursor-pointer flex items-start justify-between gap-2"
                :class="
                  (activeComposerPermissionWorker.permission_mode || 'default') === opt.value
                    ? 'bg-amber-500/12 text-amber-100'
                    : 'text-zinc-300 hover:bg-zinc-900'
                "
                @click="selectComposerPermissionMode(opt.value)"
              >
                <div class="min-w-0 space-y-0.5">
                  <div class="font-medium">{{ opt.label }}</div>
                  <div class="text-[11px] text-zinc-500 leading-snug">{{ opt.desc }}</div>
                </div>
                <Check
                  v-if="(activeComposerPermissionWorker.permission_mode || 'default') === opt.value"
                  class="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5"
                />
              </button>
            </div>
          </div>

          <div
            v-if="composerError"
            class="rounded-lg border border-red-500/35 bg-red-950/30 px-2.5 py-1.5 text-[11px] text-red-300 flex items-center justify-between gap-2"
          >
            <span>{{ composerError }}</span>
            <button type="button" class="text-red-300/80 hover:text-red-200 cursor-pointer" @click="composerError = ''">
              <X class="w-3 h-3" />
            </button>
          </div>

          <input
            ref="attachmentInputRef"
            type="file"
            accept="image/*,.pdf,.txt,.md,.csv,.json,.yaml,.yml,.log"
            multiple
            class="hidden"
            @change="onAttachmentFileChange"
          />

          <TooltipProvider :delay-duration="220">
            <!-- Single-Surface Modern Chat Composer -->
            <form
              class="rounded-2xl border border-zinc-800/95 bg-[#0b0b0e] focus-within:border-amber-500/45 focus-within:bg-[#0d0d11] transition-colors shadow-[0_2px_10px_rgba(0,0,0,0.35)]"
              @submit.prevent="sendMessage"
            >
                <!-- Pending Attachment Chips -->
                <div
                  v-if="pendingAttachments.length > 0 || uploadingAttachment"
                  class="px-3 pt-2.5 pb-0.5 flex flex-wrap items-center gap-1.5"
                >
                  <div
                    v-for="att in pendingAttachments"
                    :key="att.id"
                    class="inline-flex items-center gap-1.5 pl-1.5 pr-2 py-1 rounded-lg border border-zinc-800 bg-zinc-900/90 text-[11px] font-mono text-zinc-200 max-w-full"
                  >
                    <img
                      v-if="att.previewUrl"
                      :src="att.previewUrl"
                      :alt="att.name"
                      class="w-5 h-5 rounded object-cover border border-zinc-700/80 shrink-0"
                    />
                    <Paperclip v-else class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                    <span class="truncate max-w-44">{{ att.name }}</span>
                    <button
                      type="button"
                      :aria-label="t('common.remove')"
                      class="text-zinc-500 hover:text-zinc-200 cursor-pointer shrink-0"
                      @click="removePendingAttachment(att.id)"
                    >
                      <X class="w-3 h-3" />
                    </button>
                  </div>
                  <div
                    v-if="uploadingAttachment"
                    aria-busy="true"
                    class="inline-flex items-center gap-1.5 pl-1.5 pr-2.5 py-1 rounded-lg border border-zinc-800 bg-zinc-900/90"
                  >
                    <Skeleton class="w-5 h-5 rounded shrink-0" />
                    <Skeleton class="h-3 w-24" />
                  </div>
                </div>

                <!-- Spacious Borderless Multi-Line Textarea -->
                <textarea
                  ref="composerTextareaRef"
                  v-model="chatInput"
                  rows="1"
                  :placeholder="t('workspace.chatPlaceholder')"
                  class="w-full bg-transparent px-3 pt-2.5 pb-1.5 text-[13px] leading-relaxed text-zinc-100 placeholder:text-zinc-500 focus:outline-none resize-none min-h-[42px] max-h-[148px] overflow-y-hidden block"
                  @input="onComposerInput"
                  @click="updateMentionAutocomplete"
                  @keydown="onComposerKeydown"
                  @paste="onComposerPaste"
                />

                <!-- Integrated Bottom Action Bar -->
                <div class="px-2 pb-2 pt-0.5 flex items-center justify-between gap-2">
                  <div class="flex items-center gap-1 min-w-0">
                    <Tooltip>
                      <TooltipTrigger as-child>
                        <button
                          type="button"
                          :aria-label="t('workspace.uploadAttachmentTitle')"
                          :disabled="uploadingAttachment"
                          class="w-7 h-7 rounded-lg text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/80 disabled:opacity-40 flex items-center justify-center shrink-0 transition-colors cursor-pointer"
                          @click="attachmentInputRef?.click()"
                        >
                          <Plus class="w-4 h-4" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="top">
                        {{ t('workspace.uploadAttachmentTitle') }}
                      </TooltipContent>
                    </Tooltip>

                    <Tooltip v-if="loadingWorkspace || orderedWorkspaceAgents.length > 0">
                      <TooltipTrigger as-child>
                        <button
                          type="button"
                          :aria-label="t('workspace.mentionWorkerTip')"
                          :disabled="loadingWorkspace && orderedWorkspaceAgents.length === 0"
                          class="w-7 h-7 rounded-lg flex items-center justify-center shrink-0 transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-default"
                          :class="
                            mentionOpen
                              ? 'bg-amber-500/15 text-amber-200'
                              : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/80'
                          "
                          @click="triggerQuickMentionMenu"
                        >
                          <AtSign class="w-3.5 h-3.5" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="top">
                        {{ t('workspace.mentionWorkerTip') }}
                      </TooltipContent>
                    </Tooltip>

                    <Skeleton
                      v-if="loadingWorkspace && !composerSkillWorker"
                      class="h-7 w-[79px] rounded-lg shrink-0"
                    />
                    <button
                      v-else-if="composerSkillWorker"
                      type="button"
                      class="h-7 px-2 rounded-lg inline-flex items-center gap-1.5 text-xs transition-colors cursor-pointer shrink-0"
                      :class="
                        skillMenuOpen
                          ? 'bg-amber-500/15 text-amber-200'
                          : 'text-zinc-300 hover:text-zinc-100 hover:bg-zinc-800/80'
                      "
                      @click="toggleComposerSkillMenu"
                    >
                      <BookOpen class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                      <span>{{ t('workspace.skillsShort') }}</span>
                      <ChevronDown class="w-3 h-3 text-zinc-500 shrink-0" />
                    </button>

                    <button
                      v-if="loadingWorkspace || composerSkillWorker"
                      type="button"
                      :disabled="loadingWorkspace && !composerSkillWorker"
                      class="h-7 px-2 rounded-lg inline-flex items-center gap-1 text-xs transition-colors cursor-pointer shrink-0 disabled:opacity-50 disabled:cursor-default"
                      :class="
                        hasObjectiveSkillInDraft
                          ? 'bg-amber-500/15 text-amber-200 font-medium'
                          : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/80'
                      "
                      @click="quickInsertObjectiveSkill"
                    >
                      <Target class="w-3.5 h-3.5 text-amber-400/90 shrink-0" />
                      <span>{{ t('workspace.objectiveSkillName') }}</span>
                    </button>
                  </div>

                  <div class="flex items-center gap-1.5 shrink-0">
                    <button
                      v-if="activeComposerPermissionWorker"
                      type="button"
                      class="h-7 px-2 rounded-lg inline-flex items-center gap-1 text-xs transition-colors cursor-pointer"
                      :class="
                        composerPermMenuOpen
                          ? 'bg-zinc-800 text-zinc-100'
                          : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/80'
                      "
                      @click="toggleComposerPermMenu"
                    >
                      <Shield
                        class="w-3.5 h-3.5 shrink-0"
                        :class="
                          activeComposerPermissionWorker.permission_mode === 'plan'
                            ? 'text-emerald-400'
                            : activeComposerPermissionWorker.permission_mode === 'bypassPermissions'
                              ? 'text-amber-400'
                              : 'text-amber-300/80'
                        "
                      />
                      <span>{{ activeComposerPermLabel }}</span>
                      <ChevronDown class="w-3 h-3 text-zinc-500 shrink-0" />
                    </button>
                    <span
                      v-else-if="composerTargetedAgents.length > 1"
                      class="inline-flex items-center gap-1 px-2 h-7 rounded-lg text-[11px] text-amber-300/90 select-none"
                    >
                      <span>{{ t('workspace.parallelTrunkHint') }}</span>
                      <span class="px-1 py-0.5 rounded bg-amber-500/15 font-mono text-[10px] leading-none tabular-nums">
                        {{ composerTargetedAgents.length }}
                      </span>
                    </span>

                    <Tooltip>
                      <TooltipTrigger as-child>
                        <button
                          type="submit"
                          :aria-label="t('workspace.send')"
                          :disabled="!canSubmitComposer"
                          class="w-7 h-7 rounded-full flex items-center justify-center shrink-0 transition-all"
                          :class="
                            canSubmitComposer
                              ? 'bg-amber-400 text-zinc-950 hover:bg-amber-300 shadow-[0_0_14px_rgba(251,191,36,0.28)] cursor-pointer'
                              : 'bg-zinc-800/85 text-zinc-500 cursor-not-allowed'
                          "
                        >
                          <ArrowUp class="w-4 h-4 stroke-[2.3]" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="top">
                        {{ t('workspace.sendMessageTip') }}
                      </TooltipContent>
                    </Tooltip>
                  </div>
                </div>
              </form>
          </TooltipProvider>
        </div>
      </section>

      <!-- CENTER FULL-STAGE 3D HEXAGONAL WORKSPACE -->
      <div class="flex-1 bg-[#0a0a0b] flex flex-col min-w-0 min-h-0 relative overflow-hidden">
        <!-- Division-Style Frameless Translucent Top-Left Blackboard HUD -->
        <button
          type="button"
          :aria-label="t('workspace.editBlackboard')"
          class="absolute top-3.5 left-3.5 z-10 max-w-[260px] sm:max-w-[330px] text-left px-3 py-2 rounded bg-zinc-950/65 hover:bg-zinc-950/90 border border-zinc-800/70 hover:border-amber-500/40 focus:outline-none focus-visible:outline-none backdrop-blur-sm transition-colors cursor-pointer group select-none"
          @click="openBlackboardDialog"
        >
          <div class="flex items-center gap-1.5 text-xs">
            <span class="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" />
            <span class="font-medium text-zinc-200 group-hover:text-amber-300 transition-colors">{{ t('workspace.blackboard') }}</span>
            <span
              v-if="totalBlockedCount > 0"
              class="px-1.5 py-0.5 rounded font-mono text-[10px] bg-amber-500/20 border border-amber-500/45 text-amber-200 animate-pulse"
            >
              {{ t('workspace.bbBlockedCountShort', { count: totalBlockedCount }) }}
            </span>
            <ChevronRight class="w-3.5 h-3.5 text-zinc-500 group-hover:text-amber-400 ml-auto transition-colors shrink-0" />
          </div>

          <div
            v-if="loadingWorkspace && objectives.length === 0 && tasks.length === 0"
            aria-busy="true"
            class="mt-1 h-[16.5px] flex items-center"
          >
            <Skeleton class="h-3.5 w-[90px]" />
          </div>
          <div v-else-if="hudVisibleObjectives.length > 0" class="mt-1.5 space-y-1">
            <div
              v-for="row in hudVisibleObjectives"
              :key="row.id"
              class="flex items-center justify-between gap-2 text-[11px] leading-snug"
            >
              <div class="flex items-center gap-1.5 min-w-0">
                <span
                  class="w-1.5 h-1.5 rounded-full shrink-0"
                  :class="
                    row.blockedCount > 0
                      ? 'bg-amber-400 animate-pulse'
                      : row.activeCount > 0
                        ? 'bg-amber-300'
                        : row.totalCount > 0 && row.doneCount === row.totalCount
                          ? 'bg-emerald-400'
                          : 'bg-zinc-600'
                  "
                />
                <span class="text-zinc-300 group-hover:text-zinc-100 truncate">{{ row.title }}</span>
              </div>
              <span
                v-if="row.blockedCount > 0"
                class="text-[10px] font-mono text-amber-300 shrink-0"
              >
                {{ t('workspace.statusBlocked') }}
              </span>
              <span
                v-else-if="row.totalCount > 0"
                class="text-[10px] font-mono shrink-0"
                :class="row.doneCount === row.totalCount ? 'text-emerald-400' : 'text-zinc-500'"
              >
                {{ row.doneCount }}/{{ row.totalCount }}
              </span>
            </div>
            <div
              v-if="hudOverflowObjectiveCount > 0"
              class="text-[10px] font-mono text-zinc-500 pl-3"
            >
              +{{ hudOverflowObjectiveCount }}
            </div>
          </div>
          <div
            v-else-if="completedObjectiveCount > 0"
            class="mt-1 text-[11px] text-zinc-500 group-hover:text-zinc-400"
          >
            {{ t('workspace.bbAllObjectivesDone', { count: completedObjectiveCount }) }}
          </div>
          <div
            v-else
            class="mt-1 text-[11px] text-zinc-500 group-hover:text-zinc-400"
          >
            {{ t('workspace.bbHudEmptyHint') }}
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
                <span class="text-[10px] font-mono uppercase tracking-wider text-amber-400">{{ t('workspace.workerLanded') }}</span>
                <span class="font-semibold text-zinc-100 truncate">{{ spawnBanner.name }}</span>
                <span class="text-[10px] font-mono text-zinc-500">{{ spawnBanner.hexQ }}, {{ spawnBanner.hexR }}</span>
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
          :pulses="activeCorridorPulses"
          :queued-trunk-counts="trunkQueueCounts"
          :selected-agent-id="selectedAgent?.id || null"
          :selected-slot="activeSlotCoord"
          :selected-corridor-id="activeCorridorId"
          @agent-click="selectWorkspaceAgent"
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

        <!-- Division-Style Bottom Tactical Hex Action Bar -->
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
            class="absolute bottom-3.5 left-3 right-3 z-20 flex flex-col items-center gap-1.5 pointer-events-none"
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
                  <span class="font-medium text-zinc-200 shrink-0">{{ t('workspace.emptySlot') }}</span>
                  <span class="px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-[10px] font-mono text-zinc-400 shrink-0">
                    {{ activeHexAction.q }}, {{ activeHexAction.r }}
                  </span>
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
                  <span>{{ t('workspace.addWorker') }}</span>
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
                  <span>{{ placingCorridor ? t('workspace.placingCorridor') : t('workspace.placeCorridor') }}</span>
                  <kbd class="text-[10px] font-mono px-1 rounded bg-zinc-950/60 text-amber-400">C</kbd>
                </Button>
              </template>

              <template v-else>
                <div class="flex items-center gap-1.5 pr-2 border-r border-zinc-800 shrink-0">
                  <Route class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  <template v-if="renamingCorridor">
                    <Input
                      v-model="corridorLabelDraft"
                      :placeholder="t('workspace.corridorNamePlaceholder')"
                      class="h-6 w-36 text-xs px-2 bg-zinc-900 border-amber-500/50 shrink-0"
                      @keydown.enter.prevent="saveCorridorRename"
                      @keydown.esc.prevent="renamingCorridor = false"
                    />
                    <button
                      type="button"
                      :aria-label="t('common.save')"
                      class="p-1 rounded text-emerald-400 hover:bg-zinc-800 shrink-0 cursor-pointer"
                      @click="saveCorridorRename"
                    >
                      <Check class="w-3.5 h-3.5" />
                    </button>
                  </template>
                  <template v-else>
                    <span class="font-medium text-amber-300 max-w-36 truncate shrink-0">{{ activeHexAction.corridor.label || t('workspace.corridorNode') }}</span>
                    <span class="px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-[10px] font-mono text-zinc-400 shrink-0">
                      {{ activeHexAction.q }}, {{ activeHexAction.r }}
                    </span>
                    <button
                      type="button"
                      :aria-label="t('workspace.renameCorridorTitle')"
                      class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800 transition-colors shrink-0 cursor-pointer"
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
                  <span>{{ t('workspace.convertToWorker') }}</span>
                </Button>

                <Button
                  variant="outline"
                  size="sm"
                  class="h-7 px-2 text-xs gap-1 shrink-0 text-red-400 border-zinc-800 hover:bg-red-950/30 hover:text-red-300"
                  @click="removeActiveCorridor"
                >
                  <Trash2 class="w-3 h-3 shrink-0" />
                  <span>{{ t('common.remove') }}</span>
                </Button>
              </template>

              <button
                type="button"
                :aria-label="t('common.close')"
                class="p-1 rounded text-zinc-500 hover:text-zinc-200 hover:bg-zinc-800 transition-colors shrink-0 cursor-pointer"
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

      <!-- RIGHT SLIDE-IN SELECTED AGENT DRAWER -->
      <Transition
        enter-active-class="transition-all duration-200 ease-out"
        enter-from-class="opacity-0 translate-x-6"
        enter-to-class="opacity-100 translate-x-0"
        leave-active-class="transition-all duration-150 ease-in"
        leave-from-class="opacity-100 translate-x-0"
        leave-to-class="opacity-0 translate-x-6"
      >
        <aside
          v-if="selectedAgent"
          class="w-80 md:w-[360px] lg:w-[400px] xl:w-[430px] h-full shrink-0 border-l border-zinc-800/85 bg-zinc-950 flex flex-col min-h-0 overflow-hidden text-xs z-20"
        >
          <!-- Drawer Header: Spacious Worker Identity, Status, Controls & 3-Tab Switcher -->
          <div
            class="px-3.5 pt-2.5 pb-2.5 border-b space-y-2 shrink-0 transition-colors"
            :class="
              recentlySpawnedId === selectedAgent.id
                ? 'border-amber-500/60 bg-amber-500/10'
                : 'border-zinc-800/85 bg-zinc-950'
            "
          >
            <!-- Row 1: Full Name + Inline Rename + Runtime State | Stop / Delete / Close -->
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-2 min-w-0">
                <ProviderGlyph :provider-id="selectedAgent.provider_id" class="w-4 h-4 shrink-0" />
                <div v-if="renamingSelected" class="inline-flex items-center gap-1 min-w-0 flex-1">
                  <Input
                    v-model="renameSelectedDraft"
                    class="h-6 text-xs px-2 bg-zinc-900 border-amber-500/50"
                    :placeholder="t('sessions.workerName')"
                    @keydown.enter.prevent="saveSelectedRename"
                    @keydown.esc.prevent="renamingSelected = false"
                  />
                  <button
                    type="button"
                    :aria-label="t('common.save')"
                    class="p-1 rounded text-emerald-400 hover:bg-zinc-800 cursor-pointer shrink-0"
                    :disabled="savingSelectedRename"
                    @click="saveSelectedRename"
                  >
                    <Check class="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    :aria-label="t('common.cancel')"
                    class="p-1 rounded text-zinc-400 hover:bg-zinc-800 cursor-pointer shrink-0"
                    @click="renamingSelected = false"
                  >
                    <X class="w-3.5 h-3.5" />
                  </button>
                </div>
                <template v-else>
                  <span class="font-semibold text-sm text-zinc-100 truncate">
                    {{ selectedAgent.display_name || selectedAgent.slug }}
                  </span>
                  <button
                    type="button"
                    :aria-label="t('sessions.renameWorker')"
                    class="p-1 rounded text-zinc-500 hover:text-amber-400 hover:bg-zinc-900 transition-colors shrink-0 cursor-pointer"
                    @click="startRenameSelected"
                  >
                    <Pencil class="w-3 h-3" />
                  </button>
                </template>
                <Badge :variant="selectedAgent.device_online ? 'default' : 'outline'" class="text-[10px] h-4.5 shrink-0">
                  {{ formatAgentRuntimeState(selectedAgent.runtime_state) }}
                </Badge>
              </div>

              <div class="flex items-center gap-1 shrink-0">
                <Button
                  v-if="selectedAgent.runtime_state === 'thinking' || selectedAgent.runtime_state === 'tool_running'"
                  variant="destructive"
                  size="sm"
                  class="h-6 px-2 text-[11px] gap-1"
                  @click="cancelTurn(selectedAgent.id)"
                >
                  <Square class="w-2.5 h-2.5" /> {{ t('workspace.stopTurn') }}
                </Button>
                <button
                  type="button"
                  :aria-label="t('workspace.removeSeatTitle')"
                  class="p-1 rounded text-zinc-500 hover:text-red-400 hover:bg-zinc-900 transition-colors cursor-pointer"
                  @click="removeAgent(selectedAgent.id)"
                >
                  <Trash2 class="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  :aria-label="t('common.close')"
                  class="p-1 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 transition-colors cursor-pointer"
                  @click="
                    selectedAgentId = null;
                    renamingSelected = false
                  "
                >
                  <X class="w-4 h-4" />
                </button>
              </div>
            </div>

            <!-- Row 2: Handle, Topology Badges & Compact Copy Resume Session Chip -->
            <div class="flex items-center justify-between gap-1.5 flex-wrap text-[11px] font-mono text-zinc-400">
              <div class="flex items-center gap-1.5 flex-wrap min-w-0">
                <span class="text-zinc-400 shrink-0">@{{ selectedAgent.slug }}</span>
                <span
                  class="text-[10px] font-sans px-1.5 py-0.5 rounded border shrink-0"
                  :class="
                    selectedAgentInRoundtable
                      ? 'border-amber-500/35 bg-amber-500/10 text-amber-300'
                      : 'border-zinc-800 bg-zinc-900 text-zinc-400'
                  "
                >
                  {{ selectedAgentInRoundtable ? t('workspace.connectedRoundtable') : t('workspace.isolatedFocus') }}
                </span>
                <span
                  v-if="selectedAgentPeerCount > 0"
                  class="text-[10px] px-1.5 py-0.5 rounded border border-zinc-800 bg-zinc-900 text-emerald-400/90 shrink-0"
                >
                  {{ t('workspace.reachablePeersShort', { count: selectedAgentPeerCount }) }}
                </span>
                <span
                  v-if="selectedAgentQueueCount > 0"
                  class="text-[10px] px-1.5 py-0.5 rounded border border-amber-500/45 bg-amber-500/15 text-amber-200 animate-pulse shrink-0"
                >
                  {{ t('workspace.trunkQueuedShort', { count: selectedAgentQueueCount }) }}
                </span>
              </div>

              <button
                v-if="selectedAgent.external_session_id"
                type="button"
                class="shrink-0 px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 hover:border-amber-500/40 text-zinc-400 hover:text-amber-300 transition-colors inline-flex items-center gap-1 text-[11px] cursor-pointer"
                @click="copyResumeCommand"
              >
                <Check v-if="copiedResumeId" class="w-3 h-3 text-emerald-400" />
                <Copy v-else class="w-3 h-3" />
                <span>
                  {{
                    copiedResumeId
                      ? t('common.copied')
                      : t('workspace.resumeSessionChip', { id: shortSessionId(selectedAgent.external_session_id, 6) })
                  }}
                </span>
              </button>
              <span v-else class="font-sans text-[10.5px] text-zinc-500 shrink-0">
                {{ t('workspace.pendingActivation') }}
              </span>
            </div>

            <!-- Row 3: Permission Policy, Device/Working Dir, Git Branch & Station Actions -->
            <div class="flex items-center justify-between gap-1.5 flex-wrap">
              <div class="flex items-center gap-1.5 flex-wrap min-w-0">
                <label class="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-zinc-800 bg-zinc-900/90 hover:border-amber-500/40 text-zinc-300 shrink-0 cursor-pointer">
                  <Shield
                    class="w-3 h-3 shrink-0"
                    :class="
                      selectedAgent.permission_mode === 'plan'
                        ? 'text-emerald-400'
                        : selectedAgent.permission_mode === 'bypassPermissions'
                          ? 'text-amber-400'
                          : 'text-amber-300/80'
                    "
                  />
                  <select
                    :value="selectedAgent.permission_mode || 'default'"
                    class="bg-transparent text-[11px] text-zinc-200 focus:outline-none cursor-pointer"
                    @change="updateSelectedPermissionMode(($event.target as HTMLSelectElement).value)"
                  >
                    <option
                      v-for="opt in permissionOptions"
                      :key="opt.value"
                      :value="opt.value"
                      class="bg-zinc-950 text-zinc-200"
                    >
                      {{ opt.label }}
                    </option>
                  </select>
                </label>

                <Skeleton
                  v-if="loadingGitStatus && !workerGitStatus && selectedAgent.working_dir"
                  class="h-[21px] w-14"
                />
                <button
                  v-else-if="workerGitStatus?.is_git"
                  type="button"
                  class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border font-mono text-[11px] transition-colors shrink-0 cursor-pointer"
                  :class="
                    workerGitStatus.changed_count > 0
                      ? 'border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20'
                      : 'border-zinc-800 bg-zinc-900 text-emerald-400/90 hover:border-zinc-700'
                  "
                  @click="switchInspectorTab('changes')"
                >
                  <GitBranch class="w-3 h-3 shrink-0" />
                  <span>{{ workerGitStatus.branch }}</span>
                  <span
                    v-if="workerGitStatus.changed_count > 0"
                    class="px-1 rounded bg-amber-500/20 text-[10px] text-amber-200 tabular-nums"
                  >
                    +{{ workerGitStatus.changed_count }}
                  </span>
                </button>
              </div>

              <div class="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  class="px-2 py-0.5 rounded border border-zinc-800 bg-zinc-900 hover:border-amber-500/45 text-zinc-300 hover:text-amber-300 transition-colors inline-flex items-center gap-1 text-[11px] cursor-pointer"
                  @click="mentionSelectedAgentInGroupChat"
                >
                  <AtSign class="w-3 h-3 text-amber-400/90" />
                  <span>{{ t('workspace.agentMentionInGroup') }}</span>
                </button>
                <button
                  type="button"
                  class="px-2 py-0.5 rounded border border-zinc-800 bg-zinc-900 hover:border-amber-500/45 text-zinc-300 hover:text-amber-300 transition-colors inline-flex items-center gap-1 text-[11px] cursor-pointer"
                  @click="openRebindDialog"
                >
                  <ArrowLeftRight class="w-3 h-3" />
                  <span>{{ t('workspace.rebindShort') }}</span>
                </button>
                <button
                  type="button"
                  class="px-2 py-0.5 rounded border border-zinc-800 bg-zinc-900 hover:border-zinc-700 text-zinc-300 transition-colors inline-flex items-center gap-1 text-[11px] cursor-pointer"
                  @click="openAgentSkills"
                >
                  <BookOpen class="w-3 h-3" />
                  <span>{{ t('workspace.skillsShort') }}</span>
                </button>
              </div>
            </div>

            <!-- Working Directory Strip -->
            <div
              v-if="selectedAgent.working_dir"
              class="flex items-center justify-between gap-1.5 px-2 py-1 rounded border border-zinc-800/90 bg-zinc-900/50 font-mono text-[11px]"
            >
              <button
                type="button"
                class="flex items-center gap-1.5 min-w-0 text-left text-zinc-300 hover:text-amber-300 transition-colors cursor-pointer"
                @click="switchInspectorTab('files')"
              >
                <Folder class="w-3 h-3 text-amber-400/85 shrink-0" />
                <span v-if="hasMultipleWorkspaceDevices && selectedAgentDevice" class="text-zinc-500 shrink-0">
                  {{ selectedAgentDevice.name }}:
                </span>
                <span class="truncate">{{ formatCompactPath(selectedAgent.working_dir, 2) }}</span>
              </button>
              <div class="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  :aria-label="t('workspace.copyFullPath')"
                  class="p-0.5 rounded text-zinc-400 hover:text-amber-300 cursor-pointer"
                  @click="copyCurrentWorkerPath(inspectorTab === 'files' && browsePath ? browsePath : selectedAgent.working_dir)"
                >
                  <Check v-if="copiedFilePath" class="w-3 h-3 text-emerald-400" />
                  <Copy v-else class="w-3 h-3" />
                </button>
                <button
                  type="button"
                  :aria-label="t('workspace.refreshDir')"
                  class="p-0.5 rounded text-zinc-400 hover:text-amber-300 cursor-pointer"
                  @click="refreshInspector"
                >
                  <RefreshCw
                    class="w-3 h-3"
                    :class="{ 'animate-spin': loadingDrawerTasks || loadingFiles || loadingGitStatus || loadingGitDiff }"
                  />
                </button>
              </div>
            </div>

            <!-- 3-Segment Sub-View Switcher: Tasks (Default) | Files | Changes -->
            <div class="grid grid-cols-3 gap-1 p-0.5 rounded-md bg-zinc-900 border border-zinc-800">
              <button
                type="button"
                class="py-1 rounded text-[11px] font-medium flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
                :class="
                  inspectorTab === 'tasks'
                    ? 'bg-zinc-800 text-amber-300'
                    : 'text-zinc-400 hover:text-zinc-200'
                "
                @click="switchInspectorTab('tasks')"
              >
                <ListTodo class="w-3 h-3 shrink-0" />
                <span>{{ t('workspace.agentDrawerTasksTab') }}</span>
                <span
                  v-if="selectedAgentOpenTaskCount > 0"
                  class="px-1 rounded font-mono text-[10px] tabular-nums"
                  :class="
                    selectedAgentBlockedTaskCount > 0 || selectedAgentPendingProposals.length > 0
                      ? 'bg-amber-500/20 text-amber-300'
                      : 'bg-zinc-950/80 text-zinc-300'
                  "
                >
                  {{ selectedAgentOpenTaskCount }}
                </span>
                <span
                  v-else-if="selectedAgentDoneTasks.length > 0"
                  class="px-1 rounded font-mono text-[10px] bg-emerald-500/12 text-emerald-400/90 tabular-nums"
                >
                  {{ selectedAgentDoneTasks.length }}
                </span>
              </button>

              <button
                type="button"
                :disabled="!selectedAgent.working_dir || !selectedAgent.device_id"
                class="py-1 rounded text-[11px] font-medium flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                :class="
                  inspectorTab === 'files'
                    ? 'bg-zinc-800 text-amber-300'
                    : 'text-zinc-400 hover:text-zinc-200'
                "
                @click="switchInspectorTab('files')"
              >
                <Folder class="w-3 h-3 shrink-0" />
                <span>{{ t('workspace.filesTab') }}</span>
              </button>

              <button
                type="button"
                :disabled="!selectedAgent.working_dir || !selectedAgent.device_id"
                class="py-1 rounded text-[11px] font-medium flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                :class="
                  inspectorTab === 'changes'
                    ? 'bg-zinc-800 text-amber-300'
                    : 'text-zinc-400 hover:text-zinc-200'
                "
                @click="switchInspectorTab('changes')"
              >
                <GitBranch class="w-3 h-3 shrink-0" />
                <span>{{ t('workspace.changesTab') }}</span>
                <span
                  v-if="workerGitStatus?.is_git && workerGitStatus.changed_count > 0"
                  class="px-1 rounded font-mono text-[10px] bg-amber-500/20 text-amber-300 tabular-nums"
                >
                  {{ workerGitStatus.changed_count }}
                </span>
              </button>
            </div>
          </div>

          <!-- SUB-VIEW 1 (DEFAULT): Selected Worker Assigned Tasks & Pending Proposals -->
          <div v-if="inspectorTab === 'tasks'" class="flex-1 min-h-0 overflow-y-auto overscroll-contain p-3 space-y-2.5">
            <div
              v-if="drawerTaskError"
              class="rounded border border-red-500/35 bg-red-950/30 px-2.5 py-1.5 text-[11px] text-red-300 flex items-center justify-between gap-2"
            >
              <span class="truncate">{{ drawerTaskError }}</span>
              <button type="button" class="text-red-300/80 hover:text-red-200 cursor-pointer" @click="drawerTaskError = ''">
                <X class="w-3 h-3" />
              </button>
            </div>

            <!-- Loading Skeleton for Worker Tasks -->
            <div
              v-if="
                (loadingWorkspace || loadingDrawerTasks) &&
                selectedAgentPendingProposals.length === 0 &&
                selectedAgentActiveTasks.length === 0 &&
                selectedAgentDoneTasks.length === 0
              "
              aria-busy="true"
              class="space-y-2.5"
            >
              <div
                v-for="tk in 3"
                :key="`dtask-skel-${tk}`"
                class="rounded-md border border-zinc-800/90 bg-zinc-900/55 p-2.5 space-y-2.5"
              >
                <div class="flex items-center justify-between gap-2">
                  <Skeleton class="h-4 w-14" />
                  <Skeleton class="h-3.5 w-28" />
                </div>
                <div class="space-y-1.5">
                  <Skeleton class="h-3.5 w-full" />
                  <Skeleton class="h-3.5 w-3/4" />
                </div>
                <div class="flex items-center gap-1.5 pt-0.5">
                  <Skeleton class="h-6 w-16" />
                  <Skeleton class="h-6 w-16" />
                </div>
              </div>
            </div>

            <!-- Empty State: Zero Tasks Assigned to This Worker -->
            <div
              v-else-if="
                selectedAgentPendingProposals.length === 0 &&
                selectedAgentActiveTasks.length === 0 &&
                selectedAgentDoneTasks.length === 0
              "
              class="py-12 flex flex-col items-center justify-center text-center space-y-2.5"
            >
              <ListTodo class="w-6 h-6 text-zinc-700" />
              <div class="text-xs text-zinc-500">
                {{ t('workspace.agentDrawerNoTasks') }}
              </div>
              <button
                type="button"
                class="px-2.5 py-1 rounded border border-zinc-800 bg-zinc-900 hover:border-amber-500/40 text-zinc-300 hover:text-amber-300 transition-colors inline-flex items-center gap-1.5 text-[11px] cursor-pointer"
                @click="openBlackboardDialog"
              >
                <Hexagon class="w-3 h-3 text-amber-400 shrink-0" />
                <span>{{ t('workspace.viewOnBlackboardBtn') }}</span>
              </button>
            </div>

            <!-- Pending Task Proposals Involving This Worker -->
            <div
              v-for="pm in selectedAgentPendingProposals"
              :key="`drawer-prop-${pm.id}`"
              class="rounded-md border border-amber-500/45 bg-zinc-900/75 p-2.5 space-y-2 text-xs"
            >
              <div class="flex items-center justify-between gap-2 flex-wrap">
                <span class="inline-flex items-center gap-1.5 font-semibold text-zinc-100">
                  <Target class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  <span>{{ t('workspace.taskProposalCardLabel') }}</span>
                  <span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-amber-500/40 bg-amber-500/12 text-[10px] font-medium text-amber-300">
                    <span class="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" />
                    <span>{{ t('workspace.taskStatePending') }}</span>
                  </span>
                </span>
                <span class="inline-flex items-center gap-1 text-[11px] font-mono text-zinc-400">
                  <span>{{ pm.meta?.proposal?.proposer_name || pm.meta?.proposal?.proposer_slug }}</span>
                  <ArrowRight class="w-3 h-3 text-zinc-600 shrink-0" />
                  <span class="text-amber-200 font-sans font-medium">
                    @{{ pm.meta?.proposal?.assignee_name || pm.meta?.proposal?.assignee_slug }}
                  </span>
                </span>
              </div>

              <div class="font-medium text-zinc-100 leading-snug">
                {{ pm.meta?.proposal?.title }}
              </div>
              <div
                v-if="pm.meta?.proposal?.summary"
                class="text-[11px] text-zinc-400 leading-relaxed whitespace-pre-wrap"
              >
                {{ pm.meta.proposal.summary }}
              </div>

              <div class="pt-1 border-t border-zinc-800/75 flex items-center justify-end gap-1.5">
                <button
                  type="button"
                  :disabled="decidingProposalId === pm.id"
                  class="h-6 px-2 rounded border border-zinc-800 bg-zinc-900 hover:border-zinc-700 hover:text-zinc-100 text-zinc-400 inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-45"
                  @click="toggleRejectProposalInput(pm.id)"
                >
                  <X class="w-3 h-3" />
                  <span>{{ t('workspace.taskRejectBtn') }}</span>
                </button>
                <button
                  type="button"
                  :disabled="decidingProposalId === pm.id"
                  class="h-6 px-2 rounded bg-amber-500 hover:bg-amber-400 text-zinc-950 font-medium inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-45"
                  @click="decideTaskProposal(pm.id, 'approve')"
                >
                  <Check class="w-3 h-3" />
                  <span>{{ t('workspace.taskApproveBtn') }}</span>
                </button>
              </div>

              <div v-if="rejectingProposalId === pm.id" class="flex items-center gap-1.5">
                <Input
                  v-model="rejectReasonDraft"
                  :placeholder="t('workspace.taskRejectReasonPlaceholder')"
                  class="h-7 text-xs bg-zinc-950 border-zinc-800 flex-1"
                  @keydown.enter.prevent="decideTaskProposal(pm.id, 'reject', rejectReasonDraft)"
                  @keydown.esc.prevent="toggleRejectProposalInput(pm.id)"
                />
                <button
                  type="button"
                  :disabled="decidingProposalId === pm.id"
                  class="h-7 px-2 rounded border border-red-500/40 bg-red-500/15 hover:bg-red-500/25 text-red-200 text-xs font-medium transition-colors cursor-pointer shrink-0 disabled:opacity-45"
                  @click="decideTaskProposal(pm.id, 'reject', rejectReasonDraft)"
                >
                  {{ t('workspace.taskConfirmRejectBtn') }}
                </button>
              </div>
            </div>

            <!-- Active Blackboard Tasks Assigned to This Worker (Blocked -> In Progress -> To Do) -->
            <div
              v-for="card in selectedAgentActiveTasks"
              :key="`drawer-task-${card.id}`"
              class="group/dtask rounded-md border p-2.5 space-y-2 transition-colors"
              :class="
                card.status === 'blocked'
                  ? 'border-amber-500/40 bg-amber-500/[0.06]'
                  : card.status === 'in_progress'
                    ? 'border-amber-500/25 bg-zinc-900/75'
                    : 'border-zinc-800/90 bg-zinc-900/60 hover:border-zinc-700/90'
              "
            >
              <div class="flex items-center justify-between gap-2">
                <span
                  v-if="card.status === 'blocked'"
                  class="inline-flex items-center gap-1.5 px-1.5 py-0.5 rounded border border-amber-500/40 bg-amber-500/15 text-[10.5px] font-medium text-amber-200 shrink-0"
                >
                  <span class="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse shrink-0" />
                  <span>{{ t('workspace.statusBlocked') }}</span>
                </span>
                <span
                  v-else-if="card.status === 'in_progress'"
                  class="inline-flex items-center gap-1.5 px-1.5 py-0.5 rounded border border-amber-500/30 bg-amber-500/10 text-[10.5px] font-medium text-amber-200 shrink-0"
                >
                  <span class="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse shrink-0" />
                  <span>{{ t('workspace.statusInProgress') }}</span>
                </span>
                <span
                  v-else
                  class="inline-flex items-center gap-1.5 px-1.5 py-0.5 rounded border border-zinc-800 bg-zinc-950 text-[10.5px] text-zinc-400 shrink-0"
                >
                  <span class="w-1.5 h-1.5 rounded-full border border-zinc-500 shrink-0" />
                  <span>{{ t('workspace.statusTodo') }}</span>
                </span>

                <button
                  v-if="getDrawerObjectiveTitle(card.objective_id)"
                  type="button"
                  class="text-[11px] text-zinc-400 hover:text-amber-300 truncate max-w-[230px] transition-colors cursor-pointer"
                  @click="openBlackboardDialog"
                >
                  {{ getDrawerObjectiveTitle(card.objective_id) }}
                </button>
              </div>

              <div
                class="text-xs font-medium leading-snug break-words"
                :class="card.status === 'blocked' ? 'text-amber-100' : 'text-zinc-100'"
              >
                {{ card.title }}
              </div>

              <div
                v-if="card.description && card.description.trim() !== card.title.trim()"
                class="text-[11px] text-zinc-400 leading-relaxed whitespace-pre-wrap break-words"
              >
                {{ card.description }}
              </div>

              <!-- Blocked Task Inline Ruling & Unblock -->
              <div v-if="card.status === 'blocked'" class="flex items-center gap-1.5 pt-0.5">
                <input
                  v-model="drawerBlockerDrafts[card.id]"
                  type="text"
                  :placeholder="t('workspace.bbUnblockPlaceholder')"
                  class="flex-1 min-w-0 h-7 px-2 rounded border border-zinc-800 bg-zinc-950/90 focus:border-amber-500/50 text-[11px] text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
                  @keydown.enter.prevent="resolveDrawerTaskBlocker(card)"
                />
                <button
                  type="button"
                  class="h-7 px-2.5 rounded bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-[11px] cursor-pointer shrink-0"
                  :disabled="resolvingDrawerTaskId === card.id || !(drawerBlockerDrafts[card.id] || '').trim()"
                  @click="resolveDrawerTaskBlocker(card)"
                >
                  {{ t('workspace.bbUnblockBtn') }}
                </button>
              </div>

              <!-- To Do / In Progress Task Actions -->
              <div v-else class="flex items-center justify-between gap-2 pt-0.5">
                <div class="flex items-center gap-1.5">
                  <button
                    v-if="card.status === 'todo'"
                    type="button"
                    :disabled="dispatchingDrawerTaskId === card.id"
                    class="h-6 px-2 rounded border border-amber-500/35 bg-amber-500/10 hover:bg-amber-500/20 text-[11px] font-medium text-amber-300 inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-45"
                    @click="dispatchDrawerTask(card)"
                  >
                    <Play class="w-2.5 h-2.5 fill-current shrink-0" />
                    <span>{{ t('workspace.dispatchTask') }}</span>
                  </button>

                  <button
                    v-if="card.status === 'in_progress' || card.status === 'todo'"
                    type="button"
                    :disabled="updatingDrawerTaskId === card.id"
                    class="h-6 px-2 rounded border border-zinc-800 bg-zinc-950 hover:border-emerald-500/40 text-[11px] text-zinc-300 hover:text-emerald-300 inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-45"
                    @click="updateDrawerTaskStatus(card, 'done')"
                  >
                    <Check class="w-3 h-3 shrink-0" />
                    <span>{{ t('workspace.markTaskDoneBtn') }}</span>
                  </button>
                </div>

                <button
                  type="button"
                  :aria-label="t('workspace.deleteTaskTitle')"
                  :disabled="updatingDrawerTaskId === card.id"
                  class="opacity-0 group-hover/dtask:opacity-100 focus:opacity-100 p-1 rounded text-zinc-500 hover:text-red-400 transition-all cursor-pointer"
                  @click="removeDrawerTask(card.id)"
                >
                  <Trash2 class="w-3 h-3" />
                </button>
              </div>
            </div>

            <!-- Notice When Only Completed Tasks Exist -->
            <div
              v-if="
                selectedAgentPendingProposals.length === 0 &&
                selectedAgentActiveTasks.length === 0 &&
                selectedAgentDoneTasks.length > 0
              "
              class="px-2.5 py-2 rounded border border-zinc-800/70 bg-zinc-900/35 text-[11px] text-zinc-400 flex items-center justify-between gap-2"
            >
              <span>{{ t('workspace.agentDrawerNoActiveTasks') }}</span>
              <button
                type="button"
                class="text-amber-300 hover:text-amber-200 inline-flex items-center gap-1 cursor-pointer shrink-0"
                @click="openBlackboardDialog"
              >
                <Hexagon class="w-3 h-3 shrink-0" />
                <span>{{ t('workspace.viewOnBlackboardBtn') }}</span>
              </button>
            </div>

            <!-- Secondary Collapsible Completed Tasks Section -->
            <div v-if="selectedAgentDoneTasks.length > 0" class="pt-1 space-y-1.5">
              <button
                v-if="selectedAgentActiveTasks.length > 0 || selectedAgentPendingProposals.length > 0"
                type="button"
                class="w-full px-1 py-1 flex items-center justify-between text-[11px] text-zinc-500 hover:text-zinc-300 transition-colors cursor-pointer"
                @click="showCompletedDrawerTasks = !showCompletedDrawerTasks"
              >
                <span class="inline-flex items-center gap-1">
                  <ChevronDown v-if="showCompletedDrawerTasks" class="w-3.5 h-3.5 shrink-0" />
                  <ChevronRight v-else class="w-3.5 h-3.5 shrink-0" />
                  <span>{{ t('workspace.statusDone') }}</span>
                </span>
                <span class="px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 font-mono text-[10px] text-zinc-400 tabular-nums">
                  {{ selectedAgentDoneTasks.length }}
                </span>
              </button>

              <div
                v-if="
                  showCompletedDrawerTasks ||
                  (selectedAgentActiveTasks.length === 0 && selectedAgentPendingProposals.length === 0)
                "
                class="space-y-1.5"
              >
                <div
                  v-for="doneCard in selectedAgentDoneTasks"
                  :key="`drawer-done-${doneCard.id}`"
                  class="group/done rounded border border-zinc-800/60 bg-zinc-900/30 px-2.5 py-2 flex items-start justify-between gap-2"
                >
                  <div class="flex items-start gap-2 min-w-0">
                    <Check class="w-3.5 h-3.5 text-emerald-500/80 shrink-0 mt-0.5" />
                    <div class="min-w-0 space-y-0.5">
                      <div class="text-xs text-zinc-400 line-through leading-snug break-words">
                        {{ doneCard.title }}
                      </div>
                      <div
                        v-if="getDrawerObjectiveTitle(doneCard.objective_id)"
                        class="text-[10.5px] text-zinc-600 truncate"
                      >
                        {{ getDrawerObjectiveTitle(doneCard.objective_id) }}
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    :aria-label="t('workspace.reopenTaskTitle')"
                    :disabled="updatingDrawerTaskId === doneCard.id"
                    class="opacity-0 group-hover/done:opacity-100 focus:opacity-100 p-1 rounded text-zinc-500 hover:text-zinc-200 transition-all cursor-pointer shrink-0"
                    @click="updateDrawerTaskStatus(doneCard, 'todo')"
                  >
                    <RotateCcw class="w-3 h-3" />
                  </button>
                </div>
              </div>
            </div>
          </div>

          <!-- SUB-VIEW 2: Working Directory File Browser & Code Preview -->
          <div v-else-if="inspectorTab === 'files'" class="flex-1 overflow-y-auto min-h-0 flex flex-col">
            <div class="px-3 py-2 border-b border-zinc-800/80 bg-zinc-950 space-y-1.5 shrink-0">
              <div class="flex items-center gap-1 overflow-x-auto font-mono text-[11px] py-0.5">
                <template v-for="(crumb, idx) in workerDirBreadcrumbs" :key="crumb.path">
                  <span v-if="idx > 0" class="text-zinc-600 select-none">/</span>
                  <button
                    type="button"
                    class="px-1.5 py-0.5 rounded transition-colors shrink-0 cursor-pointer"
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

              <div class="flex items-center gap-1.5">
                <Input
                  v-model="fileFilterQuery"
                  :placeholder="t('workspace.filterFilesPlaceholder')"
                  class="h-7 text-xs font-mono bg-zinc-900/80 border-zinc-800 flex-1"
                />
                <button
                  type="button"
                  class="h-7 px-2 rounded border text-[11px] transition-colors shrink-0 whitespace-nowrap cursor-pointer"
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
                        ? t('workspace.filteredNoiseCount', { count: hiddenNoiseCount })
                        : t('workspace.filterNoise')
                      : t('workspace.showAllFiles')
                  }}
                </button>
              </div>
            </div>

            <div v-if="fileError" class="m-3 p-2.5 rounded border border-red-500/30 bg-red-950/20 text-red-300 text-[11px]">
              {{ fileError }}
            </div>

            <div v-if="previewPath" class="flex-1 flex flex-col min-h-0">
              <div class="px-3 py-2 border-b border-zinc-800/80 bg-zinc-900/60 flex items-center justify-between gap-2 shrink-0">
                <button
                  type="button"
                  class="inline-flex items-center gap-1 text-[11px] text-zinc-400 hover:text-amber-300 shrink-0 cursor-pointer"
                  @click="previewPath = ''"
                >
                  <ArrowLeft class="w-3 h-3" />
                  {{ t('workspace.backToList') }}
                </button>
                <span class="font-mono text-[11px] text-amber-300 truncate">
                  {{ relativeToWorkerRoot(previewPath) }}
                </span>
                <button
                  type="button"
                  class="px-2 py-0.5 rounded border border-amber-500/40 bg-amber-500/10 hover:bg-amber-500/20 text-amber-300 text-[11px] shrink-0 cursor-pointer"
                  @click="insertFileRefIntoChat(previewPath, false)"
                >
                  {{ t('workspace.quoteToChat') }}
                </button>
              </div>
              <div
                v-if="loadingPreview"
                aria-busy="true"
                class="flex-1 p-3 space-y-2 bg-zinc-950"
              >
                <Skeleton class="h-3 w-3/5" />
                <Skeleton class="h-3 w-4/5" />
                <Skeleton class="h-3 w-2/5" />
                <Skeleton class="h-3 w-11/12" />
                <Skeleton class="h-3 w-3/4" />
                <Skeleton class="h-3 w-1/2" />
                <Skeleton class="h-3 w-5/6" />
                <Skeleton class="h-3 w-2/3" />
              </div>
              <div
                v-else-if="previewIsBinary"
                class="flex-1 flex flex-col items-center justify-center p-6 text-center space-y-3 bg-zinc-950"
              >
                <FileCode2 class="w-7 h-7 text-zinc-600" />
                <div class="text-xs text-zinc-400">
                  {{ t('workspace.binaryFileNotice', { size: formatFileSize(previewSize) || '0 B' }) }}
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  class="h-7 text-xs border-amber-500/40 text-amber-300"
                  @click="insertFileRefIntoChat(previewPath, false)"
                >
                  {{ t('workspace.quoteToChat') }}
                </Button>
              </div>
              <pre
                v-else
                class="flex-1 overflow-auto p-3 text-[11px] leading-relaxed font-mono whitespace-pre-wrap break-words text-zinc-200 bg-zinc-950"
              >{{ previewContent }}</pre>
            </div>

            <template v-else>
              <div v-if="loadingPreview" aria-busy="true" class="p-3 space-y-2">
                <Skeleton v-for="ln in 8" :key="`prev-skel-${ln}`" class="h-3" :class="ln % 3 === 0 ? 'w-1/2' : ln % 2 === 0 ? 'w-5/6' : 'w-3/4'" />
              </div>
              <div v-else-if="loadingFiles" aria-busy="true" class="divide-y divide-zinc-800/50">
                <div
                  v-for="fk in 5"
                  :key="`file-skel-${fk}`"
                  class="h-8 px-3 flex items-center justify-between gap-2"
                >
                  <div class="flex items-center gap-2 min-w-0 flex-1">
                    <Skeleton class="w-3.5 h-3.5 shrink-0" />
                    <Skeleton
                      class="h-3.5"
                      :class="fk === 1 ? 'w-20' : fk === 2 ? 'w-24' : fk === 3 ? 'w-28' : fk === 4 ? 'w-32' : 'w-24'"
                    />
                  </div>
                  <Skeleton v-if="fk > 2" class="h-3 w-9 shrink-0" />
                </div>
              </div>
              <div
                v-else-if="visibleFileEntries.length === 0"
                class="p-6 text-center text-zinc-500 space-y-2"
              >
                <div>{{ fileFilterQuery.trim() ? t('workspace.noMatchingFiles') : t('workspace.emptyDirectory') }}</div>
                <button
                  v-if="hideNoiseFiles && hiddenNoiseCount > 0"
                  type="button"
                  class="text-[11px] text-amber-400 hover:text-amber-300 cursor-pointer"
                  @click="hideNoiseFiles = false"
                >
                  {{ t('workspace.showHiddenItems', { count: hiddenNoiseCount }) }}
                </button>
              </div>
              <div v-else class="divide-y divide-zinc-800/50">
                <button
                  v-if="parentBrowsePath"
                  type="button"
                  class="w-full text-left px-3 py-1.5 hover:bg-zinc-900/80 flex items-center gap-2 font-mono text-[11px] text-zinc-400 cursor-pointer"
                  @click="loadFiles(parentBrowsePath)"
                >
                  <ArrowUp class="w-3.5 h-3.5 text-zinc-500 shrink-0" />
                  <span>{{ t('workspace.parentDirectory') }}</span>
                </button>

                <div
                  v-for="entry in visibleFileEntries"
                  :key="entry.path"
                  class="group px-3 py-1.5 hover:bg-zinc-900/75 flex items-center justify-between gap-2"
                >
                  <button
                    type="button"
                    class="flex-1 min-w-0 text-left flex items-center gap-2 font-mono text-[11px] cursor-pointer"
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
                      :aria-label="t('workspace.quotePathTitle')"
                      class="opacity-0 group-hover:opacity-100 focus:opacity-100 px-1.5 py-0.5 rounded border border-zinc-700 bg-zinc-900 hover:border-amber-500/50 text-[10px] text-zinc-300 hover:text-amber-300 transition-all cursor-pointer"
                      @click.stop="insertFileRefIntoChat(entry.path, entry.is_dir)"
                    >
                      {{ t('workspace.quoteShort') }}
                    </button>
                  </div>
                </div>
              </div>
            </template>
          </div>

          <!-- SUB-VIEW 3: Worker Git Status & Unified Diff Inspector -->
          <div v-else class="flex-1 overflow-y-auto min-h-0 flex flex-col">
            <div v-if="gitError" class="m-3 p-2.5 rounded border border-red-500/30 bg-red-950/20 text-red-300 text-[11px]">
              {{ gitError }}
            </div>
            <div v-else-if="loadingGitStatus && !workerGitStatus" aria-busy="true" class="flex-1 flex flex-col min-h-0">
              <div class="border-b border-zinc-800/80 divide-y divide-zinc-800/50 bg-zinc-900/35">
                <div class="px-3 py-2">
                  <Skeleton class="h-3.5 w-24" />
                </div>
                <div v-for="gk in 3" :key="`gfile-skel-${gk}`" class="px-3 py-2 flex items-center gap-2">
                  <Skeleton class="w-4 h-4 shrink-0" />
                  <Skeleton class="h-3.5" :class="gk === 1 ? 'w-44' : gk === 2 ? 'w-36' : 'w-52'" />
                </div>
              </div>
              <div class="p-3 space-y-2">
                <Skeleton class="h-3.5 w-48" />
                <Skeleton class="h-3 w-full" />
                <Skeleton class="h-3 w-5/6" />
                <Skeleton class="h-3 w-3/4" />
                <Skeleton class="h-3 w-11/12" />
                <Skeleton class="h-3 w-2/3" />
              </div>
            </div>
            <div v-else-if="!workerGitStatus?.is_git" class="p-6 text-center text-zinc-500">
              {{ t('workspace.notGitRepo') }}
            </div>
            <div v-else-if="workerGitStatus.changed_count === 0" class="p-6 text-center text-zinc-400 space-y-1.5">
              <Check class="w-5 h-5 text-emerald-400 mx-auto" />
              <div>{{ t('workspace.workingTreeClean') }}</div>
            </div>
            <template v-else>
              <div class="max-h-40 overflow-y-auto border-b border-zinc-800/80 divide-y divide-zinc-800/50 shrink-0 bg-zinc-900/35">
                <button
                  type="button"
                  class="w-full text-left px-3 py-1.5 flex items-center justify-between text-[11px] font-mono transition-colors cursor-pointer"
                  :class="
                    selectedDiffFile === ''
                      ? 'bg-amber-500/15 text-amber-300 font-medium'
                      : 'text-zinc-400 hover:bg-zinc-900'
                  "
                  @click="loadWorkerGitDiff('')"
                >
                  <span>{{ t('workspace.allChanges', { count: workerGitStatus.changed_count }) }}</span>
                </button>
                <div
                  v-for="gf in workerGitStatus.files"
                  :key="gf.path"
                  class="group px-3 py-1.5 flex items-center justify-between gap-2 transition-colors"
                  :class="selectedDiffFile === gf.path ? 'bg-amber-500/10' : 'hover:bg-zinc-900/80'"
                >
                  <button
                    type="button"
                    class="flex-1 min-w-0 text-left flex items-center gap-2 font-mono text-[11px] cursor-pointer"
                    @click="loadWorkerGitDiff(gf.path)"
                  >
                    <span
                      class="w-4 h-4 rounded border text-[10px] font-bold inline-flex items-center justify-center shrink-0"
                      :class="gitStatusBadgeClass(gf.status)"
                    >
                      {{ gf.status }}
                    </span>
                    <span
                      class="truncate"
                      :class="selectedDiffFile === gf.path ? 'text-amber-200 font-medium' : 'text-zinc-300'"
                    >
                      {{ gf.path }}
                    </span>
                  </button>
                  <button
                    type="button"
                    :aria-label="t('workspace.quotePathTitle')"
                    class="opacity-0 group-hover:opacity-100 focus:opacity-100 px-1.5 py-0.5 rounded border border-zinc-700 bg-zinc-900 hover:border-amber-500/50 text-[10px] text-zinc-300 hover:text-amber-300 shrink-0 cursor-pointer"
                    @click.stop="insertFileRefIntoChat(gf.path, false)"
                  >
                    {{ t('workspace.quoteShort') }}
                  </button>
                </div>
              </div>

              <div class="flex-1 overflow-auto bg-zinc-950 p-2.5 font-mono text-[11px] leading-5">
                <div v-if="loadingGitDiff" aria-busy="true" class="p-1.5 space-y-2">
                  <Skeleton class="h-3.5 w-48" />
                  <Skeleton class="h-3 w-full" />
                  <Skeleton class="h-3 w-4/5" />
                  <Skeleton class="h-3 w-11/12" />
                  <Skeleton class="h-3 w-2/3" />
                  <Skeleton class="h-3 w-5/6" />
                  <Skeleton class="h-3 w-3/5" />
                </div>
                <div v-else-if="!gitDiffText.trim()" class="py-6 text-center text-zinc-500">
                  {{ t('workspace.noDiffOutput') }}
                </div>
                <template v-else>
                  <div
                    v-for="(line, lIdx) in gitDiffText.split('\n')"
                    :key="lIdx"
                    class="px-1.5 whitespace-pre"
                    :class="diffLineStyle(line)"
                  >
                    {{ line || ' ' }}
                  </div>
                  <div v-if="gitDiffTruncated" class="mt-2 px-2 py-1 rounded bg-amber-500/10 text-amber-300 text-[10px]">
                    {{ t('workspace.diffTruncated') }}
                  </div>
                </template>
              </div>
            </template>
          </div>
        </aside>
      </Transition>
    </div>

    <!-- Mount Session Dialog (Zero Device Selection) -->
    <Dialog v-model:open="addDialogOpen">
      <DialogContent class="sm:max-w-lg max-h-[88vh] flex flex-col">
        <DialogHeader>
          <DialogTitle>{{ t('workspace.addWorkerAt', { q: newAgent.hex_q, r: newAgent.hex_r }) }}</DialogTitle>
        </DialogHeader>

        <div class="grid grid-cols-[minmax(0,1fr)] gap-3 py-1 text-xs overflow-y-auto overflow-x-hidden pr-1">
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
              {{ t('workspace.mountExistingMode') }}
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
              {{ t('workspace.createNewMode') }}
            </button>
          </div>

          <!-- Primary Worker Bee Name + Live Pinyin DNS-Safe Slug with Random Suffix -->
          <div class="space-y-1">
            <Label class="text-xs">{{ t('sessions.workerName') }}</Label>
            <Input
              v-model="newAgent.display_name"
              :placeholder="t('sessions.workerNameInputPlaceholder')"
              class="h-8 text-xs"
            />
          </div>

          <div class="space-y-1">
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                <Label class="text-xs">{{ t('sessions.workerSlug') }}</Label>
                <span
                  v-if="newAgentSlugBase && !newAgentSlugManual"
                  class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
                >
                  {{ t('common.autoGenerated') }}
                </span>
              </div>
              <button
                v-if="newAgentSlugManual"
                type="button"
                class="text-[11px] text-amber-400 hover:text-amber-300"
                @click="resetNewAgentAutoSlug"
              >
                {{ t('common.restoreAuto') }}
              </button>
            </div>
            <div class="flex items-center">
              <Input
                v-model="newAgentSlugBase"
                placeholder="worker"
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
              {{ t('common.slugRuleError') }}
            </p>
            <p v-else-if="newAgentSlugConflict" class="text-[11px] text-destructive">
              {{ t('common.slugConflictError') }}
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
                    {{ t('common.all') }}
                  </button>
                  <template v-if="loadingSessions && aggregatedProviders.length === 0">
                    <Skeleton class="h-[23px] w-[62px] rounded" />
                    <Skeleton class="h-[23px] w-[60px] rounded" />
                    <Skeleton class="h-[23px] w-[82px] rounded" />
                  </template>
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
                  {{ t('common.refresh') }}
                </button>
              </div>

              <div
                v-if="loadingSessions"
                aria-busy="true"
                class="h-48 overflow-y-auto [scrollbar-gutter:stable] border border-zinc-800 rounded-md divide-y divide-zinc-800/70 bg-zinc-950/60"
              >
                <div v-for="ms in 4" :key="`msess-skel-${ms}`" class="h-[52px] px-2.5 py-2 flex flex-col justify-between">
                  <div class="flex items-center justify-between gap-2">
                    <div class="flex items-center gap-1.5">
                      <Skeleton class="h-4 w-14" />
                      <Skeleton class="h-4 w-20" />
                      <Skeleton class="h-3.5 w-28" />
                    </div>
                    <Skeleton class="h-3 w-16" />
                  </div>
                  <div class="flex items-center justify-between gap-2">
                    <Skeleton class="h-3 w-52" />
                    <Skeleton class="h-3 w-16" />
                  </div>
                </div>
              </div>
              <div
                v-else-if="filteredMountSessions.length === 0"
                class="border border-dashed border-zinc-800 rounded-md p-3 text-center text-zinc-500"
              >
                {{ t('workspace.noSharedSessionsHint') }}
              </div>
              <div
                v-else
                class="max-h-48 overflow-y-auto [scrollbar-gutter:stable] border border-zinc-800 rounded-md divide-y divide-zinc-800/70 bg-zinc-950/60"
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
                    <span class="text-amber-400/80 shrink-0">#{{ shortSessionId(item.external_session_id, 8) }}</span>
                  </div>
                </button>
              </div>
            </div>

            <div class="grid grid-cols-2 gap-2.5">
              <div class="space-y-1">
                <Label class="text-xs">{{ t('workspace.sessionIdLabel') }}</Label>
                <Input
                  v-model="newAgent.external_session_id"
                  :placeholder="t('workspace.sessionIdPlaceholder')"
                  class="h-8 font-mono text-xs"
                />
              </div>
              <div class="space-y-1">
                <Label class="text-xs">{{ t('sessions.workingDir') }}</Label>
                <Input
                  v-model="newAgent.working_dir"
                  placeholder="/workspace/my-worker"
                  class="h-8 font-mono text-xs"
                />
              </div>
            </div>
          </template>

          <!-- Mode B: New Session on Specified Device + Specified Agent (Icon Status Indicators) -->
          <template v-else>
            <div class="grid grid-cols-2 gap-2.5">
              <div class="space-y-1">
                <Label class="text-xs">{{ t('sessions.targetDevice') }}</Label>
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
                      />
                      <Monitor class="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                      <span class="truncate font-mono text-zinc-100">{{ selectedNewDevice.name }}</span>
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
                <Label class="text-xs">{{ t('sessions.workingDir') }}</Label>
                <label class="inline-flex items-center gap-2 cursor-pointer select-none">
                  <span class="text-[11px] text-zinc-300">{{ t('sessions.autoCreateDir') }}</span>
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
                    placeholder="/workspace/existing-project"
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
                    {{ newDirBrowserOpen ? t('bridge.collapse') : t('sessions.pickDir') }}
                  </Button>
                  <Button
                    v-if="newAgent.device_id"
                    type="button"
                    variant="outline"
                    size="sm"
                    class="h-8 px-2 text-xs shrink-0"
                    :aria-label="t('sessions.manualNewDir')"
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
                    :placeholder="t('sessions.newDirNamePlaceholder')"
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
                    {{ creatingNewAgentFolder ? t('common.creating') : t('sessions.createAndUse') }}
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
                      {{ t('sessions.parentDir') }}
                    </button>
                  </div>

                  <div v-if="loadingNewDirs" aria-busy="true" class="p-2 space-y-1.5">
                    <div v-for="nd in 3" :key="`ndir-skel-${nd}`" class="px-1 py-1 flex items-center gap-2">
                      <Skeleton class="w-3.5 h-3.5 shrink-0" />
                      <Skeleton class="h-3.5" :class="nd === 1 ? 'w-28' : nd === 2 ? 'w-36' : 'w-24'" />
                    </div>
                  </div>
                  <div v-else-if="newBrowsedDirs.length === 0" class="p-2.5 text-center text-zinc-500">
                    {{ t('sessions.noSubdirs') }}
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

          <!-- Execution Permission Tier -->
          <div class="space-y-1">
            <Label class="text-xs flex items-center gap-1.5">
              <Shield class="w-3 h-3 text-amber-400" />
              {{ t('permission.label') }}
            </Label>
            <div class="grid grid-cols-3 gap-1.5">
              <button
                v-for="opt in createPermissionOptions"
                :key="opt.value"
                type="button"
                :aria-label="opt.desc"
                class="px-2 py-1.5 rounded border text-left transition-colors"
                :class="
                  newAgent.permission_mode === opt.value
                    ? 'border-amber-500/60 bg-amber-500/15 text-amber-200'
                    : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
                "
                @click="newAgent.permission_mode = opt.value"
              >
                <div class="font-medium text-xs truncate">{{ opt.label }}</div>
              </button>
            </div>
          </div>

          <!-- Optional Folded Supplement -->
          <div>
            <button
              type="button"
              class="text-[11px] text-zinc-500 hover:text-zinc-300 flex items-center gap-1"
              @click="showAdvancedPrompt = !showAdvancedPrompt"
            >
              <ChevronDown v-if="showAdvancedPrompt" class="w-3 h-3" />
              <ChevronRight v-else class="w-3 h-3" />
              {{ t('workspace.extraRoomPrompt') }}
            </button>
            <div v-if="showAdvancedPrompt" class="mt-2">
              <Textarea
                v-model="newAgent.system_prompt"
                rows="2"
                :placeholder="t('workspace.extraRoomPromptPlaceholder')"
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
            {{ creatingSeat ? t('workspace.deployingSeat') : t('workspace.deploySeat') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Rebind / Reset Native Session Dialog -->
    <Dialog v-model:open="rebindDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {{ t('workspace.rebindDialogTitle', { name: selectedAgent?.display_name || selectedAgent?.slug || '' }) }}
          </DialogTitle>
        </DialogHeader>

        <div class="space-y-3 py-1 text-xs">
          <div
            v-if="loadingRebindSessions"
            aria-busy="true"
            class="h-48 overflow-y-auto [scrollbar-gutter:stable] border border-zinc-800 rounded-md divide-y divide-zinc-800/70 bg-zinc-950/60"
          >
            <div v-for="rs in 4" :key="`rebind-skel-${rs}`" class="h-[52px] px-2.5 py-2 flex flex-col justify-between">
              <div class="flex items-center justify-between gap-2">
                <Skeleton class="h-3.5 w-36" />
                <Skeleton class="h-3 w-16" />
              </div>
              <div class="flex items-center justify-between gap-2">
                <Skeleton class="h-3 w-52" />
                <Skeleton class="h-3 w-16" />
              </div>
            </div>
          </div>
          <div
            v-else-if="rebindSessions.length > 0"
            class="max-h-48 overflow-y-auto [scrollbar-gutter:stable] border border-zinc-800 rounded-md divide-y divide-zinc-800/70 bg-zinc-950/60"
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
                <span class="text-amber-400/80 shrink-0">#{{ shortSessionId(item.external_session_id, 8) }}</span>
              </div>
            </button>
          </div>

          <div class="grid grid-cols-2 gap-2.5">
            <div class="space-y-1">
              <Label class="text-xs">{{ t('workspace.targetSessionId') }}</Label>
              <Input v-model="rebindExternalId" :placeholder="t('workspace.pasteOrPickSessionId')" class="h-8 font-mono text-xs" />
            </div>
            <div class="space-y-1">
              <Label class="text-xs">{{ t('sessions.workingDir') }}</Label>
              <Input v-model="rebindWorkingDir" class="h-8 font-mono text-xs" />
            </div>
          </div>
        </div>

        <DialogFooter class="flex items-center justify-between sm:justify-between gap-2">
          <Button variant="outline" size="sm" class="gap-1.5 text-xs" @click="resetToCleanSession">
            <RotateCcw class="w-3.5 h-3.5" />
            {{ t('workspace.resetCleanSession') }}
          </Button>
          <Button size="sm" class="text-xs" @click="submitRebindSession">
            {{ t('workspace.confirmBind') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Agent Skills Dialog (Sync Bridge-Shared Skills to Seat Working Dir) -->
    <Dialog v-model:open="skillDialogOpen">
      <DialogContent class="sm:max-w-md max-h-[80vh] flex flex-col">
        <DialogHeader>
          <DialogTitle>{{ t('workspace.syncSkillsTitle', { slug: selectedAgent?.slug || '' }) }}</DialogTitle>
        </DialogHeader>
        <div class="flex-1 overflow-y-auto space-y-2 py-1">
          <div
            v-if="skillError"
            class="rounded border border-red-500/35 bg-red-950/25 px-2.5 py-1.5 text-[11px] text-red-300"
          >
            {{ skillError }}
          </div>
          <div v-if="loadingSkills && allSkills.length === 0" aria-busy="true" class="space-y-2">
            <div
              v-for="sk in 3"
              :key="`dskill-skel-${sk}`"
              class="flex items-center justify-between gap-2 border border-zinc-800 rounded-md p-2.5 bg-zinc-900/45"
            >
              <div class="space-y-1.5 flex-1">
                <Skeleton class="h-3.5 w-32" />
                <div class="flex items-center gap-1.5">
                  <Skeleton class="h-3 w-24" />
                  <Skeleton class="h-4 w-16" />
                </div>
              </div>
              <Skeleton class="h-7 w-20 rounded-md shrink-0" />
            </div>
          </div>
          <div v-else-if="allSkills.length === 0" class="text-xs text-zinc-500 text-center py-6">
            {{ t('workspace.noOnlineSharedSkills') }}
          </div>
          <div
            v-for="sk in allSkills"
            :key="sk.id"
            class="flex items-center justify-between gap-2 border border-zinc-800 rounded-md p-2.5 text-xs bg-zinc-900/50"
          >
            <div class="min-w-0">
              <div class="font-medium text-zinc-100 truncate">{{ sk.name }}</div>
              <div class="text-[11px] text-zinc-500 font-mono truncate flex items-center gap-1.5">
                <span class="truncate">{{ sk.slug }}</span>
                <span v-if="sk.device_name" class="px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-[10px] text-zinc-400 shrink-0">{{ sk.device_name }}</span>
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
                  ? t('workspace.syncingSkill')
                  : syncedSkillSlugs[`${selectedAgent?.id}:${sk.slug}`]
                    ? t('workspace.skillSynced')
                    : t('workspace.syncToDir')
              }}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>

    <!-- Pure PMO 4-Column Kanban Central Blackboard -->
    <BlackboardCommandDialog
      v-model:open="blackboardDialogOpen"
      :workspace-id="workspaceId"
      :workspace-name="workspaceName"
      :loading="loadingWorkspace"
      :agents="agents"
      :seated-agent-ids="workspaceTopology.blackboardAgentIds"
      :objectives="objectives"
      :tasks="tasks"
      @objectives-changed="reloadObjectives"
      @tasks-changed="reloadTasks"
    />

    <!-- Standalone Top-Bar Office Rules Dialog -->
    <OfficeRulesDialog
      v-model:open="officeRulesDialogOpen"
      :workspace-id="workspaceId"
      :loading="loadingWorkspace"
      :blackboard="blackboardState"
      :agents="agents"
      @blackboard-changed="applyBlackboardPayload"
    />

    <!-- Room Schedules Dialog -->
    <Dialog v-model:open="scheduleDialogOpen">
      <DialogContent class="sm:max-w-lg max-h-[82vh] flex flex-col">
        <DialogHeader>
          <DialogTitle class="flex items-center gap-2 text-sm">
            <Clock class="w-4 h-4 text-amber-400" />
            <span>{{ t('workspace.schedules') }}</span>
          </DialogTitle>
        </DialogHeader>

        <form class="space-y-2 rounded-md border border-zinc-800 bg-zinc-900/50 p-2.5 text-xs shrink-0" @submit.prevent="createSchedule">
          <div class="grid grid-cols-2 gap-2">
            <Input
              v-model="newSched.name"
              :placeholder="t('workspace.scheduleNamePlaceholder')"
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
            :placeholder="t('workspace.schedulePromptPlaceholder')"
            class="h-8 text-xs"
            @input="scheduleError = ''"
          />
          <div class="flex items-center gap-2">
            <select
              v-model="newSched.target_agent_id"
              class="flex-1 h-8 rounded-md border border-zinc-800 bg-zinc-950 px-2 text-xs text-zinc-200"
            >
              <option value="">{{ t('workspace.roomAutoRoute') }}</option>
              <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.display_name || a.slug }}</option>
            </select>
            <Button
              type="submit"
              size="sm"
              class="h-8 px-3 text-xs shrink-0"
              :disabled="creatingSchedule || !newSched.name.trim() || !newSched.prompt.trim()"
            >
              {{ creatingSchedule ? t('common.adding') : t('common.add') }}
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
          <div v-if="loadingWorkspace && schedules.length === 0" aria-busy="true" class="space-y-2">
            <div
              v-for="sc in 2"
              :key="`sched-skel-${sc}`"
              class="border border-zinc-800 rounded-md p-2.5 flex items-start justify-between gap-2 bg-zinc-900/40"
            >
              <div class="space-y-1.5 flex-1">
                <div class="flex items-center gap-2">
                  <Skeleton class="h-3.5 w-28" />
                  <Skeleton class="h-4 w-16" />
                </div>
                <Skeleton class="h-3 w-52" />
              </div>
              <Skeleton class="w-6 h-6 rounded shrink-0" />
            </div>
          </div>
          <div v-else-if="schedules.length === 0" class="text-xs text-zinc-500 text-center py-6">
            {{ t('workspace.noSchedules') }}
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
              :aria-label="t('workspace.deleteScheduleTitle')"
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
