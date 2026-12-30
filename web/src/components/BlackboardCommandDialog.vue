<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  History,
  Pencil,
  Play,
  Plus,
  RotateCcw,
  Trash2,
  X,
} from 'lucide-vue-next'
import { api, extractApiError } from '@/services/api'
import ChatMarkdown from '@/components/ChatMarkdown.vue'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import type { WorkspaceAgentItem } from '@/components/hex3d/HexWorkspace3D.vue'
import { toggleMarkdownCheckboxAt } from '@/lib/markdown'
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from '@/components/ui/dialog'

export interface BlackboardGuardrail {
  id: string
  key: string
  value: string
  updated_at?: string
}

export interface BlackboardDecision {
  id: string
  question: string
  context?: string
  options?: string[]
  agent_id?: string | null
  task_id?: string | null
  raised_by_slug?: string
  raised_by_name?: string
  status: 'open' | 'resolved'
  resolution?: string
  resolved_by?: string
  created_at?: string
  resolved_at?: string | null
}

export interface BlackboardHistoryEntry {
  version: number
  updated_by: string
  actor_type?: string
  summary?: string
  content: string
  guardrails?: BlackboardGuardrail[]
  updated_at?: string
}

export interface BlackboardFullState {
  content: string
  version: number
  updated_by: string
  updated_at?: string | null
  guardrails: BlackboardGuardrail[]
  decisions: BlackboardDecision[]
  history: BlackboardHistoryEntry[]
}

export interface BlackboardObjectiveItem {
  id: string
  title: string
  description: string
  progress: number
  status: string
  created_at?: string
}

export interface BlackboardTaskItem {
  id: string
  title: string
  description: string
  status: string
  priority: string
  objective_id: string | null
  assignee_agent_id: string | null
}

interface EnrichedObjectiveGroup {
  id: string
  title: string
  isSynthetic?: boolean
  blockedSteps: BlackboardTaskItem[]
  visibleSteps: BlackboardTaskItem[]
  inProgressSteps: BlackboardTaskItem[]
  todoSteps: BlackboardTaskItem[]
  doneSteps: BlackboardTaskItem[]
  doneCount: number
  totalCount: number
  progressPct: number
}

type StatusFilter = 'all' | 'blocked' | 'in_progress' | 'todo' | 'done'

const UNCLASSIFIED_KEY = '__unclassified__'

const props = defineProps<{
  open: boolean
  workspaceId: string
  workspaceName?: string
  blackboard: BlackboardFullState
  agents: WorkspaceAgentItem[]
  seatedAgentIds: Set<string>
  objectives: BlackboardObjectiveItem[]
  tasks: BlackboardTaskItem[]
}>()

const emit = defineEmits<{
  (e: 'update:open', value: boolean): void
  (e: 'blackboard-changed', next: BlackboardFullState): void
  (e: 'objectives-changed'): void
  (e: 'tasks-changed'): void
}>()

const { t } = useI18n()

const activeTab = ref<'progress' | 'rules'>('progress')
const statusFilter = ref<StatusFilter>('all')
const errorMsg = ref('')

//进展视图状态
const expandedIds = ref<Set<string>>(new Set())
const newObjectiveTitle = ref('')
const selectedLeadId = ref('')
const newObjectiveInputRef = ref<HTMLInputElement | null>(null)
const creatingObjective = ref(false)
const launchingObjectiveId = ref('')

const editingObjectiveId = ref<string | null>(null)
const editObjectiveTitle = ref('')

const stepDrafts = reactive<Record<string, string>>({})
const stepAssignees = reactive<Record<string, string>>({})
const creatingStepFor = ref('')
const dispatchingStepId = ref('')

const blockerDrafts = reactive<Record<string, string>>({})
const resolvingTaskId = ref('')
const showCompletedObjectives = ref(false)

//规则视图状态
const rulesMode = ref<'read' | 'edit'>('read')
const rulesDraft = ref('')
const rulesTextareaRef = ref<HTMLTextAreaElement | null>(null)
const savingRules = ref(false)
const historyOpen = ref(false)
const rollingBackVersion = ref<number | null>(null)

const agentMap = computed(() => {
  const map = new Map<string, WorkspaceAgentItem>()
  for (const ag of props.agents) {
    map.set(ag.id, ag)
  }
  return map
})

const seatedAgents = computed(() =>
  props.agents.filter((a) => props.seatedAgentIds.has(a.id)),
)

const seatedOnlineCount = computed(() =>
  seatedAgents.value.filter((a) => a.device_online !== false && a.runtime_state !== 'offline').length,
)

const orderedRosterAgents = computed(() => {
  return [...props.agents].sort((a, b) => {
    const aSeated = props.seatedAgentIds.has(a.id) ? 1 : 0
    const bSeated = props.seatedAgentIds.has(b.id) ? 1 : 0
    if (bSeated !== aSeated) return bSeated - aSeated
    const aCoord = a.is_coordinator ? 1 : 0
    const bCoord = b.is_coordinator ? 1 : 0
    return bCoord - aCoord
  })
})

const liveBusyAgents = computed(() =>
  props.agents.filter(
    (a) =>
      a.runtime_state === 'thinking' ||
      a.runtime_state === 'tool_running' ||
      a.runtime_state === 'replying',
  ),
)

function getAgentLabel(agentId: string | null | undefined): string {
  if (!agentId) return ''
  const ag = agentMap.value.get(agentId)
  return ag ? ag.display_name || ag.slug : ''
}

function formatWorkerState(ag: WorkspaceAgentItem): string {
  if (ag.device_online === false || ag.runtime_state === 'offline') return t('common.offline')
  if (ag.runtime_state === 'thinking') return t('workspace.stateThinking')
  if (ag.runtime_state === 'tool_running') return t('workspace.stateToolRunning')
  if (ag.runtime_state === 'replying') return t('workspace.stateReplying')
  if (ag.runtime_state === 'error') return t('common.error')
  return t('common.idle')
}

function workerStatusDotClass(ag: WorkspaceAgentItem): string {
  if (ag.device_online === false || ag.runtime_state === 'offline') return 'bg-zinc-600'
  if (
    ag.runtime_state === 'thinking' ||
    ag.runtime_state === 'tool_running' ||
    ag.runtime_state === 'replying'
  ) {
    return 'bg-amber-400 animate-pulse'
  }
  if (ag.runtime_state === 'error') return 'bg-red-500'
  return 'bg-emerald-400'
}

function workerStatusTextClass(ag: WorkspaceAgentItem): string {
  if (ag.device_online === false || ag.runtime_state === 'offline') return 'text-zinc-500'
  if (
    ag.runtime_state === 'thinking' ||
    ag.runtime_state === 'tool_running' ||
    ag.runtime_state === 'replying'
  ) {
    return 'text-amber-300'
  }
  if (ag.runtime_state === 'error') return 'text-red-400'
  return 'text-zinc-300'
}

