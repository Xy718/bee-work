<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  AlertTriangle,
  Check,
  ChevronDown,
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

type LaneKey = 'todo' | 'in_progress' | 'blocked' | 'done'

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
const errorMsg = ref('')

//顶部目标筛选栏与新建目标状态
const selectedObjectiveId = ref<string>('all')
const creatingObjectiveOpen = ref(false)
const newObjectiveTitle = ref('')
const newObjectiveLeadId = ref('')
const newObjectiveInputRef = ref<HTMLInputElement | null>(null)
const submittingObjective = ref(false)
const launchingObjectiveId = ref('')
const showArchivedPopover = ref(false)

//泳道新建卡片与拖拽状态
const addingCardOpen = ref(false)
const newCardTitle = ref('')
const newCardAssigneeId = ref('')
const newCardInputRef = ref<HTMLInputElement | null>(null)
const creatingCard = ref(false)

const draggingTaskId = ref<string | null>(null)
const dragOverLane = ref<LaneKey | null>(null)
const optimisticLaneOverrides = reactive<Record<string, LaneKey>>({})

const editingTaskId = ref<string | null>(null)
const editTaskTitle = ref('')
const dispatchingTaskId = ref('')

const blockerDrafts = reactive<Record<string, string>>({})
const resolvingTaskId = ref('')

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

