<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  AlertTriangle,
  Check,
  Eye,
  FileText,
  FolderOpen,
  History,
  LayoutGrid,
  Pencil,
  Play,
  Plus,
  RotateCcw,
  Save,
  Shield,
  Trash2,
  X,
} from 'lucide-vue-next'
import { api, extractApiError } from '@/services/api'
import ChatMarkdown from '@/components/ChatMarkdown.vue'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import type { WorkspaceAgentItem } from '@/components/hex3d/HexWorkspace3D.vue'
import { toggleMarkdownCheckboxAt } from '@/lib/markdown'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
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

export interface BlackboardDeliverable {
  id: string
  title: string
  path: string
  summary?: string
  agent_id: string
  agent_slug: string
  agent_name: string
  device_id: string
  working_dir: string
  updated_at?: string
}

export interface BlackboardDecision {
  id: string
  question: string
  context?: string
  options?: string[]
  agent_id?: string | null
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
  deliverables: BlackboardDeliverable[]
  decisions: BlackboardDecision[]
  history: BlackboardHistoryEntry[]
}

export interface BlackboardTaskItem {
  id: string
  title: string
  description: string
  status: string
  priority: string
  assignee_agent_id: string | null
}

const props = defineProps<{
  open: boolean
  workspaceId: string
  blackboard: BlackboardFullState
  agents: WorkspaceAgentItem[]
  seatedAgentIds: Set<string>
  tasks: BlackboardTaskItem[]
}>()

const emit = defineEmits<{
  (e: 'update:open', value: boolean): void
  (e: 'blackboard-changed', next: BlackboardFullState): void
  (e: 'tasks-changed'): void
  (e: 'locate-deliverable', item: BlackboardDeliverable): void
}>()

const { t } = useI18n()

const errorMsg = ref('')
const historyDrawerOpen = ref(false)
const rollingBackVersion = ref<number | null>(null)

// Left Column 1: Human Guardrails state
const addingGuardrail = ref(false)
const newGuardrailKey = ref('')
const newGuardrailVal = ref('')
const editingGuardrailId = ref<string | null>(null)
const editGuardrailKey = ref('')
const editGuardrailVal = ref('')
const savingGuardrails = ref(false)

// Left Column 2: Shared Ledger state
const ledgerMode = ref<'read' | 'edit'>('read')
const ledgerDraft = ref('')
const savingLedger = ref(false)

// Right Column 1: Pending Human Decisions
const showResolvedDecisions = ref(false)
const addingDecision = ref(false)
const newDecisionQuestion = ref('')
const newDecisionContext = ref('')
const resolvingId = ref('')
const decisionDrafts = reactive<Record<string, { resolution: string; guardrailKey: string }>>({})

// Right Column 2: Action Board (Tasks)
const newTaskTitle = ref('')
const newTaskAssignee = ref('')
const creatingTask = ref(false)

// Right Column 3: Cross-Station Deliverables Index & Inline Preview
const addingDeliverable = ref(false)
const newDelivAgentId = ref('')
const newDelivPath = ref('')
const newDelivTitle = ref('')
const savingDeliverable = ref(false)
const previewDeliverable = ref<BlackboardDeliverable | null>(null)
const previewText = ref('')
const previewBinary = ref(false)
const loadingPreview = ref(false)

const seatedAgents = computed(() =>
  props.agents.filter((a) => props.seatedAgentIds.has(a.id)),
)
const isolatedAgents = computed(() =>
  props.agents.filter((a) => !props.seatedAgentIds.has(a.id)),
)
const openDecisions = computed(() =>
  (props.blackboard.decisions || []).filter((d) => d.status === 'open'),
)
const resolvedDecisions = computed(() =>
  (props.blackboard.decisions || []).filter((d) => d.status === 'resolved'),
)
const openTaskCount = computed(() =>
  props.tasks.filter((tk) => tk.status !== 'done').length,
)

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      errorMsg.value = ''
      ledgerMode.value = 'read'
      ledgerDraft.value = props.blackboard.content || ''
      historyDrawerOpen.value = false
      previewDeliverable.value = null
      if (!newDelivAgentId.value && props.agents.length > 0) {
        newDelivAgentId.value = props.agents[0].id
      }
    }
  },
)

function ensureDecisionDraft(id: string) {
  if (!decisionDrafts[id]) {
    decisionDrafts[id] = { resolution: '', guardrailKey: '' }
  }
  return decisionDrafts[id]
}

function enterEditLedger() {
  ledgerDraft.value = props.blackboard.content || ''
  ledgerMode.value = 'edit'
}

async function saveLedger() {
  savingLedger.value = true
  errorMsg.value = ''
  try {
    const { data } = await api.put(`/workspaces/${props.workspaceId}/blackboard`, {
      content: ledgerDraft.value,
      summary: 'Updated Shared Ledger',
    })
    emit('blackboard-changed', data)
    ledgerMode.value = 'read'
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.saveBlackboardFailed'))
  } finally {
    savingLedger.value = false
  }
}