const activeObjectivesRaw = computed(() =>
  props.objectives.filter((o) => o.status !== 'done'),
)

const completedObjectives = computed(() =>
  props.objectives.filter((o) => o.status === 'done'),
)

function buildStepBuckets(items: BlackboardTaskItem[], fallbackPct = 0) {
  const blockedSteps: BlackboardTaskItem[] = []
  const inProgressSteps: BlackboardTaskItem[] = []
  const todoSteps: BlackboardTaskItem[] = []
  const doneSteps: BlackboardTaskItem[] = []

  for (const item of items) {
    if (item.status === 'blocked') {
      blockedSteps.push(item)
    } else if (item.status === 'in_progress') {
      inProgressSteps.push(item)
    } else if (item.status === 'done') {
      doneSteps.push(item)
    } else {
      todoSteps.push(item)
    }
  }

  const totalCount = items.length
  const progressPct = totalCount > 0 ? Math.round((doneSteps.length * 100) / totalCount) : fallbackPct

  return {
    blockedSteps,
    inProgressSteps,
    todoSteps,
    doneSteps,
    visibleSteps: [...inProgressSteps, ...todoSteps, ...doneSteps],
    doneCount: doneSteps.length,
    totalCount,
    progressPct,
  }
}

const activeObjectiveGroups = computed<EnrichedObjectiveGroup[]>(() => {
  const validObjIds = new Set(props.objectives.map((o) => o.id))
  const byObj = new Map<string, BlackboardTaskItem[]>()
  const orphans: BlackboardTaskItem[] = []

  for (const tk of props.tasks) {
    if (tk.objective_id && validObjIds.has(tk.objective_id)) {
      const arr = byObj.get(tk.objective_id) || []
      arr.push(tk)
      byObj.set(tk.objective_id, arr)
    } else {
      orphans.push(tk)
    }
  }

  const groups: EnrichedObjectiveGroup[] = activeObjectivesRaw.value.map((obj) => {
    const buckets = buildStepBuckets(byObj.get(obj.id) || [], obj.progress || 0)
    return {
      id: obj.id,
      title: obj.title,
      ...buckets,
    }
  })

  const activeOrphans = orphans.filter((tk) => tk.status !== 'done')
  if (activeOrphans.length > 0 || (groups.length === 0 && orphans.length > 0)) {
    const buckets = buildStepBuckets(orphans)
    groups.push({
      id: UNCLASSIFIED_KEY,
      title: t('workspace.bbUnclassifiedGroup'),
      isSynthetic: true,
      ...buckets,
    })
  }

  return groups
})

//顶部四态态势计数：阻塞 / 进行中 / 待办 / 已完成
const totalBlockedCount = computed(() =>
  props.tasks.filter((tk) => tk.status === 'blocked').length,
)

const totalInProgressCount = computed(() => {
  const stepRunning = props.tasks.filter((tk) => tk.status === 'in_progress').length
  return Math.max(stepRunning, liveBusyAgents.value.length)
})

const totalTodoCount = computed(() => {
  const todoSteps = props.tasks.filter((tk) => tk.status === 'todo' || tk.status === 'review').length
  const unstartedObjs = activeObjectiveGroups.value.filter((g) => !g.isSynthetic && g.totalCount === 0).length
  return todoSteps + unstartedObjs
})

const totalDoneCount = computed(() => {
  const doneSteps = props.tasks.filter((tk) => tk.status === 'done').length
  return doneSteps + completedObjectives.value.length
})

const telemetryMetrics = computed(() => [
  {
    key: 'blocked' as StatusFilter,
    label: t('workspace.statusBlocked'),
    count: totalBlockedCount.value,
    numClass: totalBlockedCount.value > 0 ? 'text-amber-400' : 'text-zinc-600',
  },
  {
    key: 'in_progress' as StatusFilter,
    label: t('workspace.statusInProgress'),
    count: totalInProgressCount.value,
    numClass: totalInProgressCount.value > 0 ? 'text-amber-200' : 'text-zinc-600',
  },
  {
    key: 'todo' as StatusFilter,
    label: t('workspace.statusTodo'),
    count: totalTodoCount.value,
    numClass: totalTodoCount.value > 0 ? 'text-zinc-100' : 'text-zinc-600',
  },
  {
    key: 'done' as StatusFilter,
    label: t('workspace.statusDone'),
    count: totalDoneCount.value,
    numClass: totalDoneCount.value > 0 ? 'text-emerald-400' : 'text-zinc-600',
  },
])

const filteredObjectiveGroups = computed(() => {
  if (statusFilter.value === 'all') return activeObjectiveGroups.value
  return activeObjectiveGroups.value.filter((g) => {
    if (statusFilter.value === 'blocked') return g.blockedSteps.length > 0
    if (statusFilter.value === 'in_progress') return g.inProgressSteps.length > 0
    if (statusFilter.value === 'todo') return g.todoSteps.length > 0 || g.totalCount === 0
    if (statusFilter.value === 'done') return g.doneSteps.length > 0
    return true
  })
})

function toggleStatusFilter(next: StatusFilter) {
  statusFilter.value = statusFilter.value === next ? 'all' : next
  if (statusFilter.value === 'done' && completedObjectives.value.length > 0) {
    showCompletedObjectives.value = true
  }
}

//兼容合并旧版guardrails字段，保存时统一收敛至纯Markdown规则正文
const effectiveRulesMarkdown = computed(() => {
  const body = (props.blackboard.content || '').trim()
  const legacyRules = (props.blackboard.guardrails || []).filter((g) => g.key && g.value)
  if (legacyRules.length === 0) return body
  const missingLines = legacyRules
    .filter((g) => !body.includes(g.key))
    .map((g) => `- **${g.key}**：${g.value}`)
  if (missingLines.length === 0) return body
  return body ? `${missingLines.join('\n')}\n\n${body}` : missingLines.join('\n')
})

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return
    errorMsg.value = ''
    statusFilter.value = 'all'
    rulesMode.value = 'read'
    historyOpen.value = false
    editingObjectiveId.value = null
    if (activeObjectiveGroups.value.length === 1 && activeObjectiveGroups.value[0].totalCount > 0) {
      expandedIds.value = new Set([activeObjectiveGroups.value[0].id])
    }
  },
)

function toggleExpand(groupId: string) {
  if (editingObjectiveId.value === groupId) return
  const next = new Set(expandedIds.value)
  if (next.has(groupId)) {
    next.delete(groupId)
  } else {
    next.add(groupId)
  }
  expandedIds.value = next
}

function pickWorkerForObjective(ag: WorkspaceAgentItem) {
  selectedLeadId.value = selectedLeadId.value === ag.id ? '' : ag.id
  nextTick(() => {
    newObjectiveInputRef.value?.focus()
  })
}