const objectiveMap = computed(() => {
  const map = new Map<string, BlackboardObjectiveItem>()
  for (const obj of props.objectives) {
    map.set(obj.id, obj)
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

const activeObjectives = computed(() =>
  props.objectives.filter((o) => o.status !== 'done'),
)

const archivedObjectives = computed(() =>
  props.objectives.filter((o) => o.status === 'done'),
)

const objectiveCardStats = computed(() => {
  const stats = new Map<string, { done: number; total: number; blocked: number; active: number }>()
  for (const tk of props.tasks) {
    if (!tk.objective_id) continue
    const cur = stats.get(tk.objective_id) || { done: 0, total: 0, blocked: 0, active: 0 }
    cur.total += 1
    const st = optimisticLaneOverrides[tk.id] || normalizeLane(tk.status)
    if (st === 'done') cur.done += 1
    if (st === 'blocked') cur.blocked += 1
    if (st === 'in_progress') cur.active += 1
    stats.set(tk.objective_id, cur)
  }
  return stats
})

const selectedActiveObjective = computed(() => {
  if (selectedObjectiveId.value === 'all') return null
  return activeObjectives.value.find((o) => o.id === selectedObjectiveId.value) || null
})

function normalizeLane(rawStatus: string): LaneKey {
  if (rawStatus === 'in_progress') return 'in_progress'
  if (rawStatus === 'blocked') return 'blocked'
  if (rawStatus === 'done') return 'done'
  return 'todo'
}

const visibleTasks = computed(() => {
  const archivedIds = new Set(archivedObjectives.value.map((o) => o.id))
  return props.tasks.filter((tk) => {
    if (selectedObjectiveId.value !== 'all') {
      return tk.objective_id === selectedObjectiveId.value
    }
    if (tk.objective_id && archivedIds.has(tk.objective_id)) {
      return false
    }
    return true
  })
})

const lanes = computed(() => {
  const buckets: Record<LaneKey, BlackboardTaskItem[]> = {
    todo: [],
    in_progress: [],
    blocked: [],
    done: [],
  }
  for (const tk of visibleTasks.value) {
    const lane = optimisticLaneOverrides[tk.id] || normalizeLane(tk.status)
    buckets[lane].push(tk)
  }
  return [
    {
      key: 'todo' as LaneKey,
      label: t('workspace.statusTodo'),
      dotClass: 'border border-zinc-500 bg-transparent',
      countClass: 'text-zinc-400',
      emptyHint: t('workspace.bbEmptyLaneTodo'),
      items: buckets.todo,
    },
    {
      key: 'in_progress' as LaneKey,
      label: t('workspace.statusInProgress'),
      dotClass: buckets.in_progress.length > 0 ? 'bg-amber-400 animate-pulse' : 'bg-amber-400/50',
      countClass: buckets.in_progress.length > 0 ? 'text-amber-300' : 'text-zinc-500',
      emptyHint: t('workspace.bbEmptyLaneInProgress'),
      items: buckets.in_progress,
    },
    {
      key: 'blocked' as LaneKey,
      label: t('workspace.statusBlocked'),
      dotClass: buckets.blocked.length > 0 ? 'bg-amber-400 animate-pulse shadow-[0_0_8px_rgba(251,191,36,0.8)]' : 'bg-zinc-600',
      countClass:
        buckets.blocked.length > 0
          ? 'px-1.5 py-0.5 rounded-[3px] bg-amber-500/20 text-amber-300'
          : 'text-zinc-500',
      emptyHint: t('workspace.bbEmptyLaneBlocked'),
      items: buckets.blocked,
    },
    {
      key: 'done' as LaneKey,
      label: t('workspace.statusDone'),
      dotClass: buckets.done.length > 0 ? 'bg-emerald-400' : 'bg-zinc-600',
      countClass: buckets.done.length > 0 ? 'text-emerald-400' : 'text-zinc-500',
      emptyHint: t('workspace.bbEmptyLaneDone'),
      items: buckets.done,
    },
  ]
})

const totalBlockedCount = computed(() =>
  props.tasks.filter((tk) => (optimisticLaneOverrides[tk.id] || tk.status) === 'blocked').length,
)

watch(
  () => props.tasks,
  (nextTasks) => {
    for (const tk of nextTasks) {
      if (optimisticLaneOverrides[tk.id] && normalizeLane(tk.status) === optimisticLaneOverrides[tk.id]) {
        delete optimisticLaneOverrides[tk.id]
      }
    }
  },
)

watch(
  () => activeObjectives.value.map((o) => o.id),
  (ids) => {
    if (selectedObjectiveId.value !== 'all' && !ids.includes(selectedObjectiveId.value)) {
      selectedObjectiveId.value = 'all'
    }
  },
)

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
    rulesMode.value = 'read'
    historyOpen.value = false
    editingTaskId.value = null
    showArchivedPopover.value = false
    creatingObjectiveOpen.value = false
  },
)

function getObjectiveTitle(objectiveId: string | null): string {
  if (!objectiveId) return ''
  return objectiveMap.value.get(objectiveId)?.title || ''
}

function getAgent(agentId: string | null | undefined): WorkspaceAgentItem | undefined {
  if (!agentId) return undefined
  return agentMap.value.get(agentId)
}

function openNewCardComposer() {
  addingCardOpen.value = true
  nextTick(() => {
    newCardInputRef.value?.focus()
  })
}

function openNewObjectiveComposer() {
  creatingObjectiveOpen.value = !creatingObjectiveOpen.value
  if (creatingObjectiveOpen.value) {
    nextTick(() => {
      newObjectiveInputRef.value?.focus()
    })
  }
}

async function submitNewObjective(autoDispatch: boolean) {
  const title = newObjectiveTitle.value.trim()
  if (!title || submittingObjective.value) return
  submittingObjective.value = true
  errorMsg.value = ''
  try {
    const { data } = await api.post(`/workspaces/${props.workspaceId}/objectives`, {
      title,
      lead_agent_id: newObjectiveLeadId.value || null,
      auto_dispatch: autoDispatch,
    })
    newObjectiveTitle.value = ''
    creatingObjectiveOpen.value = false
    if (data?.id) {
      selectedObjectiveId.value = data.id
    }
    emit('objectives-changed')
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    submittingObjective.value = false
  }
}

async function kickoffObjective(objectiveId: string) {
  if (launchingObjectiveId.value) return
  launchingObjectiveId.value = objectiveId
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/objectives/${objectiveId}/kickoff`, {})
    emit('objectives-changed')
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    launchingObjectiveId.value = ''
  }
}

async function setObjectiveStatus(objectiveId: string, statusVal: 'active' | 'done') {
  errorMsg.value = ''
  try {
    await api.patch(`/workspaces/${props.workspaceId}/objectives/${objectiveId}`, { status: statusVal })
    if (statusVal === 'done' && selectedObjectiveId.value === objectiveId) {
      selectedObjectiveId.value = 'all'
    }
    emit('objectives-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  }
}

async function removeObjective(objectiveId: string) {
  errorMsg.value = ''
  try {
    await api.delete(`/workspaces/${props.workspaceId}/objectives/${objectiveId}`)
    if (selectedObjectiveId.value === objectiveId) {
      selectedObjectiveId.value = 'all'
    }
    emit('objectives-changed')
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  }
}

async function submitNewCard() {
  const title = newCardTitle.value.trim()
  if (!title || creatingCard.value) return
  creatingCard.value = true
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/tasks`, {
      title,
      objective_id: selectedObjectiveId.value === 'all' ? null : selectedObjectiveId.value,
      assignee_agent_id: newCardAssigneeId.value || null,
      status: 'todo',
    })
    newCardTitle.value = ''
    emit('tasks-changed')
    emit('objectives-changed')
    nextTick(() => {
      newCardInputRef.value?.focus()
    })
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.createTaskFailed'))
  } finally {
    creatingCard.value = false
  }
}