async function onToggleLedgerCheckbox(taskIdx: number) {
  const updated = toggleMarkdownCheckboxAt(props.blackboard.content || '', taskIdx)
  if (updated === props.blackboard.content) return
  errorMsg.value = ''
  try {
    const { data } = await api.put(`/workspaces/${props.workspaceId}/blackboard`, {
      content: updated,
      summary: 'Toggled checklist item',
    })
    emit('blackboard-changed', data)
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.saveBlackboardFailed'))
  }
}

async function persistGuardrails(nextList: BlackboardGuardrail[], summary: string) {
  savingGuardrails.value = true
  errorMsg.value = ''
  try {
    const { data } = await api.put(`/workspaces/${props.workspaceId}/blackboard`, {
      guardrails: nextList.map((g) => ({ id: g.id, key: g.key, value: g.value })),
      summary,
    })
    emit('blackboard-changed', data)
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.saveBlackboardFailed'))
  } finally {
    savingGuardrails.value = false
  }
}

async function submitNewGuardrail() {
  const k = newGuardrailKey.value.trim()
  const v = newGuardrailVal.value.trim()
  if (!k || !v || savingGuardrails.value) return
  const next: BlackboardGuardrail[] = [
    ...props.blackboard.guardrails,
    { id: `g-${Date.now()}`, key: k, value: v },
  ]
  await persistGuardrails(next, `Added guardrail '${k}'`)
  newGuardrailKey.value = ''
  newGuardrailVal.value = ''
  addingGuardrail.value = false
}

function startEditGuardrail(g: BlackboardGuardrail) {
  editingGuardrailId.value = g.id
  editGuardrailKey.value = g.key
  editGuardrailVal.value = g.value
}

async function saveEditGuardrail(id: string) {
  const k = editGuardrailKey.value.trim()
  const v = editGuardrailVal.value.trim()
  if (!k || !v || savingGuardrails.value) return
  const next = props.blackboard.guardrails.map((item) =>
    item.id === id ? { ...item, key: k, value: v } : item,
  )
  await persistGuardrails(next, `Updated guardrail '${k}'`)
  editingGuardrailId.value = null
}

async function removeGuardrail(g: BlackboardGuardrail) {
  const next = props.blackboard.guardrails.filter((item) => item.id !== g.id)
  await persistGuardrails(next, `Removed guardrail '${g.key}'`)
}

async function submitNewDecision() {
  const q = newDecisionQuestion.value.trim()
  if (!q) return
  errorMsg.value = ''
  try {
    const { data } = await api.post(`/workspaces/${props.workspaceId}/blackboard/decisions`, {
      question: q,
      context: newDecisionContext.value.trim(),
      options: [],
    })
    emit('blackboard-changed', data)
    newDecisionQuestion.value = ''
    newDecisionContext.value = ''
    addingDecision.value = false
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  }
}

async function resolveDecision(dec: BlackboardDecision) {
  const draft = ensureDecisionDraft(dec.id)
  const ruling = draft.resolution.trim()
  if (!ruling || resolvingId.value) return
  resolvingId.value = dec.id
  errorMsg.value = ''
  try {
    const { data } = await api.post(
      `/workspaces/${props.workspaceId}/blackboard/decisions/${dec.id}/resolve`,
      {
        resolution: ruling,
        save_as_guardrail_key: draft.guardrailKey.trim(),
        dispatch_to_agent: Boolean(dec.agent_id),
      },
    )
    emit('blackboard-changed', data)
    delete decisionDrafts[dec.id]
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    resolvingId.value = ''
  }
}