function formatGroupActiveSummary(group: EnrichedObjectiveGroup): string {
  if (group.inProgressSteps.length === 0) return ''
  if (group.inProgressSteps.length === 1) {
    const workerName = getAgentLabel(group.inProgressSteps[0].assignee_agent_id)
    if (workerName) {
      return t('workspace.bbWorkerActiveSummary', { name: workerName })
    }
    return t('workspace.statusInProgress')
  }
  return t('workspace.bbMultiActiveSummary', { count: group.inProgressSteps.length })
}

function groupDotClass(group: EnrichedObjectiveGroup): string {
  if (group.blockedSteps.length > 0) {
    return 'bg-amber-400 animate-pulse shadow-[0_0_8px_rgba(251,191,36,0.75)]'
  }
  if (group.inProgressSteps.length > 0) {
    return 'bg-amber-300 animate-pulse'
  }
  if (group.totalCount > 0 && group.doneCount === group.totalCount) {
    return 'bg-emerald-400'
  }
  return 'bg-zinc-600'
}

async function submitNewObjective(autoDispatch: boolean) {
  const title = newObjectiveTitle.value.trim()
  if (!title || creatingObjective.value) return
  creatingObjective.value = true
  errorMsg.value = ''
  try {
    const { data } = await api.post(`/workspaces/${props.workspaceId}/objectives`, {
      title,
      lead_agent_id: selectedLeadId.value || null,
      auto_dispatch: autoDispatch,
    })
    newObjectiveTitle.value = ''
    statusFilter.value = 'all'
    if (data?.id) {
      const next = new Set(expandedIds.value)
      next.add(data.id)
      expandedIds.value = next
    }
    emit('objectives-changed')
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    creatingObjective.value = false
  }
}

async function kickoffObjective(objectiveId: string) {
  if (launchingObjectiveId.value) return
  launchingObjectiveId.value = objectiveId
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/objectives/${objectiveId}/kickoff`, {
      lead_agent_id: selectedLeadId.value || null,
    })
    const next = new Set(expandedIds.value)
    next.add(objectiveId)
    expandedIds.value = next
    emit('objectives-changed')
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    launchingObjectiveId.value = ''
  }
}

function startRenameObjective(group: EnrichedObjectiveGroup) {
  if (group.isSynthetic) return
  editingObjectiveId.value = group.id
  editObjectiveTitle.value = group.title
}

async function saveRenameObjective(objectiveId: string) {
  const clean = editObjectiveTitle.value.trim()
  if (!clean) {
    editingObjectiveId.value = null
    return
  }
  errorMsg.value = ''
  try {
    await api.patch(`/workspaces/${props.workspaceId}/objectives/${objectiveId}`, { title: clean })
    editingObjectiveId.value = null
    emit('objectives-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  }
}

async function setObjectiveStatus(objectiveId: string, statusVal: 'active' | 'done') {
  errorMsg.value = ''
  try {
    await api.patch(`/workspaces/${props.workspaceId}/objectives/${objectiveId}`, { status: statusVal })
    emit('objectives-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  }
}

async function removeObjective(objectiveId: string) {
  errorMsg.value = ''
  try {
    await api.delete(`/workspaces/${props.workspaceId}/objectives/${objectiveId}`)
    emit('objectives-changed')
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  }
}

async function submitNewStep(groupId: string) {
  const title = (stepDrafts[groupId] || '').trim()
  if (!title || creatingStepFor.value) return
  creatingStepFor.value = groupId
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/tasks`, {
      title,
      objective_id: groupId === UNCLASSIFIED_KEY ? null : groupId,
      assignee_agent_id: stepAssignees[groupId] || null,
    })
    stepDrafts[groupId] = ''
    stepAssignees[groupId] = ''
    emit('tasks-changed')
    emit('objectives-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.createTaskFailed'))
  } finally {
    creatingStepFor.value = ''
  }
}

async function toggleStepDone(step: BlackboardTaskItem) {
  const nextStatus = step.status === 'done' ? 'todo' : 'done'
  errorMsg.value = ''
  try {
    await api.patch(`/workspaces/${props.workspaceId}/tasks/${step.id}`, { status: nextStatus })
    emit('tasks-changed')
    emit('objectives-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.updateTaskFailed'))
  }
}

async function updateStepAssignee(step: BlackboardTaskItem, nextAgentId: string) {
  errorMsg.value = ''
  try {
    await api.patch(`/workspaces/${props.workspaceId}/tasks/${step.id}`, {
      assignee_agent_id: nextAgentId || null,
      clear_assignee: !nextAgentId,
    })
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.updateTaskFailed'))
  }
}

async function dispatchStep(step: BlackboardTaskItem) {
  if (dispatchingStepId.value) return
  dispatchingStepId.value = step.id
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/tasks/${step.id}/dispatch`)
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.dispatchTaskFailed'))
  } finally {
    dispatchingStepId.value = ''
  }
}

async function removeStep(taskId: string) {
  errorMsg.value = ''
  try {
    await api.delete(`/workspaces/${props.workspaceId}/tasks/${taskId}`)
    emit('tasks-changed')
    emit('objectives-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.deleteTaskFailed'))
  }
}

async function submitUnblock(step: BlackboardTaskItem) {
  const ruling = (blockerDrafts[step.id] || '').trim()
  if (!ruling || resolvingTaskId.value) return
  resolvingTaskId.value = step.id
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/tasks/${step.id}/resolve-blocker`, {
      resolution: ruling,
      dispatch: Boolean(step.assignee_agent_id),
    })
    delete blockerDrafts[step.id]
    emit('tasks-changed')
    emit('objectives-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    resolvingTaskId.value = ''
  }
}

function enterEditRules() {
  rulesDraft.value = effectiveRulesMarkdown.value
  historyOpen.value = false
  rulesMode.value = 'edit'
  nextTick(() => {
    rulesTextareaRef.value?.focus()
  })
}

async function saveRules() {
  if (savingRules.value) return
  savingRules.value = true
  errorMsg.value = ''
  try {
    const { data } = await api.put(`/workspaces/${props.workspaceId}/blackboard`, {
      content: rulesDraft.value,
      guardrails: [],
      summary: 'Updated Office Rules',
    })
    emit('blackboard-changed', data)
    rulesMode.value = 'read'
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.saveBlackboardFailed'))
  } finally {
    savingRules.value = false
  }
}

async function onToggleRulesCheckbox(taskIdx: number) {
  const updated = toggleMarkdownCheckboxAt(effectiveRulesMarkdown.value, taskIdx)
  if (updated === effectiveRulesMarkdown.value) return
  errorMsg.value = ''
  try {
    const { data } = await api.put(`/workspaces/${props.workspaceId}/blackboard`, {
      content: updated,
      guardrails: [],
      summary: 'Updated checklist in Office Rules',
    })
    emit('blackboard-changed', data)
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.saveBlackboardFailed'))
  }
}

