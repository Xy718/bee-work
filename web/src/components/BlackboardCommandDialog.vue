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
  doneCount: number
  totalCount: number
}

const UNCLASSIFIED_KEY = '__unclassified__'

const props = defineProps<{
  open: boolean
  workspaceId: string
  blackboard: BlackboardFullState
  agents: WorkspaceAgentItem[]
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

//进展视图状态
const expandedIds = ref<Set<string>>(new Set())
const addingObjective = ref(false)
const newObjectiveTitle = ref('')
const newObjectiveInputRef = ref<HTMLInputElement | null>(null)
const creatingObjective = ref(false)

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

function getAgentLabel(agentId: string | null | undefined): string {
  if (!agentId) return ''
  const ag = agentMap.value.get(agentId)
  return ag ? ag.display_name || ag.slug : ''
}

const activeObjectivesRaw = computed(() =>
  props.objectives.filter((o) => o.status !== 'done'),
)

const completedObjectives = computed(() =>
  props.objectives.filter((o) => o.status === 'done'),
)

function buildStepBuckets(items: BlackboardTaskItem[]) {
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

  return {
    blockedSteps,
    inProgressSteps,
    visibleSteps: [...inProgressSteps, ...todoSteps, ...doneSteps],
    doneCount: doneSteps.length,
    totalCount: items.length,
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
    const buckets = buildStepBuckets(byObj.get(obj.id) || [])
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

const totalBlockedCount = computed(() =>
  props.tasks.filter((tk) => tk.status === 'blocked').length,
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

function openNewObjectiveInput() {
  activeTab.value = 'progress'
  addingObjective.value = true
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
    return 'bg-amber-300'
  }
  if (group.totalCount > 0 && group.doneCount === group.totalCount) {
    return 'bg-emerald-400'
  }
  return 'bg-zinc-600'
}

async function submitNewObjective() {
  const title = newObjectiveTitle.value.trim()
  if (!title || creatingObjective.value) return
  creatingObjective.value = true
  errorMsg.value = ''
  try {
    const { data } = await api.post(`/workspaces/${props.workspaceId}/objectives`, { title })
    newObjectiveTitle.value = ''
    addingObjective.value = false
    if (data?.id) {
      const next = new Set(expandedIds.value)
      next.add(data.id)
      expandedIds.value = next
    }
    emit('objectives-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    creatingObjective.value = false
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
      class="sm:max-w-[560px] w-[calc(100vw-24px)] max-h-[80vh] p-0 gap-0 overflow-hidden bg-[#0c0c0e] border border-zinc-800/90 shadow-[0_24px_64px_rgba(0,0,0,0.85)] focus:outline-none focus-visible:outline-none focus-visible:ring-0 flex flex-col text-xs"
    >
      <!--顶栏：仅保留黑板标题、进展/规则双视图切换与当前视图低频动作-->
      <div class="h-11 px-4 pr-11 border-b border-zinc-800/80 flex items-center justify-between gap-3 shrink-0">
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" />
          <DialogTitle class="text-[13px] font-semibold text-zinc-100 shrink-0">
            {{ t('workspace.blackboard') }}
          </DialogTitle>

          <div class="inline-flex items-center rounded bg-zinc-900/90 p-0.5 border border-zinc-800/80">
            <button
              type="button"
              class="px-2.5 py-0.5 rounded-[3px] text-xs transition-colors inline-flex items-center gap-1.5"
              :class="
                activeTab === 'progress'
                  ? 'bg-zinc-800 text-zinc-100 font-medium'
                  : 'text-zinc-400 hover:text-zinc-200'
              "
              @click="activeTab = 'progress'"
            >
              <span>{{ t('workspace.bbTabProgress') }}</span>
              <span
                v-if="totalBlockedCount > 0"
                class="px-1 rounded text-[10px] font-mono bg-amber-500/20 text-amber-300"
              >
                {{ totalBlockedCount }}
              </span>
            </button>
            <button
              type="button"
              class="px-2.5 py-0.5 rounded-[3px] text-xs transition-colors"
              :class="
                activeTab === 'rules'
                  ? 'bg-zinc-800 text-zinc-100 font-medium'
                  : 'text-zinc-400 hover:text-zinc-200'
              "
              @click="activeTab = 'rules'"
            >
              {{ t('workspace.bbTabRules') }}
            </button>
          </div>
        </div>

        <div class="flex items-center gap-1 shrink-0">
          <template v-if="activeTab === 'progress'">
            <button
              type="button"
              class="h-6 px-2 rounded text-xs text-zinc-400 hover:text-amber-300 hover:bg-zinc-900 inline-flex items-center gap-1 transition-colors"
              @click="openNewObjectiveInput"
            >
              <Plus class="w-3.5 h-3.5" />
              <span>{{ t('workspace.bbNewObjectiveBtn') }}</span>
            </button>
          </template>

          <template v-else>
            <template v-if="rulesMode === 'read'">
              <button
                v-if="blackboard.history.length > 0"
                type="button"
                :title="t('workspace.bbHistoryTitle')"
                class="p-1.5 rounded transition-colors"
                :class="
                  historyOpen
                    ? 'bg-zinc-800 text-amber-300'
                    : 'text-zinc-500 hover:text-zinc-200 hover:bg-zinc-900'
                "
                @click="historyOpen = !historyOpen"
              >
                <History class="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                class="h-6 px-2.5 rounded text-xs text-zinc-300 hover:text-amber-300 hover:bg-zinc-900 transition-colors"
                @click="enterEditRules"
              >
                {{ t('workspace.bbEditRulesBtn') }}
              </button>
            </template>
            <template v-else>
              <button
                type="button"
                class="h-6 px-2 rounded text-xs text-zinc-400 hover:text-zinc-200 transition-colors"
                @click="rulesMode = 'read'"
              >
                {{ t('common.cancel') }}
              </button>
              <button
                type="button"
                class="h-6 px-2.5 rounded text-xs bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-medium transition-colors"
                :disabled="savingRules"
                @click="saveRules"
              >
                {{ savingRules ? t('common.saving') : t('common.save') }}
              </button>
            </template>
          </template>
        </div>
      </div>

      <!--错误提示条（仅异常时显示）-->
      <div
        v-if="errorMsg"
        class="px-4 py-1.5 border-b border-red-500/35 bg-red-950/30 text-red-300 text-[11px] flex items-center justify-between gap-2 shrink-0"
      >
        <span>{{ errorMsg }}</span>
        <button type="button" class="text-red-300 hover:text-red-100" @click="errorMsg = ''">
          <X class="w-3.5 h-3.5" />
        </button>
      </div>

      <!--视图一：进展（多目标并行清单，一级只透出目标与阻塞，子步骤按需展开）-->
      <div v-if="activeTab === 'progress'" class="flex-1 min-h-0 overflow-y-auto flex flex-col">
        <!--新建目标单行输入-->
        <div
          v-if="addingObjective || activeObjectiveGroups.length === 0"
          class="px-4 py-2.5 border-b border-zinc-800/60 flex items-center gap-2.5"
        >
          <span class="w-2 h-2 rounded-full border border-amber-400/70 shrink-0" />
          <input
            ref="newObjectiveInputRef"
            v-model="newObjectiveTitle"
            type="text"
            :placeholder="t('workspace.bbNewObjectivePlaceholder')"
            class="flex-1 bg-transparent text-[13px] text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
            @keydown.enter.prevent="submitNewObjective"
            @keydown.esc.prevent="addingObjective = false"
          />
          <button
            v-if="newObjectiveTitle.trim()"
            type="button"
            class="h-6 px-2.5 rounded bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-medium text-[11px] transition-colors shrink-0"
            :disabled="creatingObjective"
            @click="submitNewObjective"
          >
            {{ t('common.create') }}
          </button>
        </div>

        <!--活跃目标列表-->
        <div v-if="activeObjectiveGroups.length > 0" class="divide-y divide-zinc-800/55">
          <div v-for="group in activeObjectiveGroups" :key="group.id" class="group/obj">
            <!--一级目标行-->
            <div
              class="px-4 py-2.5 flex items-center gap-2.5 hover:bg-zinc-900/45 transition-colors cursor-pointer select-none"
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
                  class="flex-1 bg-zinc-900 px-2 py-0.5 rounded border border-amber-500/50 text-[13px] text-zinc-100 focus:outline-none"
                  @click.stop
                  @keydown.enter.prevent="saveRenameObjective(group.id)"
                  @keydown.esc.prevent="editingObjectiveId = null"
                />
                <button
                  type="button"
                  class="p-1 rounded text-emerald-400 hover:bg-zinc-800 shrink-0"
                  @click.stop="saveRenameObjective(group.id)"
                >
                  <Check class="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  class="p-1 rounded text-zinc-400 hover:bg-zinc-800 shrink-0"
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
                  class="text-[11px] text-amber-200/85 truncate max-w-[150px] shrink-0"
                >
                  {{ formatGroupActiveSummary(group) }}
                </span>

                <span
                  v-if="group.totalCount > 0"
                  class="font-mono text-[11px] shrink-0"
                  :class="
                    group.doneCount === group.totalCount ? 'text-emerald-400' : 'text-zinc-500'
                  "
                >
                  {{ group.doneCount }}/{{ group.totalCount }}
                </span>

                <!--二级悬停目标管理按钮-->
                <div
                  v-if="!group.isSynthetic"
                  class="opacity-0 group-hover/obj:opacity-100 transition-opacity flex items-center gap-0.5 shrink-0"
                  @click.stop
                >
                  <button
                    type="button"
                    :title="t('workspace.bbCompleteObjectiveTitle')"
                    class="p-1 rounded text-zinc-400 hover:text-emerald-400 hover:bg-zinc-800 transition-colors"
                    @click="setObjectiveStatus(group.id, 'done')"
                  >
                    <Check class="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    :title="t('workspace.bbRenameObjectiveTitle')"
                    class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800 transition-colors"
                    @click="startRenameObjective(group)"
                  >
                    <Pencil class="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    :title="t('common.delete')"
                    class="p-1 rounded text-zinc-500 hover:text-red-400 hover:bg-zinc-800 transition-colors"
                    @click="removeObjective(group.id)"
                  >
                    <Trash2 class="w-3 h-3" />
                  </button>
                </div>
              </template>
            </div>

            <!--一级异常直出：阻塞项即使在目标折叠时也直接浮出，输入决定即可解除-->
            <div v-if="group.blockedSteps.length > 0" class="px-4 pb-2.5 space-y-2">
              <div
                v-for="blk in group.blockedSteps"
                :key="blk.id"
                class="rounded border border-amber-500/30 bg-amber-500/[0.05] px-3 py-2 space-y-1.5"
              >
                <div class="flex items-start justify-between gap-2">
                  <div class="flex items-start gap-1.5 min-w-0">
                    <AlertTriangle class="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
                    <span class="text-xs font-medium text-amber-100 leading-snug break-words">
                      {{ blk.title }}
                    </span>
                  </div>
                  <div class="flex items-center gap-1 shrink-0">
                    <span
                      v-if="blk.assignee_agent_id"
                      class="text-[11px] font-mono text-amber-300/85"
                    >
                      @{{ getAgentLabel(blk.assignee_agent_id) }}
                    </span>
                    <button
                      type="button"
                      :title="t('workspace.deleteTaskTitle')"
                      class="p-0.5 rounded text-zinc-500 hover:text-red-400"
                      @click="removeStep(blk.id)"
                    >
                      <Trash2 class="w-3 h-3" />
                    </button>
                  </div>
                </div>

                <div
                  v-if="blk.description && blk.description.trim() !== blk.title.trim()"
                  class="text-[11px] text-zinc-300 leading-relaxed pl-5 whitespace-pre-line"
                >
                  {{ blk.description }}
                </div>

                <div class="pl-5 flex items-center gap-1.5 pt-0.5">
                  <input
                    v-model="blockerDrafts[blk.id]"
                    type="text"
                    :placeholder="t('workspace.bbUnblockPlaceholder')"
                    class="flex-1 h-7 px-2.5 rounded bg-zinc-950/90 border border-zinc-800 focus:border-amber-500/50 text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
                    @keydown.enter.prevent="submitUnblock(blk)"
                  />
                  <button
                    type="button"
                    class="h-7 px-2.5 rounded bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-medium text-[11px] transition-colors shrink-0"
                    :disabled="resolvingTaskId === blk.id || !(blockerDrafts[blk.id] || '').trim()"
                    @click="submitUnblock(blk)"
                  >
                    {{ t('workspace.bbUnblockBtn') }}
                  </button>
                </div>
              </div>
            </div>

            <!--二级展开区：该目标下的具体步骤（正在做 / 待办 / 已完成）与添加入口-->
            <div v-if="expandedIds.has(group.id)" class="pl-9 pr-4 pb-2.5 space-y-0.5">
              <div
                v-for="step in group.visibleSteps"
                :key="step.id"
                class="group/step flex items-center gap-2 py-1 px-1.5 rounded hover:bg-zinc-900/60 transition-colors"
              >
                <button
                  type="button"
                  class="shrink-0 flex items-center justify-center"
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
                  class="text-[10px] text-amber-300/90 shrink-0"
                >
                  {{ t('workspace.statusInProgress') }}
                </span>

                <select
                  v-if="agents.length > 0"
                  :value="step.assignee_agent_id || ''"
                  class="appearance-none bg-transparent text-[11px] font-mono focus:outline-none cursor-pointer text-right max-w-[120px] truncate transition-opacity"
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
                    class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800 transition-colors"
                    :disabled="dispatchingStepId === step.id"
                    @click="dispatchStep(step)"
                  >
                    <Play class="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    :title="t('workspace.deleteTaskTitle')"
                    class="p-1 rounded text-zinc-500 hover:text-red-400 hover:bg-zinc-800 transition-colors"
                    @click="removeStep(step.id)"
                  >
                    <Trash2 class="w-3 h-3" />
                  </button>
                </div>
              </div>

              <!--无边框单行添加步骤-->
              <div class="flex items-center gap-2 py-1 px-1.5">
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
                  class="appearance-none bg-transparent text-[11px] font-mono text-zinc-400 hover:text-amber-300 focus:outline-none cursor-pointer max-w-[116px] truncate"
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
                  class="text-[11px] text-amber-400 hover:text-amber-300 font-medium px-1.5 py-0.5 shrink-0"
                  :disabled="creatingStepFor === group.id"
                  @click="submitNewStep(group.id)"
                >
                  {{ t('common.add') }}
                </button>
              </div>
            </div>
          </div>
        </div>

        <!--三级收纳：已完成目标默认折叠成一行-->
        <div v-if="completedObjectives.length > 0" class="border-t border-zinc-800/55 mt-auto">
          <button
            type="button"
            class="w-full px-4 py-2 text-left text-[11px] text-zinc-500 hover:text-zinc-300 flex items-center gap-1.5 transition-colors"
            @click="showCompletedObjectives = !showCompletedObjectives"
          >
            <ChevronDown v-if="showCompletedObjectives" class="w-3 h-3" />
            <ChevronRight v-else class="w-3 h-3" />
            <span>{{ t('workspace.bbCompletedObjectivesFold', { count: completedObjectives.length }) }}</span>
          </button>

          <div v-if="showCompletedObjectives" class="px-4 pb-2.5 space-y-1">
            <div
              v-for="doneObj in completedObjectives"
              :key="doneObj.id"
              class="group/done flex items-center justify-between gap-2 py-1 px-1.5 rounded hover:bg-zinc-900/45"
            >
              <div class="flex items-center gap-2 min-w-0">
                <Check class="w-3.5 h-3.5 text-emerald-500/70 shrink-0" />
                <span class="text-xs text-zinc-500 line-through truncate">{{ doneObj.title }}</span>
              </div>
              <div class="opacity-0 group-hover/done:opacity-100 transition-opacity flex items-center gap-0.5 shrink-0">
                <button
                  type="button"
                  :title="t('workspace.bbReopenObjectiveTitle')"
                  class="p-1 rounded text-zinc-500 hover:text-zinc-200 hover:bg-zinc-800"
                  @click="setObjectiveStatus(doneObj.id, 'active')"
                >
                  <RotateCcw class="w-3 h-3" />
                </button>
                <button
                  type="button"
                  :title="t('common.delete')"
                  class="p-1 rounded text-zinc-500 hover:text-red-400 hover:bg-zinc-800"
                  @click="removeObjective(doneObj.id)"
                >
                  <Trash2 class="w-3 h-3" />
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!--视图二：规则（与任务及阻塞完全隔离的纯净文档视图）-->
      <div v-else class="flex-1 min-h-0 flex flex-col overflow-hidden">
        <!--三级历史回滚面板（仅点击顶栏历史图标时滑出）-->
        <div
          v-if="historyOpen && rulesMode === 'read'"
          class="px-4 py-2 border-b border-zinc-800/70 bg-zinc-900/40 max-h-36 overflow-y-auto divide-y divide-zinc-800/50 shrink-0"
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
              class="px-2 py-0.5 rounded border border-zinc-800 hover:border-amber-500/40 text-[11px] text-zinc-300 hover:text-amber-300 transition-colors shrink-0"
              :disabled="rollingBackVersion !== null"
              @click="rollbackToVersion(h.version)"
            >
              {{ t('workspace.bbRollbackBtn') }}
            </button>
          </div>
        </div>

        <div v-if="rulesMode === 'read'" class="flex-1 overflow-y-auto px-5 py-4">
          <div
            v-if="!effectiveRulesMarkdown"
            class="py-14 flex flex-col items-center justify-center gap-2.5 text-zinc-500"
          >
            <span>{{ t('workspace.bbEmptyRules') }}</span>
            <button
              type="button"
              class="px-3 py-1 rounded border border-zinc-800 bg-zinc-900/80 hover:border-amber-500/40 text-xs text-zinc-300 hover:text-amber-300 transition-colors"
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
          class="flex-1 w-full px-5 py-4 bg-transparent font-mono text-xs leading-relaxed text-zinc-200 placeholder:text-zinc-600 focus:outline-none resize-none min-h-[300px]"
          @keydown.meta.s.prevent="saveRules"
          @keydown.ctrl.s.prevent="saveRules"
          @keydown.meta.enter.prevent="saveRules"
          @keydown.ctrl.enter.prevent="saveRules"
        />
      </div>
    </DialogContent>
  </Dialog>
</template>
