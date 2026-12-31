<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  AlertTriangle,
  Check,
  ChevronDown,
  Pencil,
  Play,
  Plus,
  RotateCcw,
  Trash2,
  X,
} from 'lucide-vue-next'
import { api, extractApiError } from '@/services/api'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import type { WorkspaceAgentItem } from '@/components/hex3d/HexWorkspace3D.vue'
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

export interface BlackboardRuleItem {
  id: string
  title: string
  content: string
  enabled: boolean
  require_approval: boolean
  agent_ids: string[]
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
  rules?: BlackboardRuleItem[]
  guardrails?: BlackboardGuardrail[]
  updated_at?: string
}

export interface BlackboardFullState {
  content: string
  version: number
  updated_by: string
  updated_at?: string | null
  rules: BlackboardRuleItem[]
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
  agents: WorkspaceAgentItem[]
  seatedAgentIds: Set<string>
  objectives: BlackboardObjectiveItem[]
  tasks: BlackboardTaskItem[]
}>()

const emit = defineEmits<{
  (e: 'update:open', value: boolean): void
  (e: 'objectives-changed'): void
  (e: 'tasks-changed'): void
}>()

const { t } = useI18n()

const errorMsg = ref('')

//顶部目标筛选栏状态（新建目标统一在右侧黑板群聊通过 @工蜂 + 目标下达 Skill 发起）
const selectedObjectiveId = ref<string>('all')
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

const unclassifiedTaskCount = computed(() =>
  props.tasks.filter((tk) => !tk.objective_id || !objectiveMap.value.has(tk.objective_id)).length,
)

const hasObjectiveStrip = computed(
  () => activeObjectives.value.length > 0 || archivedObjectives.value.length > 0,
)

const showAllObjectivesTab = computed(
  () =>
    activeObjectives.value.length > 1 ||
    (activeObjectives.value.length === 1 && unclassifiedTaskCount.value > 0),
)