async function rollbackToVersion(ver: number) {
  if (rollingBackVersion.value !== null) return
  rollingBackVersion.value = ver
  errorMsg.value = ''
  try {
    const { data } = await api.post(`/workspaces/${props.workspaceId}/blackboard/rollback`, {
      target_version: ver,
    })
    emit('blackboard-changed', data)
    rulesDraft.value = data.content || ''
    rulesMode.value = 'read'
    historyOpen.value = false
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    rollingBackVersion.value = null
  }
}

function formatTimeShort(iso?: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent
      :show-close-button="false"
      class="sm:max-w-[740px] w-[calc(100vw-28px)] h-[540px] max-h-[calc(100vh-40px)] p-0 gap-0 rounded-[5px] overflow-hidden bg-[#0b0b0d] border border-zinc-800/85 shadow-[0_28px_80px_rgba(0,0,0,0.88)] focus:outline-none focus-visible:outline-none focus-visible:ring-0 flex flex-col text-xs"
      @open-auto-focus.prevent="newObjectiveInputRef?.focus()"
    >
      <!--全境封锁风1px顶部琥珀扫描细线-->
      <div class="h-px w-full bg-gradient-to-r from-amber-400/80 via-amber-500/25 to-transparent shrink-0" />

      <!--固定48px战术顶栏：统一13px无行高偏移基线，全部文案严格共线-->
      <div class="h-12 px-5 border-b border-zinc-800/80 bg-[#0e0e11] flex items-center justify-between gap-4 shrink-0">
        <div class="flex items-center h-full min-w-0">
          <div class="flex items-center h-full min-w-0">
            <span class="w-1.5 h-1.5 bg-amber-400 rotate-45 shadow-[0_0_8px_rgba(251,191,36,0.75)] mr-2.5 shrink-0" />
            <DialogTitle class="text-[13px] leading-none font-semibold text-zinc-100 shrink-0">
              {{ t('workspace.blackboard') }}
            </DialogTitle>
            <template v-if="workspaceName">
              <span class="hidden sm:block h-3.5 w-px bg-zinc-800 mx-3 shrink-0" />
              <span class="hidden sm:block text-[13px] leading-none text-zinc-400 truncate max-w-[190px]">
                {{ workspaceName }}
              </span>
            </template>
          </div>

          <span class="hidden sm:block h-3.5 w-px bg-zinc-800/70 mx-5 shrink-0" />

          <nav class="flex items-center h-full gap-6 ml-4 sm:ml-0">
            <button
              type="button"
              class="relative h-full inline-flex items-center gap-1.5 text-[13px] leading-none transition-colors cursor-pointer focus:outline-none focus-visible:outline-none"
              :class="
                activeTab === 'progress'
                  ? 'text-zinc-100 font-medium'
                  : 'text-zinc-500 hover:text-zinc-200'
              "
              @click="activeTab = 'progress'"
            >
              <span>{{ t('workspace.bbTabProgress') }}</span>
              <span
                v-if="totalBlockedCount > 0"
                class="px-1.5 py-0.5 rounded-[3px] text-[10px] font-mono bg-amber-500/20 text-amber-300 leading-none"
              >
                {{ totalBlockedCount }}
              </span>
              <span
                v-if="activeTab === 'progress'"
                class="absolute bottom-0 left-0 right-0 h-[2px] bg-amber-400"
              />
            </button>

            <button
              type="button"
              class="relative h-full inline-flex items-center gap-1.5 text-[13px] leading-none transition-colors cursor-pointer focus:outline-none focus-visible:outline-none"
              :class="
                activeTab === 'rules'
                  ? 'text-zinc-100 font-medium'
                  : 'text-zinc-500 hover:text-zinc-200'
              "
              @click="activeTab = 'rules'"
            >
              <span>{{ t('workspace.bbTabRules') }}</span>
              <span
                v-if="activeTab === 'rules'"
                class="absolute bottom-0 left-0 right-0 h-[2px] bg-amber-400"
              />
            </button>
          </nav>
        </div>

        <div class="flex items-center gap-2 shrink-0">
          <template v-if="activeTab === 'progress'">
            <span class="inline-flex items-center gap-1.5 text-xs leading-none text-zinc-400 mr-1">
              <span
                class="w-1.5 h-1.5 rounded-full shrink-0"
                :class="seatedOnlineCount > 0 ? 'bg-emerald-400' : 'bg-zinc-600'"
              />
              <span>{{ t('workspace.roundtableSeatedBadge', { seated: seatedAgents.length, total: agents.length }) }}</span>
            </span>
          </template>

          <template v-else>
            <template v-if="rulesMode === 'read'">
              <button
                v-if="blackboard.history.length > 0"
                type="button"
                :title="t('workspace.bbHistoryTitle')"
                class="h-7 w-7 rounded-[4px] border border-zinc-800 bg-zinc-900/80 inline-flex items-center justify-center transition-colors cursor-pointer focus:outline-none"
                :class="
                  historyOpen
                    ? 'border-amber-500/45 text-amber-300'
                    : 'text-zinc-400 hover:text-zinc-100 hover:border-zinc-700'
                "
                @click="historyOpen = !historyOpen"
              >
                <History class="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                class="h-7 px-3 rounded-[4px] border border-zinc-800 bg-zinc-900/90 hover:border-amber-500/45 text-xs leading-none text-zinc-200 hover:text-amber-300 inline-flex items-center transition-colors cursor-pointer focus:outline-none"
                @click="enterEditRules"
              >
                {{ t('workspace.bbEditRulesBtn') }}
              </button>
            </template>
            <template v-else>
              <button
                type="button"
                class="h-7 px-2.5 rounded-[4px] border border-zinc-800 bg-zinc-900 hover:border-zinc-700 text-xs leading-none text-zinc-300 hover:text-zinc-100 inline-flex items-center transition-colors cursor-pointer focus:outline-none"
                @click="rulesMode = 'read'"
              >
                {{ t('common.cancel') }}
              </button>
              <button
                type="button"
                class="h-7 px-3 rounded-[4px] bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-xs leading-none inline-flex items-center transition-colors cursor-pointer focus:outline-none"
                :disabled="savingRules"
                @click="saveRules"
              >
                {{ savingRules ? t('common.saving') : t('common.save') }}
              </button>
            </template>
          </template>

          <button
            type="button"
            :title="t('common.close')"
            class="h-7 w-7 rounded-[4px] text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/70 inline-flex items-center justify-center transition-colors cursor-pointer focus:outline-none"
            @click="emit('update:open', false)"
          >
            <X class="w-4 h-4" />
          </button>
        </div>
      </div>

      <!--错误提示条-->
      <div
        v-if="errorMsg"
        class="px-5 py-1.5 border-b border-red-500/35 bg-red-950/30 text-red-300 text-[11px] flex items-center justify-between gap-2 shrink-0"
      >
        <span>{{ errorMsg }}</span>
        <button type="button" class="text-red-300 hover:text-red-100 cursor-pointer" @click="errorMsg = ''">
          <X class="w-3.5 h-3.5" />
        </button>
      </div>

      <!--视图一：进展（固定三段式：顶部四态态势条 + 中部目标与在席工蜂区 + 底部下达推进指令栏）-->
      <div v-if="activeTab === 'progress'" class="flex-1 min-h-0 flex flex-col overflow-hidden">
        <!--第一段：扁平四态态势栏（点击任意状态可过滤）-->
        <div class="grid grid-cols-4 border-b border-zinc-800/75 bg-zinc-950/80 divide-x divide-zinc-800/60 shrink-0">
          <button
            v-for="metric in telemetryMetrics"
            :key="metric.key"
            type="button"
            class="px-4 py-2.5 flex items-center justify-between transition-colors cursor-pointer relative hover:bg-zinc-900/50"
            :class="statusFilter === metric.key ? 'bg-zinc-900/80' : ''"
            @click="toggleStatusFilter(metric.key)"
          >
            <span
              class="text-xs"
              :class="statusFilter === metric.key ? 'text-amber-300 font-medium' : 'text-zinc-400'"
            >
              {{ metric.label }}
            </span>
            <span class="font-mono text-lg font-semibold tabular-nums leading-none" :class="metric.numClass">
              {{ metric.count }}
            </span>
            <span
              v-if="statusFilter === metric.key"
              class="absolute bottom-0 left-0 right-0 h-[2px] bg-amber-400"
            />
          </button>
        </div>

        <!--第二段：可滚动目标与在席工蜂主舞台-->
        <div class="flex-1 min-h-0 overflow-y-auto flex flex-col">
          <!--实时运行中工蜂脉冲带（工蜂在对话或终端活跃执行时同步透出）-->
          <div
            v-if="liveBusyAgents.length > 0"
            class="px-5 py-2 border-b border-amber-500/20 bg-amber-500/[0.04] flex items-center gap-3 flex-wrap shrink-0"
          >
            <div
              v-for="busy in liveBusyAgents"
              :key="busy.id"
              class="inline-flex items-center gap-1.5 text-[11px] font-mono text-amber-200"
            >
              <span class="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
              <ProviderGlyph :provider-id="busy.provider_id" class="w-3.5 h-3.5" />
              <span>@{{ busy.display_name || busy.slug }}</span>
              <span class="text-amber-400/85">{{ formatWorkerState(busy) }}</span>
            </div>
          </div>

          <!--情况A：存在匹配的目标列表-->
          <div v-if="filteredObjectiveGroups.length > 0" class="divide-y divide-zinc-800/60">
            <div v-for="group in filteredObjectiveGroups" :key="group.id" class="group/obj">
              <!--一级目标行-->
              <div
                class="px-5 py-3 flex items-center gap-3 hover:bg-zinc-900/45 transition-colors cursor-pointer select-none"
                @click="toggleExpand(group.id)"
              >
                <ChevronDown
                  v-if="expandedIds.has(group.id)"
                  class="w-3.5 h-3.5 text-zinc-400 shrink-0"
                />
                <ChevronRight
                  v-else
                  class="w-3.5 h-3.5 text-zinc-500 shrink-0"
                />

                <span class="w-2 h-2 rounded-full shrink-0" :class="groupDotClass(group)" />

                <template v-if="editingObjectiveId === group.id">
                  <input
                    v-model="editObjectiveTitle"
                    type="text"
                    class="flex-1 bg-zinc-900 px-2.5 py-1 rounded-[3px] border border-amber-500/50 text-[13px] text-zinc-100 focus:outline-none"
                    @click.stop
                    @keydown.enter.prevent="saveRenameObjective(group.id)"
                    @keydown.esc.prevent="editingObjectiveId = null"
                  />
                  <button
                    type="button"
                    class="p-1 rounded text-emerald-400 hover:bg-zinc-800 shrink-0 cursor-pointer"
                    @click.stop="saveRenameObjective(group.id)"
                  >
                    <Check class="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    class="p-1 rounded text-zinc-400 hover:bg-zinc-800 shrink-0 cursor-pointer"
                    @click.stop="editingObjectiveId = null"
                  >
                    <X class="w-3.5 h-3.5" />
                  </button>
                </template>

                <template v-else>
                  <span class="text-[13px] font-medium text-zinc-100 truncate flex-1">
                    {{ group.title }}
                  </span>

                  <span
                    v-if="group.blockedSteps.length > 0"
                    class="text-[11px] font-medium text-amber-300 shrink-0"
                  >
                    {{ t('workspace.bbBlockedCountShort', { count: group.blockedSteps.length }) }}
                  </span>
                  <span
                    v-else-if="group.inProgressSteps.length > 0"
                    class="text-[11px] font-mono text-amber-200/90 truncate max-w-[160px] shrink-0"
                  >
                    {{ formatGroupActiveSummary(group) }}
                  </span>

                  <!--微缩战术进度条 + 计数-->
                  <div v-if="group.totalCount > 0" class="flex items-center gap-2 shrink-0">
                    <div class="w-11 h-[2px] bg-zinc-800 rounded-full overflow-hidden">
                      <div
                        class="h-full transition-all duration-300"
                        :class="group.doneCount === group.totalCount ? 'bg-emerald-400' : 'bg-amber-400'"
                        :style="{ width: `${group.progressPct}%` }"
                      />
                    </div>
                    <span
                      class="font-mono text-[11px] tabular-nums"
                      :class="group.doneCount === group.totalCount ? 'text-emerald-400' : 'text-zinc-400'"
                    >
                      {{ group.doneCount }}/{{ group.totalCount }}
                    </span>
                  </div>

                  <!--未在运行的目标可直接一键推进-->
                  <button
                    v-if="
                      !group.isSynthetic &&
                      group.inProgressSteps.length === 0 &&
                      group.blockedSteps.length === 0 &&
                      (group.totalCount === 0 || group.doneCount < group.totalCount)
                    "
                    type="button"
                    class="h-6 px-2 rounded-[3px] border border-amber-500/35 bg-amber-500/10 hover:bg-amber-500/20 text-[11px] font-medium text-amber-300 inline-flex items-center gap-1 transition-colors cursor-pointer shrink-0"
                    :disabled="launchingObjectiveId === group.id"
                    @click.stop="kickoffObjective(group.id)"
                  >
                    <Play class="w-2.5 h-2.5 fill-current" />
                    <span>{{ t('workspace.bbRunObjectiveBtn') }}</span>
                  </button>

                  <!--悬停二级管理动作-->
                  <div
                    v-if="!group.isSynthetic"
                    class="opacity-0 group-hover/obj:opacity-100 transition-opacity flex items-center gap-0.5 shrink-0"
                    @click.stop
                  >
                    <button
                      type="button"
                      :title="t('workspace.bbCompleteObjectiveTitle')"
                      class="p-1 rounded text-zinc-400 hover:text-emerald-400 hover:bg-zinc-800 transition-colors cursor-pointer"
                      @click="setObjectiveStatus(group.id, 'done')"
                    >
                      <Check class="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      :title="t('workspace.bbRenameObjectiveTitle')"
                      class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800 transition-colors cursor-pointer"
                      @click="startRenameObjective(group)"
                    >
                      <Pencil class="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      :title="t('common.delete')"
                      class="p-1 rounded text-zinc-500 hover:text-red-400 hover:bg-zinc-800 transition-colors cursor-pointer"
                      @click="removeObjective(group.id)"
                    >
                      <Trash2 class="w-3 h-3" />
                    </button>
                  </div>
                </template>
              </div>

              <!--一级阻塞直出卡片（无需展开即可拍板解除）-->
              <div v-if="group.blockedSteps.length > 0" class="px-5 pb-3 space-y-2">
                <div
                  v-for="blk in group.blockedSteps"
                  :key="blk.id"
                  class="rounded-[4px] border border-amber-500/30 bg-amber-500/[0.05] px-3.5 py-2.5 space-y-1.5"
                >
                  <div class="flex items-start justify-between gap-2">
                    <div class="flex items-start gap-2 min-w-0">
                      <AlertTriangle class="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
                      <span class="text-xs font-medium text-amber-100 leading-snug break-words">
                        {{ blk.title }}
                      </span>
                    </div>
                    <div class="flex items-center gap-1.5 shrink-0">
                      <span
                        v-if="blk.assignee_agent_id"
                        class="text-[11px] font-mono text-amber-300/85"
                      >
                        @{{ getAgentLabel(blk.assignee_agent_id) }}
                      </span>
                      <button
                        type="button"
                        :title="t('workspace.deleteTaskTitle')"
                        class="p-0.5 rounded text-zinc-500 hover:text-red-400 cursor-pointer"
                        @click="removeStep(blk.id)"
                      >
                        <Trash2 class="w-3 h-3" />
                      </button>
                    </div>
                  </div>

                  <div
                    v-if="blk.description && blk.description.trim() !== blk.title.trim()"
                    class="text-[11px] text-zinc-300 leading-relaxed pl-5.5 whitespace-pre-line max-h-24 overflow-y-auto"
                  >
                    {{ blk.description }}
                  </div>

                  <div class="pl-5.5 flex items-center gap-1.5 pt-0.5">
                    <input
                      v-model="blockerDrafts[blk.id]"
                      type="text"
                      :placeholder="t('workspace.bbUnblockPlaceholder')"
                      class="flex-1 h-7 px-2.5 rounded-[3px] bg-zinc-950/90 border border-zinc-800 focus:border-amber-500/50 text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
                      @keydown.enter.prevent="submitUnblock(blk)"
                    />
                    <button
                      type="button"
                      class="h-7 px-3 rounded-[3px] bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-[11px] transition-colors cursor-pointer shrink-0"
                      :disabled="resolvingTaskId === blk.id || !(blockerDrafts[blk.id] || '').trim()"
                      @click="submitUnblock(blk)"
                    >
                      {{ t('workspace.bbUnblockBtn') }}
                    </button>
                  </div>
                </div>
              </div>

              <!--二级步骤导轨（展开目标时显示）-->
              <div
                v-if="expandedIds.has(group.id)"
                class="ml-8 mr-5 mb-3 pl-3.5 border-l border-zinc-800/80 space-y-0.5"
              >
                <div
                  v-for="step in group.visibleSteps"
                  :key="step.id"
                  class="group/step flex items-center gap-2.5 py-1.5 px-2 rounded-[3px] hover:bg-zinc-900/60 transition-colors"
                >
                  <button
                    type="button"
                    class="shrink-0 flex items-center justify-center cursor-pointer"
                    @click="toggleStepDone(step)"
                  >
                    <span
                      v-if="step.status === 'done'"
                      class="w-3.5 h-3.5 rounded-full bg-emerald-500/20 border border-emerald-500/60 text-emerald-400 inline-flex items-center justify-center"
                    >
                      <Check class="w-2.5 h-2.5" />
                    </span>
                    <span
                      v-else-if="step.status === 'in_progress'"
                      class="w-3.5 h-3.5 rounded-full border border-amber-400/80 inline-flex items-center justify-center"
                    >
                      <span class="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
                    </span>
                    <span
                      v-else
                      class="w-3.5 h-3.5 rounded-full border border-zinc-600 group-hover/step:border-zinc-400 transition-colors"
                    />
                  </button>

                  <span
                    class="text-xs flex-1 min-w-0 truncate"
                    :class="
                      step.status === 'done'
                        ? 'text-zinc-500 line-through'
                        : step.status === 'in_progress'
                          ? 'text-zinc-100'
                          : 'text-zinc-300'
                    "
                  >
                    {{ step.title }}
                  </span>

                  <span
                    v-if="step.status === 'in_progress'"
                    class="text-[10px] font-mono text-amber-300/90 shrink-0"
                  >
                    {{ t('workspace.statusInProgress') }}
                  </span>

                  <select
                    v-if="agents.length > 0"
                    :value="step.assignee_agent_id || ''"
                    class="appearance-none bg-transparent text-[11px] font-mono focus:outline-none cursor-pointer text-right max-w-[128px] truncate transition-opacity"
                    :class="
                      step.assignee_agent_id
                        ? step.status === 'in_progress'
                          ? 'text-amber-300'
                          : 'text-zinc-400 hover:text-zinc-200'
                        : 'opacity-0 group-hover/step:opacity-100 text-zinc-500 hover:text-zinc-300'
                    "
                    @change="updateStepAssignee(step, ($event.target as HTMLSelectElement).value)"
                  >
                    <option value="" class="bg-zinc-950 text-zinc-400">
                      @{{ t('workspace.bbAssignShort') }}
                    </option>
                    <option
                      v-for="ag in agents"
                      :key="ag.id"
                      :value="ag.id"
                      class="bg-zinc-950 text-zinc-200"
                    >
                      @{{ ag.display_name || ag.slug }}
                    </option>
                  </select>

                  <div class="opacity-0 group-hover/step:opacity-100 transition-opacity flex items-center gap-0.5 shrink-0">
                    <button
                      v-if="step.status !== 'done' && step.status !== 'in_progress'"
                      type="button"
                      :title="t('workspace.dispatchTask')"
                      class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800 transition-colors cursor-pointer"
                      :disabled="dispatchingStepId === step.id"
                      @click="dispatchStep(step)"
                    >
                      <Play class="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      :title="t('workspace.deleteTaskTitle')"
                      class="p-1 rounded text-zinc-500 hover:text-red-400 hover:bg-zinc-800 transition-colors cursor-pointer"
                      @click="removeStep(step.id)"
                    >
                      <Trash2 class="w-3 h-3" />
                    </button>
                  </div>
                </div>

                <!--补充步骤单行输入-->
                <div class="flex items-center gap-2 py-1.5 px-2">
                  <Plus class="w-3.5 h-3.5 text-zinc-600 shrink-0" />
                  <input
                    v-model="stepDrafts[group.id]"
                    type="text"
                    :placeholder="t('workspace.bbAddStepPlaceholder')"
                    class="flex-1 bg-transparent text-xs text-zinc-200 placeholder:text-zinc-600 focus:outline-none"
                    @keydown.enter.prevent="submitNewStep(group.id)"
                  />
                  <select
                    v-if="(stepDrafts[group.id] || '').trim() && agents.length > 0"
                    v-model="stepAssignees[group.id]"
                    class="appearance-none bg-transparent text-[11px] font-mono text-zinc-400 hover:text-amber-300 focus:outline-none cursor-pointer max-w-[120px] truncate"
                  >
                    <option value="" class="bg-zinc-950 text-zinc-400">
                      @{{ t('workspace.bbAssignShort') }}
                    </option>
                    <option
                      v-for="ag in agents"
                      :key="ag.id"
                      :value="ag.id"
                      class="bg-zinc-950 text-zinc-200"
                    >
                      @{{ ag.display_name || ag.slug }}
                    </option>
                  </select>
                  <button
                    v-if="(stepDrafts[group.id] || '').trim()"
                    type="button"
                    class="text-[11px] text-amber-400 hover:text-amber-300 font-medium px-1.5 py-0.5 cursor-pointer shrink-0"
                    :disabled="creatingStepFor === group.id"
                    @click="submitNewStep(group.id)"
                  >
                    {{ t('common.add') }}
                  </button>
                </div>
              </div>
            </div>
          </div>

          <!--情况B：筛选状态下无条目-->
          <div
            v-else-if="statusFilter !== 'all' && !(statusFilter === 'done' && completedObjectives.length > 0)"
            class="flex-1 flex flex-col items-center justify-center gap-2.5 text-zinc-500 px-6"
          >
            <span>{{ t('workspace.bbFilterEmptyHint') }}</span>
            <button
              type="button"
              class="h-7 px-3 rounded-[4px] border border-zinc-800 bg-zinc-900 hover:border-amber-500/40 text-xs text-zinc-300 hover:text-amber-300 transition-colors cursor-pointer"
              @click="statusFilter = 'all'"
            >
              {{ t('workspace.bbClearFilterBtn') }}
            </button>
          </div>

          <!--情况C：尚无目标时直接展示真实在席工蜂态势列表（点击即可指定主责下达目标）-->
          <div v-else-if="activeObjectiveGroups.length === 0" class="flex-1 flex flex-col">
            <div class="px-5 pt-3.5 pb-2 flex items-center justify-between text-[11px] font-mono text-zinc-500">
              <span>{{ t('workspace.bbStandbyRosterTitle') }}</span>
              <span v-if="orderedRosterAgents.length > 0">{{ t('workspace.bbClickWorkerToTarget') }}</span>
            </div>

            <div
              v-if="orderedRosterAgents.length > 0"
              class="divide-y divide-zinc-800/45 border-y border-zinc-800/55"
            >
              <button
                v-for="ag in orderedRosterAgents"
                :key="ag.id"
                type="button"
                class="group w-full px-5 py-2.5 flex items-center justify-between gap-3 text-left transition-colors cursor-pointer"
                :class="
                  selectedLeadId === ag.id
                    ? 'bg-amber-500/[0.08]'
                    : 'hover:bg-zinc-900/55'
                "
                @click="pickWorkerForObjective(ag)"
              >
                <div class="flex items-center gap-2.5 min-w-0">
                  <ProviderGlyph :provider-id="ag.provider_id" class="w-4 h-4 shrink-0" />
                  <span
                    class="text-[13px] leading-none font-medium truncate"
                    :class="selectedLeadId === ag.id ? 'text-amber-200' : 'text-zinc-100'"
                  >
                    {{ ag.display_name || ag.slug }}
                  </span>
                  <span
                    v-if="ag.is_coordinator"
                    class="px-1.5 py-0.5 rounded-[3px] bg-amber-500/15 border border-amber-500/30 text-[10px] font-mono text-amber-300 leading-none shrink-0"
                  >
                    {{ t('workspace.bbCoordinatorTag') }}
                  </span>
                  <span v-if="ag.role_title" class="text-xs leading-none font-mono text-zinc-500 truncate">
                    {{ ag.role_title }}
                  </span>
                </div>

                <div class="flex items-center gap-3 shrink-0">
                  <span
                    v-if="selectedLeadId === ag.id"
                    class="text-[11px] font-mono text-amber-300"
                  >
                    @{{ ag.display_name || ag.slug }}
                  </span>
                  <span
                    v-else
                    class="text-[11px] text-amber-400/90 opacity-0 group-hover:opacity-100 transition-opacity"
                  >
                    {{ t('workspace.bbTargetThisWorker') }}
                  </span>

                  <span
                    v-if="!seatedAgentIds.has(ag.id)"
                    class="px-1.5 py-0.5 rounded-[3px] border border-zinc-800 bg-zinc-900 text-[10px] font-mono text-zinc-500"
                  >
                    {{ t('workspace.isolatedFocus') }}
                  </span>

                  <span
                    class="inline-flex items-center gap-1.5 text-[11px] font-mono w-16 justify-end"
                    :class="workerStatusTextClass(ag)"
                  >
                    <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="workerStatusDotClass(ag)" />
                    <span class="truncate">{{ formatWorkerState(ag) }}</span>
                  </span>
                </div>
              </button>
            </div>
          </div>

          <!--三级收纳：已完成目标默认折叠在列表底部-->
          <div v-if="completedObjectives.length > 0" class="border-t border-zinc-800/60 mt-auto">
            <button
              type="button"
              class="w-full px-5 py-2 text-left text-[11px] font-mono text-zinc-500 hover:text-zinc-300 flex items-center gap-1.5 transition-colors cursor-pointer"
              @click="showCompletedObjectives = !showCompletedObjectives"
            >
              <ChevronDown v-if="showCompletedObjectives" class="w-3 h-3" />
              <ChevronRight v-else class="w-3 h-3" />
              <span>{{ t('workspace.bbCompletedObjectivesFold', { count: completedObjectives.length }) }}</span>
            </button>

            <div v-if="showCompletedObjectives" class="px-5 pb-2.5 space-y-1">
              <div
                v-for="doneObj in completedObjectives"
                :key="doneObj.id"
                class="group/done flex items-center justify-between gap-2 py-1 px-2 rounded-[3px] hover:bg-zinc-900/45"
              >
                <div class="flex items-center gap-2 min-w-0">
                  <Check class="w-3.5 h-3.5 text-emerald-500/75 shrink-0" />
                  <span class="text-xs text-zinc-500 line-through truncate">{{ doneObj.title }}</span>
                </div>
                <div class="opacity-0 group-hover/done:opacity-100 transition-opacity flex items-center gap-0.5 shrink-0">
                  <button
                    type="button"
                    :title="t('workspace.bbReopenObjectiveTitle')"
                    class="p-1 rounded text-zinc-500 hover:text-zinc-200 hover:bg-zinc-800 cursor-pointer"
                    @click="setObjectiveStatus(doneObj.id, 'active')"
                  >
                    <RotateCcw class="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    :title="t('common.delete')"
                    class="p-1 rounded text-zinc-500 hover:text-red-400 hover:bg-zinc-800 cursor-pointer"
                    @click="removeObjective(doneObj.id)"
                  >
                    <Trash2 class="w-3 h-3" />
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!--第三段：底部常驻目标下达栏（左选主责工蜂 + 中输目标 + 右侧等高「仅登记 / 下达推进」）-->
        <div class="px-4 py-3 border-t border-zinc-800/80 bg-[#0e0e11] flex items-center gap-2 shrink-0">
          <div v-if="agents.length > 0" class="relative shrink-0">
            <select
              v-model="selectedLeadId"
              class="appearance-none h-8 pl-2.5 pr-7 rounded-[4px] border border-zinc-800 bg-zinc-900/90 hover:border-zinc-700 text-xs leading-none text-amber-300 focus:outline-none cursor-pointer max-w-[148px] truncate"
            >
              <option value="" class="bg-zinc-950 text-amber-300">
                @{{ t('workspace.bbAutoLead') }}
              </option>
              <option
                v-for="ag in orderedRosterAgents"
                :key="ag.id"
                :value="ag.id"
                class="bg-zinc-950 text-zinc-200"
              >
                @{{ ag.display_name || ag.slug }}
              </option>
            </select>
            <ChevronDown class="w-3.5 h-3.5 text-zinc-500 pointer-events-none absolute right-2 top-1/2 -translate-y-1/2" />
          </div>

          <input
            ref="newObjectiveInputRef"
            v-model="newObjectiveTitle"
            type="text"
            :placeholder="t('workspace.bbCommandPlaceholder')"
            class="h-8 flex-1 min-w-0 px-3 rounded-[4px] border border-zinc-800 bg-zinc-950/90 focus:border-amber-500/55 text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
            @keydown.enter.prevent="submitNewObjective(true)"
          />

          <button
            type="button"
            class="h-8 px-2.5 rounded-[4px] border border-zinc-800 bg-zinc-900 hover:border-zinc-700 hover:text-zinc-100 disabled:opacity-40 text-xs text-zinc-300 transition-colors cursor-pointer shrink-0"
            :disabled="creatingObjective || !newObjectiveTitle.trim()"
            @click="submitNewObjective(false)"
          >
            {{ t('workspace.bbRecordOnlyBtn') }}
          </button>

          <button
            type="button"
            class="h-8 px-3 rounded-[4px] bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-xs inline-flex items-center gap-1.5 transition-colors cursor-pointer shrink-0"
            :disabled="creatingObjective || !newObjectiveTitle.trim()"
            @click="submitNewObjective(true)"
          >
            <Play class="w-3 h-3 fill-current" />
            <span>{{ t('workspace.bbLaunchObjectiveBtn') }}</span>
          </button>
        </div>
      </div>

      <!--视图二：规则（同样严格锁定在740x540画布内，零尺寸跳动、零任务干扰）-->
      <div v-else class="flex-1 min-h-0 flex flex-col overflow-hidden">
        <!--三级历史回滚条-->
        <div
          v-if="historyOpen && rulesMode === 'read'"
          class="px-5 py-2 border-b border-zinc-800/75 bg-zinc-900/50 max-h-36 overflow-y-auto divide-y divide-zinc-800/50 shrink-0"
        >
          <div v-if="blackboard.history.length === 0" class="text-zinc-500 py-1">
            {{ t('workspace.bbNoHistory') }}
          </div>
          <div
            v-for="h in blackboard.history"
            :key="h.version"
            class="py-1.5 flex items-center justify-between gap-2"
          >
            <div class="flex items-center gap-2 min-w-0">
              <span class="font-mono text-[11px] text-amber-300 shrink-0">v{{ h.version }}</span>
              <span class="text-[11px] font-mono text-zinc-500 shrink-0">{{ formatTimeShort(h.updated_at) }}</span>
              <span class="text-zinc-400 truncate">{{ h.summary || h.updated_by }}</span>
            </div>
            <button
              type="button"
              class="h-6 px-2.5 rounded-[3px] border border-zinc-800 hover:border-amber-500/40 text-[11px] text-zinc-300 hover:text-amber-300 transition-colors cursor-pointer shrink-0"
              :disabled="rollingBackVersion !== null"
              @click="rollbackToVersion(h.version)"
            >
              {{ t('workspace.bbRollbackBtn') }}
            </button>
          </div>
        </div>

        <div v-if="rulesMode === 'read'" class="flex-1 overflow-y-auto px-6 py-5">
          <div
            v-if="!effectiveRulesMarkdown"
            class="h-full flex flex-col items-center justify-center gap-3 text-zinc-500"
          >
            <span>{{ t('workspace.bbEmptyRules') }}</span>
            <button
              type="button"
              class="h-8 px-3.5 rounded-[4px] border border-zinc-800 bg-zinc-900/90 hover:border-amber-500/45 text-xs text-zinc-200 hover:text-amber-300 transition-colors cursor-pointer"
              @click="enterEditRules"
            >
              {{ t('workspace.bbEditRulesBtn') }}
            </button>
          </div>
          <ChatMarkdown
            v-else
            :content="effectiveRulesMarkdown"
            :interactive-checkboxes="true"
            @toggle-checkbox="onToggleRulesCheckbox"
          />
        </div>

        <textarea
          v-else
          ref="rulesTextareaRef"
          v-model="rulesDraft"
          :placeholder="t('workspace.bbRulesPlaceholder')"
          class="flex-1 w-full px-6 py-5 bg-zinc-950/40 font-mono text-xs leading-relaxed text-zinc-200 placeholder:text-zinc-600 focus:outline-none resize-none"
          @keydown.meta.s.prevent="saveRules"
          @keydown.ctrl.s.prevent="saveRules"
          @keydown.meta.enter.prevent="saveRules"
          @keydown.ctrl.enter.prevent="saveRules"
        />
      </div>
    </DialogContent>
  </Dialog>
</template>