function onCardDragStart(e: DragEvent, card: BlackboardTaskItem) {
  draggingTaskId.value = card.id
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', card.id)
  }
}

function onCardDragEnd() {
  draggingTaskId.value = null
  dragOverLane.value = null
}

function onLaneDragOver(e: DragEvent, laneKey: LaneKey) {
  if (!draggingTaskId.value) return
  e.preventDefault()
  if (e.dataTransfer) {
    e.dataTransfer.dropEffect = 'move'
  }
  dragOverLane.value = laneKey
}

function onLaneDragLeave(laneKey: LaneKey) {
  if (dragOverLane.value === laneKey) {
    dragOverLane.value = null
  }
}

async function onLaneDrop(e: DragEvent, targetLane: LaneKey) {
  e.preventDefault()
  const taskId = draggingTaskId.value || e.dataTransfer?.getData('text/plain') || ''
  draggingTaskId.value = null
  dragOverLane.value = null
  if (!taskId) return

  const card = props.tasks.find((tk) => tk.id === taskId)
  if (!card) return
  const currentLane = optimisticLaneOverrides[card.id] || normalizeLane(card.status)
  if (currentLane === targetLane) return

  await moveCardToLane(card, targetLane)
}

async function moveCardToLane(card: BlackboardTaskItem, targetLane: LaneKey) {
  const prevLane = optimisticLaneOverrides[card.id] || normalizeLane(card.status)
  optimisticLaneOverrides[card.id] = targetLane
  errorMsg.value = ''

  try {
    const ag = getAgent(card.assignee_agent_id)
    const canAutoRun =
      targetLane === 'in_progress' &&
      prevLane === 'todo' &&
      Boolean(card.assignee_agent_id) &&
      ag?.device_online !== false &&
      ag?.runtime_state !== 'offline'

    if (canAutoRun) {
      await api.post(`/workspaces/${props.workspaceId}/tasks/${card.id}/dispatch`)
    } else {
      await api.patch(`/workspaces/${props.workspaceId}/tasks/${card.id}`, { status: targetLane })
    }
    emit('tasks-changed')
    emit('objectives-changed')
  } catch (err: unknown) {
    delete optimisticLaneOverrides[card.id]
    errorMsg.value = extractApiError(err, t('workspace.updateTaskFailed'))
  }
}

function startEditCard(card: BlackboardTaskItem) {
  editingTaskId.value = card.id
  editTaskTitle.value = card.title
}

async function saveEditCard(card: BlackboardTaskItem) {
  const clean = editTaskTitle.value.trim()
  editingTaskId.value = null
  if (!clean || clean === card.title) return
  errorMsg.value = ''
  try {
    await api.patch(`/workspaces/${props.workspaceId}/tasks/${card.id}`, { title: clean })
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.updateTaskFailed'))
  }
}

async function updateCardAssignee(card: BlackboardTaskItem, nextAgentId: string) {
  errorMsg.value = ''
  try {
    await api.patch(`/workspaces/${props.workspaceId}/tasks/${card.id}`, {
      assignee_agent_id: nextAgentId || null,
      clear_assignee: !nextAgentId,
    })
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.updateTaskFailed'))
  }
}