async function createTask() {
  const title = newTaskTitle.value.trim()
  if (!title || creatingTask.value) return
  creatingTask.value = true
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/tasks`, {
      title,
      assignee_agent_id: newTaskAssignee.value || null,
    })
    newTaskTitle.value = ''
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.createTaskFailed'))
  } finally {
    creatingTask.value = false
  }
}

async function setTaskStatus(taskId: string, statusVal: string) {
  errorMsg.value = ''
  try {
    await api.patch(`/workspaces/${props.workspaceId}/tasks/${taskId}`, { status: statusVal })
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.updateTaskFailed'))
  }
}

async function removeTask(taskId: string) {
  errorMsg.value = ''
  try {
    await api.delete(`/workspaces/${props.workspaceId}/tasks/${taskId}`)
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.deleteTaskFailed'))
  }
}

async function dispatchTask(taskId: string) {
  errorMsg.value = ''
  try {
    await api.post(`/workspaces/${props.workspaceId}/tasks/${taskId}/dispatch`)
    emit('tasks-changed')
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.dispatchTaskFailed'))
  }
}

async function submitDeliverable() {
  const path = newDelivPath.value.trim()
  if (!newDelivAgentId.value || !path || savingDeliverable.value) return
  savingDeliverable.value = true
  errorMsg.value = ''
  try {
    const { data } = await api.post(`/workspaces/${props.workspaceId}/blackboard/deliverables`, {
      agent_id: newDelivAgentId.value,
      path,
      title: newDelivTitle.value.trim(),
      summary: '',
    })
    emit('blackboard-changed', data)
    newDelivPath.value = ''
    newDelivTitle.value = ''
    addingDeliverable.value = false
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    savingDeliverable.value = false
  }
}

async function removeDeliverable(id: string) {
  errorMsg.value = ''
  try {
    const { data } = await api.delete(`/workspaces/${props.workspaceId}/blackboard/deliverables/${id}`)
    emit('blackboard-changed', data)
    if (previewDeliverable.value?.id === id) {
      previewDeliverable.value = null
    }
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  }
}

async function togglePreviewDeliverable(item: BlackboardDeliverable) {
  if (previewDeliverable.value?.id === item.id) {
    previewDeliverable.value = null
    return
  }
  const ag = props.agents.find((a) => a.id === item.agent_id)
  const devId = ag?.device_id || item.device_id
  const rootDir = (ag?.working_dir || item.working_dir || '').replace(/\/+$/, '')
  if (!devId || !rootDir) return

  previewDeliverable.value = item
  previewText.value = ''
  previewBinary.value = false
  loadingPreview.value = true
  errorMsg.value = ''
  try {
    const fullPath = item.path.startsWith('/') ? item.path : `${rootDir}/${item.path}`
    const { data } = await api.get(`/workspaces/${props.workspaceId}/files/read`, {
      params: { device_id: devId, path: fullPath },
    })
    previewBinary.value = Boolean(data.is_binary)
    previewText.value = data.is_binary ? '' : data.content || ''
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.previewFileFailed'))
    previewDeliverable.value = null
  } finally {
    loadingPreview.value = false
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
    ledgerDraft.value = data.content || ''
    historyDrawerOpen.value = false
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
      class="sm:max-w-[880px] w-[calc(100vw-24px)] max-h-[86vh] p-0 gap-0 overflow-hidden bg-zinc-950 border-zinc-800 flex flex-col text-xs"
    >
      <!-- Top Tactical Header Bar (pr-11 reserves space for DialogContent built-in close X) -->
      <div class="px-4 py-3 pr-11 border-b border-zinc-800 bg-zinc-950 flex items-center justify-between gap-3 flex-wrap shrink-0">
        <div class="flex items-center gap-2 min-w-0">
          <span class="w-2 h-2 rounded-full bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.65)] shrink-0" />
          <DialogTitle class="text-sm font-semibold text-zinc-100">
            {{ t('workspace.bbCommandTitle') }}
          </DialogTitle>
          <span class="px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 font-mono text-[11px] text-amber-300">
            v{{ blackboard.version }}
          </span>
          <span
            v-if="blackboard.updated_by"
            class="text-[11px] font-mono text-zinc-400 truncate max-w-40"
          >
            {{ t('workspace.bbUpdatedBy', { actor: blackboard.updated_by }) }}
          </span>
        </div>

        <div class="flex items-center gap-1.5 flex-wrap">
          <span
            v-for="ag in seatedAgents"
            :key="ag.id"
            class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-zinc-800 bg-zinc-900/90 text-[10.5px] font-mono text-zinc-200"
            :title="t('workspace.connectedRoundtable')"
          >
            <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 shrink-0" />
            {{ ag.display_name || ag.slug }}
          </span>
          <span
            v-for="ag in isolatedAgents"
            :key="ag.id"
            class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-zinc-800/70 bg-zinc-950 text-[10.5px] font-mono text-zinc-500"
            :title="t('workspace.isolatedFocus')"
          >
            <span class="w-1.5 h-1.5 rounded-full bg-zinc-600 shrink-0" />
            {{ ag.display_name || ag.slug }}
          </span>

          <Button
            variant="outline"
            size="sm"
            class="h-6 px-2 text-[11px] gap-1 border-zinc-800 bg-zinc-900 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300"
            @click="historyDrawerOpen = !historyDrawerOpen"
          >
            <History class="w-3 h-3 text-amber-400" />
            <span>{{ t('workspace.bbHistoryBtn', { count: blackboard.history.length }) }}</span>
          </Button>
        </div>
      </div>

      <!-- Error Banner (Only when non-empty) -->
      <div
        v-if="errorMsg"
        class="px-4 py-1.5 border-b border-red-500/35 bg-red-950/30 text-red-300 text-[11px] flex items-center justify-between gap-2 shrink-0"
      >
        <span>{{ errorMsg }}</span>
        <button type="button" class="text-red-300 hover:text-red-100" @click="errorMsg = ''">
          <X class="w-3.5 h-3.5" />
        </button>
      </div>

      <!-- Collapsible Version History & One-Click Rollback Bar -->
      <div
        v-if="historyDrawerOpen"
        class="px-4 py-2.5 border-b border-zinc-800 bg-zinc-900/60 max-h-40 overflow-y-auto space-y-1.5 shrink-0"
      >
        <div v-if="blackboard.history.length === 0" class="text-zinc-500 py-1">
          {{ t('workspace.bbNoHistory') }}
        </div>
        <div
          v-for="h in blackboard.history"
          :key="h.version"
          class="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded border border-zinc-800 bg-zinc-950/80"
        >
          <div class="flex items-center gap-2 min-w-0">
            <span class="font-mono text-[11px] text-amber-300 shrink-0">v{{ h.version }}</span>
            <span class="font-mono text-[11px] text-zinc-300 shrink-0">{{ h.updated_by }}</span>
            <span class="text-zinc-400 truncate">{{ h.summary || '-' }}</span>
            <span class="text-[10px] font-mono text-zinc-600 shrink-0">{{ formatTimeShort(h.updated_at) }}</span>
          </div>
          <Button
            variant="outline"
            size="sm"
            class="h-6 px-2 text-[11px] gap-1 shrink-0 border-zinc-800 hover:border-amber-500/50 hover:text-amber-300"
            :disabled="rollingBackVersion !== null"
            @click="rollbackToVersion(h.version)"
          >
            <RotateCcw class="w-2.5 h-2.5" />
            <span>{{ t('workspace.bbRollbackBtn') }}</span>
          </Button>
        </div>
      </div>

      <!-- Dual-Column Main Body -->
      <div class="flex-1 min-h-0 grid grid-cols-1 md:grid-cols-12 divide-y md:divide-y-0 md:divide-x divide-zinc-800 overflow-hidden">
        <!-- LEFT COLUMN (7 cols): Human Guardrails + Shared Ledger -->
        <div class="md:col-span-7 flex flex-col min-h-0 overflow-y-auto p-4 space-y-4">
          <!-- Section 1: Human Sovereignty Guardrails -->
          <section class="rounded-md border border-zinc-800/90 bg-zinc-900/35 p-3 space-y-2.5">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1.5">
                <Shield class="w-3.5 h-3.5 text-amber-400" />
                <span class="font-semibold text-zinc-100">{{ t('workspace.bbGuardrailsTitle') }}</span>
                <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/10 border border-amber-500/30 text-amber-300">
                  {{ t('workspace.bbHumanOnlyBadge') }}
                </span>
              </div>
              <Button
                variant="outline"
                size="sm"
                class="h-6 px-2 text-[11px] gap-1 border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300"
                @click="addingGuardrail = !addingGuardrail"
              >
                <Plus class="w-3 h-3 text-amber-400" />
                <span>{{ t('workspace.bbAddGuardrail') }}</span>
              </Button>
            </div>

            <div v-if="addingGuardrail" class="flex items-center gap-1.5">
              <Input
                v-model="newGuardrailKey"
                :placeholder="t('workspace.bbGuardrailKeyPlaceholder')"
                class="h-7 w-28 text-xs font-mono bg-zinc-950 border-zinc-800 shrink-0"
                @keydown.enter.prevent="submitNewGuardrail"
              />
              <Input
                v-model="newGuardrailVal"
                :placeholder="t('workspace.bbGuardrailValPlaceholder')"
                class="h-7 text-xs bg-zinc-950 border-zinc-800 flex-1"
                @keydown.enter.prevent="submitNewGuardrail"
              />
              <Button
                size="sm"
                class="h-7 px-2.5 text-xs shrink-0"
                :disabled="savingGuardrails || !newGuardrailKey.trim() || !newGuardrailVal.trim()"
                @click="submitNewGuardrail"
              >
                {{ t('common.add') }}
              </Button>
            </div>

            <div v-if="blackboard.guardrails.length === 0 && !addingGuardrail" class="text-zinc-500 py-1">
              {{ t('workspace.bbNoGuardrails') }}
            </div>
            <div v-else class="divide-y divide-zinc-800/60">
              <div
                v-for="g in blackboard.guardrails"
                :key="g.id"
                class="py-1.5 first:pt-0 last:pb-0"
              >
                <div v-if="editingGuardrailId === g.id" class="flex items-center gap-1.5">
                  <Input
                    v-model="editGuardrailKey"
                    class="h-7 w-28 text-xs font-mono bg-zinc-950 border-amber-500/50 shrink-0"
                    @keydown.enter.prevent="saveEditGuardrail(g.id)"
                  />
                  <Input
                    v-model="editGuardrailVal"
                    class="h-7 text-xs bg-zinc-950 border-amber-500/50 flex-1"
                    @keydown.enter.prevent="saveEditGuardrail(g.id)"
                  />
                  <button
                    type="button"
                    class="p-1 rounded text-emerald-400 hover:bg-zinc-800"
                    @click="saveEditGuardrail(g.id)"
                  >
                    <Check class="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    class="p-1 rounded text-zinc-400 hover:bg-zinc-800"
                    @click="editingGuardrailId = null"
                  >
                    <X class="w-3.5 h-3.5" />
                  </button>
                </div>

                <div v-else class="group flex items-start justify-between gap-2">
                  <div class="min-w-0 flex items-baseline gap-2 flex-1">
                    <span class="font-mono text-[11px] text-amber-300 shrink-0">{{ g.key }}</span>
                    <span class="text-zinc-200 leading-snug break-words">{{ g.value }}</span>
                  </div>
                  <div class="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity shrink-0">
                    <button
                      type="button"
                      class="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800"
                      @click="startEditGuardrail(g)"
                    >
                      <Pencil class="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      class="p-1 rounded text-zinc-500 hover:text-red-400 hover:bg-zinc-800"
                      @click="removeGuardrail(g)"
                    >
                      <Trash2 class="w-3 h-3" />
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <!-- Section 2: Shared Ledger (Co-written Markdown with Direct Checklist Toggle) -->
          <section class="flex-1 flex flex-col space-y-2.5 min-h-[220px]">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1.5">
                <FileText class="w-3.5 h-3.5 text-amber-400" />
                <span class="font-semibold text-zinc-100">{{ t('workspace.bbLedgerTitle') }}</span>
                <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
                  {{ t('workspace.bbCoWriteBadge') }}
                </span>
              </div>

              <div class="flex items-center gap-1.5">
                <div class="inline-flex rounded-md border border-zinc-800 bg-zinc-900 p-0.5">
                  <button
                    type="button"
                    class="px-2 py-0.5 rounded text-[11px] transition-colors"
                    :class="
                      ledgerMode === 'read'
                        ? 'bg-zinc-800 text-amber-300 font-medium'
                        : 'text-zinc-400 hover:text-zinc-200'
                    "
                    @click="ledgerMode = 'read'"
                  >
                    {{ t('workspace.bbReadMode') }}
                  </button>
                  <button
                    type="button"
                    class="px-2 py-0.5 rounded text-[11px] transition-colors"
                    :class="
                      ledgerMode === 'edit'
                        ? 'bg-zinc-800 text-amber-300 font-medium'
                        : 'text-zinc-400 hover:text-zinc-200'
                    "
                    @click="enterEditLedger"
                  >
                    {{ t('workspace.bbEditMode') }}
                  </button>
                </div>

                <Button
                  v-if="ledgerMode === 'edit'"
                  size="sm"
                  class="h-6 px-2.5 text-[11px] gap-1"
                  :disabled="savingLedger"
                  @click="saveLedger"
                >
                  <Save class="w-3 h-3" />
                  <span>{{ savingLedger ? t('common.saving') : t('common.save') }}</span>
                </Button>
              </div>
            </div>

            <div
              v-if="ledgerMode === 'read'"
              class="flex-1 rounded-md border border-zinc-800/80 bg-zinc-900/25 p-3.5 overflow-y-auto"
            >
              <div
                v-if="!blackboard.content?.trim()"
                class="h-full min-h-[140px] flex flex-col items-center justify-center gap-2 text-zinc-500"
              >
                <span>{{ t('workspace.bbEmptyLedger') }}</span>
                <Button variant="outline" size="sm" class="h-7 text-xs" @click="enterEditLedger">
                  {{ t('workspace.bbEditMode') }}
                </Button>
              </div>
              <ChatMarkdown
                v-else
                :content="blackboard.content"
                :interactive-checkboxes="true"
                @toggle-checkbox="onToggleLedgerCheckbox"
              />
            </div>

            <Textarea
              v-else
              v-model="ledgerDraft"
              rows="13"
              :placeholder="t('workspace.blackboardPlaceholder')"
              class="flex-1 font-mono text-xs bg-zinc-900/70 border-zinc-800 min-h-[250px]"
              @keydown.meta.s.prevent="saveLedger"
              @keydown.ctrl.s.prevent="saveLedger"
              @keydown.meta.enter.prevent="saveLedger"
              @keydown.ctrl.enter.prevent="saveLedger"
            />
          </section>
        </div>

        <!-- RIGHT COLUMN (5 cols): Pending Decisions + Action Board (Tasks) + Cross-Station Deliverables -->
        <div class="md:col-span-5 flex flex-col min-h-0 overflow-y-auto p-4 space-y-4 bg-zinc-950/60">
          <!-- Section 1: Pending Human Decisions -->
          <section class="space-y-2">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1.5">
                <AlertTriangle
                  class="w-3.5 h-3.5"
                  :class="openDecisions.length > 0 ? 'text-amber-400' : 'text-zinc-500'"
                />
                <span class="font-semibold text-zinc-100">{{ t('workspace.bbDecisionsTitle') }}</span>
                <span
                  v-if="openDecisions.length > 0"
                  class="px-1.5 py-0.5 rounded font-mono text-[10px] bg-amber-500/20 border border-amber-500/40 text-amber-200"
                >
                  {{ openDecisions.length }}
                </span>
              </div>
              <div class="flex items-center gap-1">
                <button
                  v-if="resolvedDecisions.length > 0"
                  type="button"
                  class="px-1.5 py-0.5 rounded text-[11px] text-zinc-500 hover:text-zinc-300"
                  @click="showResolvedDecisions = !showResolvedDecisions"
                >
                  {{ t('workspace.bbResolvedCount', { count: resolvedDecisions.length }) }}
                </button>
                <Button
                  variant="outline"
                  size="sm"
                  class="h-6 px-2 text-[11px] gap-1 border-zinc-800 bg-zinc-900 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300"
                  @click="addingDecision = !addingDecision"
                >
                  <Plus class="w-3 h-3 text-amber-400" />
                  <span>{{ t('common.add') }}</span>
                </Button>
              </div>
            </div>

            <div v-if="addingDecision" class="rounded-md border border-zinc-800 bg-zinc-900/60 p-2.5 space-y-1.5">
              <Input
                v-model="newDecisionQuestion"
                :placeholder="t('workspace.bbDecisionQuestionPlaceholder')"
                class="h-7 text-xs bg-zinc-950 border-zinc-800"
                @keydown.enter.prevent="submitNewDecision"
              />
              <div class="flex items-center gap-1.5">
                <Input
                  v-model="newDecisionContext"
                  :placeholder="t('workspace.bbDecisionContextPlaceholder')"
                  class="h-7 text-xs bg-zinc-950 border-zinc-800 flex-1"
                  @keydown.enter.prevent="submitNewDecision"
                />
                <Button
                  size="sm"
                  class="h-7 px-2.5 text-xs shrink-0"
                  :disabled="!newDecisionQuestion.trim()"
                  @click="submitNewDecision"
                >
                  {{ t('common.add') }}
                </Button>
              </div>
            </div>

            <div v-if="openDecisions.length === 0 && !addingDecision" class="text-zinc-500 py-0.5">
              {{ t('workspace.bbNoOpenDecisions') }}
            </div>

            <div
              v-for="dec in openDecisions"
              :key="dec.id"
              class="rounded-md border border-amber-500/40 bg-amber-500/5 p-2.5 space-y-2"
            >
              <div class="flex items-center justify-between gap-2 text-[11px]">
                <span class="font-mono text-amber-300">{{ dec.raised_by_name || dec.raised_by_slug }}</span>
                <span class="font-mono text-[10px] text-zinc-500">{{ formatTimeShort(dec.created_at) }}</span>
              </div>
              <div class="font-medium text-zinc-100 leading-snug">{{ dec.question }}</div>
              <div v-if="dec.context" class="text-[11px] text-zinc-400 font-mono whitespace-pre-wrap">
                {{ dec.context }}
              </div>

              <div v-if="dec.options?.length" class="flex flex-wrap gap-1">
                <button
                  v-for="opt in dec.options"
                  :key="opt"
                  type="button"
                  class="px-2 py-0.5 rounded border text-[11px] transition-colors"
                  :class="
                    ensureDecisionDraft(dec.id).resolution === opt
                      ? 'border-amber-500/60 bg-amber-500/20 text-amber-200'
                      : 'border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-amber-500/40'
                  "
                  @click="ensureDecisionDraft(dec.id).resolution = opt"
                >
                  {{ opt }}
                </button>
              </div>

              <div class="space-y-1.5 pt-0.5">
                <Input
                  v-model="ensureDecisionDraft(dec.id).resolution"
                  :placeholder="t('workspace.bbRulingPlaceholder')"
                  class="h-7 text-xs bg-zinc-950 border-zinc-800"
                  @keydown.enter.prevent="resolveDecision(dec)"
                />
                <div class="flex items-center gap-1.5">
                  <Input
                    v-model="ensureDecisionDraft(dec.id).guardrailKey"
                    :placeholder="t('workspace.bbPromoteGuardrailPlaceholder')"
                    class="h-7 text-[11px] font-mono bg-zinc-950 border-zinc-800 flex-1"
                  />
                  <Button
                    size="sm"
                    class="h-7 px-2.5 text-xs gap-1 shrink-0"
                    :disabled="resolvingId === dec.id || !ensureDecisionDraft(dec.id).resolution.trim()"
                    @click="resolveDecision(dec)"
                  >
                    <Check class="w-3 h-3" />
                    <span>{{ t('workspace.bbResolveBtn') }}</span>
                  </Button>
                </div>
              </div>
            </div>

            <div v-if="showResolvedDecisions && resolvedDecisions.length > 0" class="space-y-1.5 pt-1">
              <div
                v-for="rd in resolvedDecisions.slice(0, 5)"
                :key="rd.id"
                class="rounded border border-zinc-800/80 bg-zinc-900/40 px-2.5 py-1.5 text-[11px] space-y-0.5"
              >
                <div class="text-zinc-400 line-through">{{ rd.question }}</div>
                <div class="text-emerald-400 font-mono">
                  {{ rd.resolution }} ({{ rd.resolved_by }})
                </div>
              </div>
            </div>
          </section>

          <!-- Section 2: Action Board (Merged Workspace Tasks) -->
          <section class="space-y-2 pt-2 border-t border-zinc-800/80">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1.5">
                <LayoutGrid class="w-3.5 h-3.5 text-amber-400" />
                <span class="font-semibold text-zinc-100">{{ t('workspace.bbActionBoardTitle') }}</span>
                <span
                  v-if="tasks.length > 0"
                  class="px-1.5 py-0.5 rounded font-mono text-[10px] bg-zinc-900 border border-zinc-800 text-amber-300"
                >
                  {{ openTaskCount }}/{{ tasks.length }}
                </span>
              </div>
            </div>

            <form class="flex items-center gap-1.5" @submit.prevent="createTask">
              <Input
                v-model="newTaskTitle"
                :placeholder="t('workspace.newTaskPlaceholder')"
                class="h-7 text-xs bg-zinc-900/80 border-zinc-800 flex-1"
              />
              <select
                v-model="newTaskAssignee"
                class="h-7 w-28 rounded-md border border-zinc-800 bg-zinc-900 px-1.5 text-[11px] text-zinc-200 shrink-0"
              >
                <option value="">{{ t('workspace.unassigned') }}</option>
                <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.display_name || a.slug }}</option>
              </select>
              <Button
                type="submit"
                size="sm"
                class="h-7 px-2.5 text-xs shrink-0"
                :disabled="creatingTask || !newTaskTitle.trim()"
              >
                {{ t('common.add') }}
              </Button>
            </form>

            <div v-if="tasks.length === 0" class="text-zinc-500 py-2">
              {{ t('workspace.noTasks') }}
            </div>
            <div v-else class="space-y-1.5 max-h-52 overflow-y-auto pr-0.5">
              <div
                v-for="tk in tasks"
                :key="tk.id"
                class="rounded-md border border-zinc-800 bg-zinc-900/45 p-2 space-y-1.5"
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
                    :title="t('workspace.deleteTaskTitle')"
                    class="p-0.5 rounded text-zinc-500 hover:text-red-400 shrink-0"
                    @click="removeTask(tk.id)"
                  >
                    <Trash2 class="w-3 h-3" />
                  </button>
                </div>

                <div class="flex items-center justify-between gap-1.5">
                  <span class="text-[11px] font-mono text-zinc-400 truncate">
                    {{
                      tk.assignee_agent_id
                        ? `@${agents.find((a) => a.id === tk.assignee_agent_id)?.display_name || agents.find((a) => a.id === tk.assignee_agent_id)?.slug || '-'}`
                        : t('workspace.unassigned')
                    }}
                  </span>
                  <div class="flex items-center gap-1 shrink-0">
                    <select
                      :value="tk.status"
                      class="h-6 rounded border border-zinc-800 bg-zinc-950 px-1 text-[11px] text-zinc-300"
                      @change="setTaskStatus(tk.id, ($event.target as HTMLSelectElement).value)"
                    >
                      <option value="todo">{{ t('workspace.statusTodo') }}</option>
                      <option value="in_progress">{{ t('workspace.statusInProgress') }}</option>
                      <option value="review">{{ t('workspace.statusReview') }}</option>
                      <option value="done">{{ t('workspace.statusDone') }}</option>
                    </select>
                    <Button
                      variant="outline"
                      size="sm"
                      class="h-6 px-2 text-[11px] gap-1 border-zinc-800 hover:border-amber-500/40 hover:text-amber-300"
                      @click="dispatchTask(tk.id)"
                    >
                      <Play class="w-2.5 h-2.5 text-amber-400" />
                      <span>{{ t('workspace.dispatchTask') }}</span>
                    </Button>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <!-- Section 3: Cross-Station Deliverables Index -->
          <section class="space-y-2 pt-2 border-t border-zinc-800/80">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1.5">
                <FolderOpen class="w-3.5 h-3.5 text-amber-400" />
                <span class="font-semibold text-zinc-100">{{ t('workspace.bbDeliverablesTitle') }}</span>
                <span
                  v-if="blackboard.deliverables.length > 0"
                  class="px-1.5 py-0.5 rounded font-mono text-[10px] bg-zinc-900 border border-zinc-800 text-zinc-300"
                >
                  {{ blackboard.deliverables.length }}
                </span>
              </div>
              <Button
                v-if="agents.length > 0"
                variant="outline"
                size="sm"
                class="h-6 px-2 text-[11px] gap-1 border-zinc-800 bg-zinc-900 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300"
                @click="addingDeliverable = !addingDeliverable"
              >
                <Plus class="w-3 h-3 text-amber-400" />
                <span>{{ t('workspace.bbRegisterDeliverable') }}</span>
              </Button>
            </div>

            <div v-if="addingDeliverable" class="rounded-md border border-zinc-800 bg-zinc-900/60 p-2.5 space-y-1.5">
              <div class="flex items-center gap-1.5">
                <select
                  v-model="newDelivAgentId"
                  class="h-7 w-32 rounded-md border border-zinc-800 bg-zinc-950 px-1.5 text-[11px] text-zinc-200 shrink-0"
                >
                  <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.display_name || a.slug }}</option>
                </select>
                <Input
                  v-model="newDelivTitle"
                  :placeholder="t('workspace.bbDeliverableTitlePlaceholder')"
                  class="h-7 text-xs bg-zinc-950 border-zinc-800 flex-1"
                />
              </div>
              <div class="flex items-center gap-1.5">
                <Input
                  v-model="newDelivPath"
                  :placeholder="t('workspace.bbDeliverablePathPlaceholder')"
                  class="h-7 text-xs font-mono bg-zinc-950 border-zinc-800 flex-1"
                  @keydown.enter.prevent="submitDeliverable"
                />
                <Button
                  size="sm"
                  class="h-7 px-2.5 text-xs shrink-0"
                  :disabled="savingDeliverable || !newDelivPath.trim() || !newDelivAgentId"
                  @click="submitDeliverable"
                >
                  {{ t('common.save') }}
                </Button>
              </div>
            </div>

            <div v-if="blackboard.deliverables.length === 0 && !addingDeliverable" class="text-zinc-500 py-1">
              {{ t('workspace.bbNoDeliverables') }}
            </div>
            <div v-else class="space-y-1.5">
              <div
                v-for="item in blackboard.deliverables"
                :key="item.id"
                class="rounded-md border border-zinc-800 bg-zinc-900/45 p-2 space-y-1.5"
              >
                <div class="flex items-center justify-between gap-2">
                  <div class="flex items-center gap-1.5 min-w-0">
                    <ProviderGlyph
                      :provider-id="agents.find((a) => a.id === item.agent_id)?.provider_id || 'codex'"
                      class="w-3.5 h-3.5 shrink-0"
                    />
                    <span class="font-medium text-zinc-100 truncate">{{ item.title }}</span>
                  </div>
                  <div class="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      class="h-6 px-2 rounded border border-zinc-800 bg-zinc-950 hover:border-amber-500/40 text-[11px] text-zinc-300 hover:text-amber-300 inline-flex items-center gap-1"
                      @click="togglePreviewDeliverable(item)"
                    >
                      <Eye class="w-3 h-3" />
                      <span>{{ t('workspace.bbPreviewDeliverable') }}</span>
                    </button>
                    <button
                      type="button"
                      class="h-6 px-2 rounded border border-zinc-800 bg-zinc-950 hover:border-amber-500/40 text-[11px] text-zinc-300 hover:text-amber-300 inline-flex items-center gap-1"
                      @click="emit('locate-deliverable', item)"
                    >
                      <FolderOpen class="w-3 h-3" />
                      <span>{{ t('workspace.filesTab') }}</span>
                    </button>
                    <button
                      type="button"
                      class="p-1 rounded text-zinc-500 hover:text-red-400"
                      @click="removeDeliverable(item.id)"
                    >
                      <Trash2 class="w-3 h-3" />
                    </button>
                  </div>
                </div>
                <div class="flex items-center justify-between gap-2 text-[11px] font-mono text-zinc-400">
                  <span class="text-amber-300/90 shrink-0">@{{ item.agent_name || item.agent_slug }}</span>
                  <span class="truncate">{{ item.path }}</span>
                </div>

                <!-- Inline Cross-Station File Preview -->
                <div
                  v-if="previewDeliverable?.id === item.id"
                  class="mt-1.5 rounded border border-zinc-800 bg-zinc-950 p-2 max-h-48 overflow-auto font-mono text-[11px] text-zinc-200 whitespace-pre-wrap"
                >
                  <span v-if="loadingPreview" class="text-zinc-500">{{ t('workspace.readingFiles') }}</span>
                  <span v-else-if="previewBinary" class="text-zinc-500">
                    {{ t('workspace.binaryFileNotice', { size: '' }) }}
                  </span>
                  <template v-else>{{ previewText }}</template>
                </div>
              </div>
            </div>
          </section>
        </div>
      </div>
    </DialogContent>
  </Dialog>
</template>