const effectiveObjectiveId = computed<string>(() => {
  if (!showAllObjectivesTab.value && activeObjectives.value.length === 1) {
    return activeObjectives.value[0]!.id
  }
  return selectedObjectiveId.value
})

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
  if (effectiveObjectiveId.value === 'all') return null
  return activeObjectives.value.find((o) => o.id === effectiveObjectiveId.value) || null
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
    if (effectiveObjectiveId.value !== 'all') {
      return tk.objective_id === effectiveObjectiveId.value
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

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return
    errorMsg.value = ''
    editingTaskId.value = null
    showArchivedPopover.value = false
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
  let title = newCardTitle.value.trim()
  if (!title || creatingCard.value) return
  let chosenAssignee: string | null = newCardAssigneeId.value || null
  if (!chosenAssignee) {
    for (const ag of orderedRosterAgents.value) {
      const displayToken = ag.display_name ? `@${ag.display_name}` : ''
      const slugToken = `@${ag.slug}`
      if (displayToken && title.includes(displayToken)) {
        chosenAssignee = ag.id
        title = title.replace(displayToken, '').trim() || title
        break
      }
      if (title.toLowerCase().includes(slugToken.toLowerCase())) {
        chosenAssignee = ag.id
        title = title.replace(new RegExp(`@${ag.slug}\\b`, 'i'), '').trim() || title
        break
      }
    }
  }
  creatingCard.value = true
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/tasks`, {
      title,
      objective_id: effectiveObjectiveId.value === 'all' ? null : effectiveObjectiveId.value,
      assignee_agent_id: chosenAssignee,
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

      <!--固定46px纯粹看板顶栏：无Tab切换，全部文案严格共线-->
      <div class="h-[46px] px-5 border-b border-zinc-800/80 bg-[#0e0e11] flex items-center justify-between gap-4 shrink-0">
        <div class="flex items-center h-full min-w-0">
          <span class="w-1.5 h-1.5 bg-amber-400 rotate-45 shadow-[0_0_8px_rgba(251,191,36,0.75)] mr-2.5 shrink-0" />
          <DialogTitle class="text-[13px] leading-none font-semibold text-zinc-100 shrink-0">
            {{ t('workspace.blackboard') }}
          </DialogTitle>
          <template v-if="workspaceName">
            <span class="hidden sm:block h-3.5 w-px bg-zinc-800 mx-3 shrink-0" />
            <span class="hidden sm:block text-[13px] leading-none text-zinc-400 truncate max-w-[240px]">
              {{ workspaceName }}
            </span>
          </template>
          <span
            v-if="totalBlockedCount > 0"
            class="ml-3 px-1.5 py-0.5 rounded-[3px] text-[10px] font-mono bg-amber-500/20 border border-amber-500/40 text-amber-300 leading-none shrink-0"
          >
            {{ t('workspace.bbBlockedCountShort', { count: totalBlockedCount }) }}
          </span>
        </div>

        <div class="flex items-center gap-2 shrink-0">
          <span class="inline-flex items-center gap-1.5 text-xs leading-none text-zinc-400 mr-1">
            <span
              class="w-1.5 h-1.5 rounded-full shrink-0"
              :class="seatedOnlineCount > 0 ? 'bg-emerald-400' : 'bg-zinc-600'"
            />
            <span>{{ t('workspace.roundtableSeatedBadge', { seated: seatedAgents.length, total: agents.length }) }}</span>
          </span>

          <button
            type="button"
            :aria-label="t('common.close')"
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

      <!--100%纯粹的人类PMO四列看板泳道（0目标时零夹层横栏，有目标时扁平底线页签）-->
      <div class="flex-1 min-h-0 flex flex-col overflow-hidden">
        <!--按需显现的扁平目标页签条（无胶囊堆砌、无重复新建按钮）-->
        <div
          v-if="hasObjectiveStrip"
          class="h-9 px-5 border-b border-zinc-800/75 bg-[#0c0c0f] flex items-center justify-between gap-4 shrink-0"
        >
          <div class="flex items-center gap-5 h-full min-w-0 overflow-x-auto no-scrollbar">
            <button
              v-if="showAllObjectivesTab"
              type="button"
              class="relative h-full inline-flex items-center text-xs leading-none transition-colors cursor-pointer shrink-0 focus:outline-none"
              :class="
                effectiveObjectiveId === 'all'
                  ? 'text-amber-300 font-medium'
                  : 'text-zinc-400 hover:text-zinc-200'
              "
              @click="selectedObjectiveId = 'all'"
            >
              <span>{{ t('workspace.bbScopeAll') }}</span>
              <span
                v-if="effectiveObjectiveId === 'all'"
                class="absolute bottom-0 left-0 right-0 h-[2px] bg-amber-400"
              />
            </button>

            <div
              v-for="obj in activeObjectives"
              :key="obj.id"
              class="group/tab relative h-full inline-flex items-center gap-1.5 shrink-0"
            >
              <button
                type="button"
                class="h-full inline-flex items-center gap-1.5 text-xs leading-none transition-colors cursor-pointer focus:outline-none"
                :class="
                  effectiveObjectiveId === obj.id
                    ? 'text-zinc-100 font-medium'
                    : 'text-zinc-400 hover:text-zinc-200'
                "
                @click="
                  selectedObjectiveId =
                    showAllObjectivesTab && selectedObjectiveId === obj.id ? 'all' : obj.id
                "
              >
                <span class="truncate max-w-[220px]">{{ obj.title }}</span>
                <span
                  v-if="objectiveCardStats.get(obj.id)?.total"
                  class="font-mono text-[11px] tabular-nums"
                  :class="effectiveObjectiveId === obj.id ? 'text-amber-300' : 'text-zinc-500'"
                >
                  {{ objectiveCardStats.get(obj.id)!.done }}/{{ objectiveCardStats.get(obj.id)!.total }}
                </span>
              </button>

              <div
                v-if="effectiveObjectiveId === obj.id"
                class="inline-flex items-center gap-0.5 ml-0.5"
              >
                <button
                  type="button"
                  :aria-label="t('workspace.bbCompleteObjectiveTitle')"
                  class="p-0.5 rounded text-zinc-500 hover:text-emerald-400 inline-flex items-center cursor-pointer focus:outline-none"
                  @click="setObjectiveStatus(obj.id, 'done')"
                >
                  <Check class="w-3 h-3" />
                </button>
                <button
                  type="button"
                  :aria-label="t('common.delete')"
                  class="p-0.5 rounded text-zinc-500 hover:text-red-400 inline-flex items-center cursor-pointer focus:outline-none"
                  @click="removeObjective(obj.id)"
                >
                  <X class="w-3 h-3" />
                </button>
              </div>

              <span
                v-if="effectiveObjectiveId === obj.id"
                class="absolute bottom-0 left-0 right-0 h-[2px] bg-amber-400"
              />
            </div>
          </div>

          <div class="flex items-center gap-2 shrink-0">
            <button
              v-if="
                selectedActiveObjective &&
                !(objectiveCardStats.get(selectedActiveObjective.id)?.active) &&
                !(objectiveCardStats.get(selectedActiveObjective.id)?.blocked) &&
                (objectiveCardStats.get(selectedActiveObjective.id)?.done || 0) <
                  (objectiveCardStats.get(selectedActiveObjective.id)?.total || 1)
              "
              type="button"
              class="h-6 px-2 rounded-[3px] text-xs leading-none text-amber-300 hover:text-amber-200 hover:bg-amber-500/10 inline-flex items-center gap-1 transition-colors cursor-pointer shrink-0 focus:outline-none"
              :disabled="launchingObjectiveId === selectedActiveObjective.id"
              @click="kickoffObjective(selectedActiveObjective.id)"
            >
              <Play class="w-2.5 h-2.5 fill-current" />
              <span>{{ t('workspace.bbRunObjectiveBtn') }}</span>
            </button>

            <div v-if="archivedObjectives.length > 0" class="relative">
              <button
                type="button"
                class="h-6 px-1.5 rounded-[3px] text-[11px] leading-none text-zinc-500 hover:text-zinc-300 inline-flex items-center gap-1 cursor-pointer focus:outline-none"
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
                      :aria-label="t('workspace.bbReopenObjectiveTitle')"
                      class="p-1 rounded text-zinc-400 hover:text-zinc-100 cursor-pointer focus:outline-none"
                      @click="setObjectiveStatus(arch.id, 'active')"
                    >
                      <RotateCcw class="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      :aria-label="t('common.delete')"
                      class="p-1 rounded text-zinc-500 hover:text-red-400 cursor-pointer focus:outline-none"
                      @click="removeObjective(arch.id)"
                    >
                      <Trash2 class="w-3 h-3" />
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!--四列等宽PMO看板泳道-->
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
                :aria-label="t('workspace.bbNewCardBtn')"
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
                <div
                  v-if="(effectiveObjectiveId === 'all' && showAllObjectivesTab && getObjectiveTitle(card.objective_id)) || editingTaskId !== card.id"
                  class="flex items-center justify-between gap-1.5"
                >
                  <span
                    v-if="effectiveObjectiveId === 'all' && showAllObjectivesTab && getObjectiveTitle(card.objective_id)"
                    class="text-[10px] leading-none text-zinc-500 truncate"
                  >
                    {{ getObjectiveTitle(card.objective_id) }}
                  </span>
                  <span v-else />

                  <div class="opacity-0 group-hover/card:opacity-100 transition-opacity flex items-center gap-0.5 shrink-0">
                    <button
                      type="button"
                      :aria-label="t('workspace.bbRenameItemTitle')"
                      class="p-0.5 rounded text-zinc-500 hover:text-zinc-200 cursor-pointer"
                      @click.stop="startEditCard(card)"
                    >
                      <Pencil class="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      :aria-label="t('workspace.deleteTaskTitle')"
                      class="p-0.5 rounded text-zinc-500 hover:text-red-400 cursor-pointer"
                      @click.stop="removeCard(card.id)"
                    >
                      <Trash2 class="w-3 h-3" />
                    </button>
                  </div>
                </div>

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
                    :aria-label="t('workspace.statusDone')"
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

              <button
                v-if="lane.key === 'todo' && lane.items.length === 0 && !addingCardOpen"
                type="button"
                class="flex-1 min-h-[120px] rounded-[4px] flex items-center justify-center text-[11px] text-zinc-600 hover:bg-zinc-900/40 hover:text-zinc-400 transition-colors cursor-pointer focus:outline-none focus-visible:outline-none"
                @click="openNewCardComposer()"
              >
                {{ lane.emptyHint }}
              </button>
              <div
                v-else-if="lane.key !== 'todo' && lane.items.length === 0"
                class="flex-1 min-h-[120px] flex items-center justify-center text-[11px] text-zinc-600 select-none"
              >
                {{ lane.emptyHint }}
              </div>
            </div>
          </div>
        </div>
      </div>
    </DialogContent>
  </Dialog>
</template>