async function dispatchCard(card: BlackboardTaskItem) {
  if (dispatchingTaskId.value) return
  dispatchingTaskId.value = card.id
  optimisticLaneOverrides[card.id] = 'in_progress'
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/tasks/${card.id}/dispatch`)
    emit('tasks-changed')
    emit('objectives-changed')
  } catch (err: unknown) {
    delete optimisticLaneOverrides[card.id]
    errorMsg.value = extractApiError(err, t('workspace.dispatchTaskFailed'))
  } finally {
    dispatchingTaskId.value = ''
  }
}

async function removeCard(taskId: string) {
  errorMsg.value = ''
  try {
    await api.delete(`/workspaces/${props.workspaceId}/tasks/${taskId}`)
    delete optimisticLaneOverrides[taskId]
    emit('tasks-changed')
    emit('objectives-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.deleteTaskFailed'))
  }
}

async function submitUnblock(card: BlackboardTaskItem) {
  const ruling = (blockerDrafts[card.id] || '').trim()
  if (!ruling || resolvingTaskId.value) return
  resolvingTaskId.value = card.id
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/tasks/${card.id}/resolve-blocker`, {
      resolution: ruling,
      dispatch: Boolean(card.assignee_agent_id),
    })
    delete blockerDrafts[card.id]
    delete optimisticLaneOverrides[card.id]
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
      class="sm:max-w-[960px] w-[calc(100vw-28px)] h-[580px] max-h-[calc(100vh-40px)] p-0 gap-0 rounded-[5px] overflow-hidden bg-[#0b0b0d] border border-zinc-800/85 shadow-[0_28px_80px_rgba(0,0,0,0.88)] focus:outline-none focus-visible:outline-none focus-visible:ring-0 flex flex-col text-xs"
      @open-auto-focus.prevent
    >
      <!--全境封锁风1px顶部琥珀扫描细线-->
      <div class="h-px w-full bg-gradient-to-r from-amber-400/80 via-amber-500/25 to-transparent shrink-0" />

      <!--固定46px顶栏：全部文字13px无行高偏移共线-->
      <div class="h-[46px] px-5 border-b border-zinc-800/80 bg-[#0e0e11] flex items-center justify-between gap-4 shrink-0">
        <div class="flex items-center h-full min-w-0">
          <div class="flex items-center h-full min-w-0">
            <span class="w-1.5 h-1.5 bg-amber-400 rotate-45 shadow-[0_0_8px_rgba(251,191,36,0.75)] mr-2.5 shrink-0" />
            <DialogTitle class="text-[13px] leading-none font-semibold text-zinc-100 shrink-0">
              {{ t('workspace.blackboard') }}
            </DialogTitle>
            <template v-if="workspaceName">
              <span class="hidden sm:block h-3.5 w-px bg-zinc-800 mx-3 shrink-0" />
              <span class="hidden sm:block text-[13px] leading-none text-zinc-400 truncate max-w-[200px]">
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

      <!--视图一：进展（人类PMO四列看板泳道：待办 | 进行中 | 阻塞 | 已完成）-->
      <div v-if="activeTab === 'progress'" class="flex-1 min-h-0 flex flex-col overflow-hidden">
        <!--二级目标筛选与操作栏-->
        <div class="px-4 py-2 border-b border-zinc-800/75 bg-zinc-950/80 flex items-center justify-between gap-2 shrink-0">
          <div class="flex items-center gap-1.5 min-w-0 overflow-x-auto no-scrollbar">
            <button
              type="button"
              class="h-6 px-2.5 rounded-[3px] border text-xs leading-none inline-flex items-center gap-1.5 transition-colors cursor-pointer shrink-0 focus:outline-none"
              :class="
                selectedObjectiveId === 'all'
                  ? 'border-amber-500/45 bg-amber-500/15 text-amber-200 font-medium'
                  : 'border-zinc-800 bg-zinc-900/70 text-zinc-400 hover:text-zinc-200'
              "
              @click="selectedObjectiveId = 'all'"
            >
              <span>{{ t('workspace.bbScopeAll') }}</span>
            </button>

            <div
              v-for="obj in activeObjectives"
              :key="obj.id"
              class="group/pill h-6 rounded-[3px] border inline-flex items-center transition-colors shrink-0"
              :class="
                selectedObjectiveId === obj.id
                  ? 'border-amber-500/50 bg-amber-500/15 text-amber-200'
                  : 'border-zinc-800 bg-zinc-900/60 text-zinc-300 hover:border-zinc-700'
              "
            >
              <button
                type="button"
                class="h-full px-2.5 inline-flex items-center gap-1.5 text-xs leading-none cursor-pointer focus:outline-none"
                @click="selectedObjectiveId = selectedObjectiveId === obj.id ? 'all' : obj.id"
              >
                <span class="truncate max-w-[160px]">{{ obj.title }}</span>
                <span
                  v-if="objectiveCardStats.get(obj.id)?.total"
                  class="font-mono text-[10px] opacity-75"
                >
                  {{ objectiveCardStats.get(obj.id)!.done }}/{{ objectiveCardStats.get(obj.id)!.total }}
                </span>
              </button>
              <button
                v-if="selectedObjectiveId === obj.id"
                type="button"
                :title="t('workspace.bbCompleteObjectiveTitle')"
                class="h-full px-1 text-zinc-400 hover:text-emerald-400 inline-flex items-center cursor-pointer"
                @click="setObjectiveStatus(obj.id, 'done')"
              >
                <Check class="w-3 h-3" />
              </button>
              <button
                v-if="selectedObjectiveId === obj.id"
                type="button"
                :title="t('common.delete')"
                class="h-full pr-1.5 pl-0.5 text-zinc-500 hover:text-red-400 inline-flex items-center cursor-pointer"
                @click="removeObjective(obj.id)"
              >
                <X class="w-3 h-3" />
              </button>
            </div>

            <button
              type="button"
              class="h-6 px-2 rounded-[3px] border border-dashed border-zinc-700/80 hover:border-amber-500/45 text-xs leading-none text-zinc-400 hover:text-amber-300 inline-flex items-center gap-1 transition-colors cursor-pointer shrink-0 focus:outline-none"
              @click="openNewObjectiveComposer"
            >
              <Plus class="w-3 h-3" />
              <span>{{ t('workspace.bbNewObjectiveBtn') }}</span>
            </button>
          </div>

          <div class="flex items-center gap-1.5 shrink-0">
            <!--选中了空目标时支持一键交由工蜂拆解推进-->
            <button
              v-if="
                selectedActiveObjective &&
                !(objectiveCardStats.get(selectedActiveObjective.id)?.active) &&
                !(objectiveCardStats.get(selectedActiveObjective.id)?.blocked)
              "
              type="button"
              class="h-6 px-2.5 rounded-[3px] border border-amber-500/40 bg-amber-500/10 hover:bg-amber-500/20 text-xs leading-none text-amber-300 inline-flex items-center gap-1 transition-colors cursor-pointer shrink-0"
              :disabled="launchingObjectiveId === selectedActiveObjective.id"
              @click="kickoffObjective(selectedActiveObjective.id)"
            >
              <Play class="w-2.5 h-2.5 fill-current" />
              <span>{{ t('workspace.bbRunObjectiveBtn') }}</span>
            </button>

            <div v-if="archivedObjectives.length > 0" class="relative">
              <button
                type="button"
                class="h-6 px-2 rounded-[3px] text-[11px] leading-none text-zinc-500 hover:text-zinc-300 inline-flex items-center gap-1 cursor-pointer focus:outline-none"
                @click="showArchivedPopover = !showArchivedPopover"
              >
                <span>{{ t('workspace.bbArchivedObjectives', { count: archivedObjectives.length }) }}</span>
                <ChevronDown class="w-3 h-3" />
              </button>
              <div
                v-if="showArchivedPopover"
                class="absolute right-0 top-7 z-30 w-60 rounded-[4px] border border-zinc-800 bg-zinc-950 shadow-xl p-1.5 space-y-1"
              >
                <div
                  v-for="arch in archivedObjectives"
                  :key="arch.id"
                  class="flex items-center justify-between gap-1.5 px-2 py-1 rounded-[3px] hover:bg-zinc-900"
                >
                  <span class="text-xs text-zinc-400 line-through truncate">{{ arch.title }}</span>
                  <div class="flex items-center gap-0.5 shrink-0">
                    <button
                      type="button"
                      :title="t('workspace.bbReopenObjectiveTitle')"
                      class="p-1 rounded text-zinc-400 hover:text-zinc-100 cursor-pointer"
                      @click="setObjectiveStatus(arch.id, 'active')"
                    >
                      <RotateCcw class="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      :title="t('common.delete')"
                      class="p-1 rounded text-zinc-500 hover:text-red-400 cursor-pointer"
                      @click="removeObjective(arch.id)"
                    >
                      <Trash2 class="w-3 h-3" />
                    </button>
                  </div>
                </div>
              </div>
            </div>

            <button
              type="button"
              class="h-6 px-2.5 rounded-[3px] bg-amber-500 hover:bg-amber-400 text-zinc-950 font-semibold text-xs leading-none inline-flex items-center gap-1 transition-colors cursor-pointer shrink-0 focus:outline-none"
              @click="openNewCardComposer"
            >
              <Plus class="w-3.5 h-3.5" />
              <span>{{ t('workspace.bbNewCardBtn') }}</span>
            </button>
          </div>
        </div>

        <!--按需滑出的单行新建目标条（支持仅建目标分组，或直接下达给工蜂拆解）-->
        <div
          v-if="creatingObjectiveOpen"
          class="px-4 py-2 border-b border-zinc-800/75 bg-zinc-900/55 flex items-center gap-2 shrink-0"
        >
          <div v-if="agents.length > 0" class="relative shrink-0">
            <select
              v-model="newObjectiveLeadId"
              class="appearance-none h-7 pl-2.5 pr-6 rounded-[3px] border border-zinc-800 bg-zinc-950 text-xs leading-none text-amber-300 focus:outline-none cursor-pointer max-w-[136px] truncate"
            >
              <option value="" class="bg-zinc-950 text-amber-300">@{{ t('workspace.bbAutoLead') }}</option>
              <option v-for="ag in orderedRosterAgents" :key="ag.id" :value="ag.id" class="bg-zinc-950 text-zinc-200">
                @{{ ag.display_name || ag.slug }}
              </option>
            </select>
            <ChevronDown class="w-3 h-3 text-zinc-500 pointer-events-none absolute right-1.5 top-1/2 -translate-y-1/2" />
          </div>

          <input
            ref="newObjectiveInputRef"
            v-model="newObjectiveTitle"
            type="text"
            :placeholder="t('workspace.bbObjectiveInputPlaceholder')"
            class="h-7 flex-1 min-w-0 px-2.5 rounded-[3px] border border-zinc-800 bg-zinc-950 focus:border-amber-500/55 text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
            @keydown.enter.prevent="submitNewObjective(false)"
            @keydown.esc.prevent="creatingObjectiveOpen = false"
          />

          <button
            type="button"
            class="h-7 px-2.5 rounded-[3px] border border-zinc-800 bg-zinc-900 hover:border-zinc-700 disabled:opacity-40 text-xs leading-none text-zinc-200 inline-flex items-center cursor-pointer shrink-0"
            :disabled="submittingObjective || !newObjectiveTitle.trim()"
            @click="submitNewObjective(false)"
          >
            {{ t('workspace.bbCreateObjectiveOnly') }}
          </button>

          <button
            type="button"
            class="h-7 px-2.5 rounded-[3px] bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-xs leading-none inline-flex items-center gap-1 cursor-pointer shrink-0"
            :disabled="submittingObjective || !newObjectiveTitle.trim()"
            @click="submitNewObjective(true)"
          >
            <Play class="w-2.5 h-2.5 fill-current" />
            <span>{{ t('workspace.bbAiDecomposeBtn') }}</span>
          </button>

          <button
            type="button"
            class="p-1 rounded text-zinc-500 hover:text-zinc-200 cursor-pointer"
            @click="creatingObjectiveOpen = false"
          >
            <X class="w-3.5 h-3.5" />
          </button>
        </div>

        <!--四列等宽PMO看板泳道：待办 | 进行中 | 阻塞 | 已完成-->
        <div class="flex-1 min-h-0 grid grid-cols-4 divide-x divide-zinc-800/75 overflow-hidden">
          <div
            v-for="lane in lanes"
            :key="lane.key"
            class="flex flex-col min-w-0 min-h-0 transition-colors"
            :class="dragOverLane === lane.key ? 'bg-amber-500/[0.04]' : 'bg-transparent'"
            @dragover="onLaneDragOver($event, lane.key)"
            @dragleave="onLaneDragLeave(lane.key)"
            @drop="onLaneDrop($event, lane.key)"
          >
            <!--泳道头-->
            <div class="h-9 px-3.5 border-b border-zinc-800/70 bg-zinc-950/50 flex items-center justify-between shrink-0">
              <div class="flex items-center gap-2 min-w-0">
                <span class="w-2 h-2 rounded-full shrink-0" :class="lane.dotClass" />
                <span class="text-xs leading-none font-medium text-zinc-200">{{ lane.label }}</span>
                <span class="font-mono text-[11px] leading-none tabular-nums" :class="lane.countClass">
                  {{ lane.items.length }}
                </span>
              </div>

              <button
                v-if="lane.key === 'todo'"
                type="button"
                :title="t('workspace.bbNewCardBtn')"
                class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800/80 transition-colors cursor-pointer focus:outline-none"
                @click="openNewCardComposer"
              >
                <Plus class="w-3.5 h-3.5" />
              </button>
            </div>

            <!--泳道卡片滚动区-->
            <div class="flex-1 min-h-0 overflow-y-auto p-2.5 space-y-2 flex flex-col">
              <!--待办列顶部内联速建卡-->
              <div
                v-if="lane.key === 'todo' && addingCardOpen"
                class="rounded-[4px] border border-amber-500/45 bg-zinc-900/90 p-2.5 space-y-2 shrink-0"
              >
                <input
                  ref="newCardInputRef"
                  v-model="newCardTitle"
                  type="text"
                  :placeholder="t('workspace.bbCardInputPlaceholder')"
                  class="w-full bg-transparent text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
                  @keydown.enter.prevent="submitNewCard"
                  @keydown.esc.prevent="addingCardOpen = false"
                />
                <div class="flex items-center justify-between gap-1.5">
                  <select
                    v-if="agents.length > 0"
                    v-model="newCardAssigneeId"
                    class="appearance-none bg-zinc-950 border border-zinc-800 rounded-[3px] px-2 py-0.5 text-[11px] text-zinc-300 focus:outline-none cursor-pointer max-w-[116px] truncate"
                  >
                    <option value="" class="bg-zinc-950 text-zinc-400">{{ t('workspace.bbAssignShort') }}</option>
                    <option v-for="ag in orderedRosterAgents" :key="ag.id" :value="ag.id" class="bg-zinc-950 text-zinc-200">
                      @{{ ag.display_name || ag.slug }}
                    </option>
                  </select>
                  <div class="flex items-center gap-1 ml-auto">
                    <button
                      type="button"
                      class="h-6 px-2 rounded-[3px] text-[11px] text-zinc-400 hover:text-zinc-200 cursor-pointer"
                      @click="addingCardOpen = false"
                    >
                      {{ t('common.cancel') }}
                    </button>
                    <button
                      type="button"
                      class="h-6 px-2.5 rounded-[3px] bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-[11px] cursor-pointer"
                      :disabled="creatingCard || !newCardTitle.trim()"
                      @click="submitNewCard"
                    >
                      {{ t('common.add') }}
                    </button>
                  </div>
                </div>
              </div>

              <!--卡片列表-->
              <div
                v-for="card in lane.items"
                :key="card.id"
                draggable="true"
                class="group/card rounded-[4px] border p-2.5 space-y-2 transition-colors cursor-grab active:cursor-grabbing shrink-0"
                :class="[
                  draggingTaskId === card.id ? 'opacity-45' : '',
                  lane.key === 'blocked'
                    ? 'border-amber-500/35 bg-amber-500/[0.06]'
                    : lane.key === 'done'
                      ? 'border-zinc-800/60 bg-zinc-900/35'
                      : 'border-zinc-800/90 bg-zinc-900/75 hover:border-zinc-700',
                ]"
                @dragstart="onCardDragStart($event, card)"
                @dragend="onCardDragEnd"
              >
                <!--目标归属标签（在全部目标视图下显示）与悬停编辑删除-->
                <div
                  v-if="(selectedObjectiveId === 'all' && getObjectiveTitle(card.objective_id)) || editingTaskId !== card.id"
                  class="flex items-center justify-between gap-1.5"
                >
                  <span
                    v-if="selectedObjectiveId === 'all' && getObjectiveTitle(card.objective_id)"
                    class="text-[10px] leading-none text-zinc-500 truncate"
                  >
                    {{ getObjectiveTitle(card.objective_id) }}
                  </span>
                  <span v-else />

                  <div class="opacity-0 group-hover/card:opacity-100 transition-opacity flex items-center gap-0.5 shrink-0">
                    <button
                      type="button"
                      :title="t('workspace.bbRenameItemTitle')"
                      class="p-0.5 rounded text-zinc-500 hover:text-zinc-200 cursor-pointer"
                      @click.stop="startEditCard(card)"
                    >
                      <Pencil class="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      :title="t('workspace.deleteTaskTitle')"
                      class="p-0.5 rounded text-zinc-500 hover:text-red-400 cursor-pointer"
                      @click.stop="removeCard(card.id)"
                    >
                      <Trash2 class="w-3 h-3" />
                    </button>
                  </div>
                </div>

                <!--卡片标题（双击或点铅笔内联改名）-->
                <div v-if="editingTaskId === card.id">
                  <input
                    v-model="editTaskTitle"
                    type="text"
                    class="w-full px-2 py-1 rounded-[3px] border border-amber-500/50 bg-zinc-950 text-xs text-zinc-100 focus:outline-none"
                    @keydown.enter.prevent="saveEditCard(card)"
                    @keydown.esc.prevent="editingTaskId = null"
                    @blur="saveEditCard(card)"
                  />
                </div>
                <div
                  v-else
                  class="text-xs leading-snug font-medium break-words"
                  :class="
                    lane.key === 'done'
                      ? 'text-zinc-500 line-through'
                      : lane.key === 'blocked'
                        ? 'text-amber-100'
                        : 'text-zinc-100'
                  "
                  @dblclick="startEditCard(card)"
                >
                  {{ card.title }}
                </div>

                <!--阻塞列专属：原因摘要与一行裁决解除输入-->
                <template v-if="lane.key === 'blocked'">
                  <div
                    v-if="card.description && card.description.trim() !== card.title.trim()"
                    class="text-[11px] text-zinc-300 leading-relaxed line-clamp-3 break-words"
                  >
                    {{ card.description }}
                  </div>
                  <div class="flex items-center gap-1 pt-0.5" @mousedown.stop>
                    <input
                      v-model="blockerDrafts[card.id]"
                      type="text"
                      :placeholder="t('workspace.bbUnblockPlaceholder')"
                      class="flex-1 min-w-0 h-6 px-2 rounded-[3px] border border-zinc-800 bg-zinc-950/90 focus:border-amber-500/50 text-[11px] text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
                      @keydown.enter.prevent="submitUnblock(card)"
                    />
                    <button
                      type="button"
                      class="h-6 px-2 rounded-[3px] bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-[11px] cursor-pointer shrink-0"
                      :disabled="resolvingTaskId === card.id || !(blockerDrafts[card.id] || '').trim()"
                      @click="submitUnblock(card)"
                    >
                      {{ t('workspace.bbUnblockBtn') }}
                    </button>
                  </div>
                </template>

                <!--卡片底栏：责任工蜂选择 + 快捷派发或完成-->
                <div class="flex items-center justify-between gap-1.5 pt-0.5">
                  <div class="flex items-center gap-1 min-w-0">
                    <ProviderGlyph
                      v-if="getAgent(card.assignee_agent_id)"
                      :provider-id="getAgent(card.assignee_agent_id)!.provider_id"
                      class="w-3.5 h-3.5 shrink-0"
                    />
                    <select
                      v-if="agents.length > 0"
                      :value="card.assignee_agent_id || ''"
                      class="appearance-none bg-transparent text-[11px] leading-none focus:outline-none cursor-pointer truncate max-w-[118px]"
                      :class="
                        card.assignee_agent_id
                          ? lane.key === 'in_progress'
                            ? 'text-amber-300 font-medium'
                            : 'text-zinc-300 hover:text-zinc-100'
                          : 'text-zinc-500 hover:text-zinc-300'
                      "
                      @change="updateCardAssignee(card, ($event.target as HTMLSelectElement).value)"
                    >
                      <option value="" class="bg-zinc-950 text-zinc-400">{{ t('workspace.bbAssignShort') }}</option>
                      <option v-for="ag in orderedRosterAgents" :key="ag.id" :value="ag.id" class="bg-zinc-950 text-zinc-200">
                        {{ ag.display_name || ag.slug }}
                      </option>
                    </select>
                  </div>

                  <button
                    v-if="lane.key === 'todo'"
                    type="button"
                    class="h-5 px-1.5 rounded-[3px] border border-amber-500/35 bg-amber-500/10 hover:bg-amber-500/20 text-[10px] leading-none font-medium text-amber-300 inline-flex items-center gap-1 transition-colors cursor-pointer shrink-0"
                    :disabled="dispatchingTaskId === card.id"
                    @click.stop="dispatchCard(card)"
                  >
                    <Play class="w-2.5 h-2.5 fill-current" />
                    <span>{{ t('workspace.dispatchTask') }}</span>
                  </button>

                  <button
                    v-else-if="lane.key === 'in_progress'"
                    type="button"
                    :title="t('workspace.statusDone')"
                    class="p-1 rounded text-zinc-400 hover:text-emerald-400 hover:bg-zinc-800 transition-colors cursor-pointer shrink-0"
                    @click.stop="moveCardToLane(card, 'done')"
                  >
                    <Check class="w-3 h-3" />
                  </button>

                  <AlertTriangle
                    v-else-if="lane.key === 'blocked'"
                    class="w-3.5 h-3.5 text-amber-400 shrink-0"
                  />

                  <Check
                    v-else
                    class="w-3.5 h-3.5 text-emerald-500/80 shrink-0"
                  />
                </div>
              </div>

              <!--空泳道克制留白提示（待办列点击可直接新建）-->
              <button
                v-if="lane.items.length === 0 && !(lane.key === 'todo' && addingCardOpen)"
                type="button"
                class="flex-1 min-h-[120px] rounded-[4px] flex items-center justify-center text-[11px] text-zinc-600 transition-colors"
                :class="lane.key === 'todo' ? 'hover:bg-zinc-900/40 hover:text-zinc-400 cursor-pointer' : 'cursor-default'"
                @click="lane.key === 'todo' ? openNewCardComposer() : undefined"
              >
                {{ lane.emptyHint }}
              </button>
            </div>
          </div>
        </div>
      </div>

      <!--视图二：规则（同样锁定960x580面板尺寸，与任务看板严格隔离）-->
      <div v-else class="flex-1 min-h-0 flex flex-col overflow-hidden">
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

        <div v-if="rulesMode === 'read'" class="flex-1 overflow-y-auto px-7 py-5">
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
          class="flex-1 w-full px-7 py-5 bg-zinc-950/40 font-mono text-xs leading-relaxed text-zinc-200 placeholder:text-zinc-600 focus:outline-none resize-none"
          @keydown.meta.s.prevent="saveRules"
          @keydown.ctrl.s.prevent="saveRules"
          @keydown.meta.enter.prevent="saveRules"
          @keydown.ctrl.enter.prevent="saveRules"
        />
      </div>
    </DialogContent>
  </Dialog>
</template>
