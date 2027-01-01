<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  AlertTriangle,
  History,
  Pencil,
  Plus,
  Shield,
  Trash2,
  X,
} from 'lucide-vue-next'
import { api, extractApiError } from '@/services/api'
import type { BlackboardFullState, BlackboardRuleItem } from '@/components/BlackboardCommandDialog.vue'
import type { WorkspaceAgentItem } from '@/components/hex3d/HexWorkspace3D.vue'
import { Switch } from '@/components/ui/switch'
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'

const props = defineProps<{
  open: boolean
  workspaceId: string
  loading?: boolean
  blackboard: BlackboardFullState
  agents: WorkspaceAgentItem[]
}>()

const emit = defineEmits<{
  (e: 'update:open', value: boolean): void
  (e: 'blackboard-changed', next: BlackboardFullState): void
}>()

const { t } = useI18n()

const errorMsg = ref('')
const saving = ref(false)
const historyOpen = ref(false)
const rollingBackVersion = ref<number | null>(null)

//新增与行内编辑表单状态
const addingRule = ref(false)
const editingRuleId = ref<string | null>(null)
const draftTitle = ref('')
const draftContent = ref('')
const draftRequireApproval = ref(false)
const draftAgentIds = ref<string[]>([])
const titleInputRef = ref<HTMLInputElement | null>(null)

const rulesList = computed<BlackboardRuleItem[]>(() => props.blackboard.rules || [])

const agentMap = computed(() => {
  const m = new Map<string, WorkspaceAgentItem>()
  for (const ag of props.agents) m.set(ag.id, ag)
  return m
})

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return
    errorMsg.value = ''
    historyOpen.value = false
    editingRuleId.value = null
    addingRule.value = rulesList.value.length === 0
    if (addingRule.value) {
      resetDraft()
      nextTick(() => titleInputRef.value?.focus())
    }
  },
)

function resetDraft() {
  draftTitle.value = ''
  draftContent.value = ''
  draftRequireApproval.value = false
  draftAgentIds.value = []
}

function openAddForm() {
  editingRuleId.value = null
  resetDraft()
  addingRule.value = true
  nextTick(() => titleInputRef.value?.focus())
}

function startEditRule(rule: BlackboardRuleItem) {
  addingRule.value = false
  editingRuleId.value = rule.id
  draftTitle.value = rule.title
  draftContent.value = rule.content
  draftRequireApproval.value = Boolean(rule.require_approval)
  draftAgentIds.value = [...(rule.agent_ids || [])]
}

function cancelForm() {
  addingRule.value = false
  editingRuleId.value = null
  resetDraft()
}

function toggleDraftAgent(agentId: string) {
  const idx = draftAgentIds.value.indexOf(agentId)
  if (idx >= 0) {
    draftAgentIds.value.splice(idx, 1)
  } else {
    draftAgentIds.value.push(agentId)
  }
}

async function persistRules(nextRules: BlackboardRuleItem[], summary: string) {
  if (saving.value) return
  saving.value = true
  errorMsg.value = ''
  try {
    const { data } = await api.put(`/workspaces/${props.workspaceId}/blackboard`, {
      rules: nextRules.map((r) => ({
        id: r.id,
        title: r.title,
        content: r.content,
        enabled: r.enabled,
        require_approval: r.require_approval,
        agent_ids: r.agent_ids,
      })),
      summary,
    })
    emit('blackboard-changed', data)
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('workspace.saveBlackboardFailed'))
  } finally {
    saving.value = false
  }
}

async function submitDraft() {
  const cleanTitle = draftTitle.value.trim()
  const cleanContent = draftContent.value.trim()
  if (!cleanTitle || !cleanContent || saving.value) return

  if (editingRuleId.value) {
    const targetId = editingRuleId.value
    const next = rulesList.value.map((r) =>
      r.id === targetId
        ? {
            ...r,
            title: cleanTitle,
            content: cleanContent,
            require_approval: draftRequireApproval.value,
            agent_ids: [...draftAgentIds.value],
          }
        : r,
    )
    await persistRules(next, `Updated rule '${cleanTitle}'`)
    editingRuleId.value = null
  } else {
    const next: BlackboardRuleItem[] = [
      ...rulesList.value,
      {
        id: `rule-${Date.now()}`,
        title: cleanTitle,
        content: cleanContent,
        enabled: true,
        require_approval: draftRequireApproval.value,
        agent_ids: [...draftAgentIds.value],
      },
    ]
    await persistRules(next, `Added rule '${cleanTitle}'`)
    addingRule.value = false
  }
  resetDraft()
}

async function toggleRuleEnabled(rule: BlackboardRuleItem, enabledVal: boolean) {
  const next = rulesList.value.map((r) =>
    r.id === rule.id ? { ...r, enabled: enabledVal } : r,
  )
  await persistRules(next, `${enabledVal ? 'Enabled' : 'Disabled'} rule '${rule.title}'`)
}

async function removeRule(rule: BlackboardRuleItem) {
  const next = rulesList.value.filter((r) => r.id !== rule.id)
  await persistRules(next, `Removed rule '${rule.title}'`)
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
    historyOpen.value = false
  } catch (err: unknown) {
    errorMsg.value = extractApiError(err, t('common.requestFailed'))
  } finally {
    rollingBackVersion.value = null
  }
}

function formatScopeNames(agentIds: string[] | undefined): string[] {
  if (!agentIds || agentIds.length === 0) return []
  return agentIds
    .map((id) => agentMap.value.get(id))
    .filter((ag): ag is WorkspaceAgentItem => Boolean(ag))
    .map((ag) => `@${ag.display_name || ag.slug}`)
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
      class="sm:max-w-[540px] w-[calc(100vw-28px)] max-h-[82vh] p-0 gap-0 rounded-[5px] overflow-hidden bg-[#0b0b0d] border border-zinc-800/85 shadow-[0_24px_64px_rgba(0,0,0,0.86)] focus:outline-none focus-visible:outline-none focus-visible:ring-0 flex flex-col text-xs"
    >
      <div class="h-px w-full bg-gradient-to-r from-amber-400/75 via-amber-500/20 to-transparent shrink-0" />

      <!--顶栏-->
      <div class="h-[46px] px-4 border-b border-zinc-800/80 bg-[#0e0e11] flex items-center justify-between gap-3 shrink-0">
        <div class="flex items-center gap-2 min-w-0">
          <Shield class="w-4 h-4 text-amber-400 shrink-0" />
          <DialogTitle class="text-[13px] leading-none font-semibold text-zinc-100">
            {{ t('workspace.officeRulesTitle') }}
          </DialogTitle>
        </div>

        <div class="flex items-center gap-1.5 shrink-0">
          <button
            v-if="blackboard.history.length > 0"
            type="button"
            :aria-label="t('workspace.bbHistoryTitle')"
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
            v-if="!addingRule"
            type="button"
            class="h-7 px-2.5 rounded-[4px] bg-amber-500 hover:bg-amber-400 text-zinc-950 font-semibold text-xs leading-none inline-flex items-center gap-1 transition-colors cursor-pointer focus:outline-none"
            @click="openAddForm"
          >
            <Plus class="w-3.5 h-3.5" />
            <span>{{ t('workspace.ruleAddBtn') }}</span>
          </button>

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

      <!--错误条-->
      <div
        v-if="errorMsg"
        class="px-4 py-1.5 border-b border-red-500/35 bg-red-950/30 text-red-300 text-[11px] flex items-center justify-between gap-2 shrink-0"
      >
        <span>{{ errorMsg }}</span>
        <button type="button" class="text-red-300 hover:text-red-100 cursor-pointer" @click="errorMsg = ''">
          <X class="w-3.5 h-3.5" />
        </button>
      </div>

      <!--历史版本恢复条-->
      <div
        v-if="historyOpen"
        class="px-4 py-2 border-b border-zinc-800/75 bg-zinc-900/50 max-h-36 overflow-y-auto divide-y divide-zinc-800/50 shrink-0"
      >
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
            class="h-6 px-2 rounded-[3px] border border-zinc-800 hover:border-amber-500/40 text-[11px] text-zinc-300 hover:text-amber-300 transition-colors cursor-pointer shrink-0"
            :disabled="rollingBackVersion !== null"
            @click="rollbackToVersion(h.version)"
          >
            {{ t('workspace.bbRollbackBtn') }}
          </button>
        </div>
      </div>

      <!--规则列表与新增/编辑表单-->
      <div class="flex-1 min-h-0 overflow-y-auto divide-y divide-zinc-800/70">
        <!--顶部新增规则表单-->
        <div v-if="addingRule" class="p-4 bg-zinc-900/45 space-y-2.5">
          <input
            ref="titleInputRef"
            v-model="draftTitle"
            type="text"
            :placeholder="t('workspace.ruleTitlePlaceholder')"
            class="w-full h-8 px-2.5 rounded-[4px] border border-zinc-800 bg-zinc-950 focus:border-amber-500/55 text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
          />
          <textarea
            v-model="draftContent"
            rows="2"
            :placeholder="t('workspace.ruleContentPlaceholder')"
            class="w-full px-2.5 py-2 rounded-[4px] border border-zinc-800 bg-zinc-950 focus:border-amber-500/55 text-xs leading-relaxed text-zinc-100 placeholder:text-zinc-500 focus:outline-none resize-none"
            @keydown.meta.enter.prevent="submitDraft"
            @keydown.ctrl.enter.prevent="submitDraft"
          />

          <div class="flex items-center justify-between gap-2 flex-wrap pt-0.5">
            <div class="flex items-center gap-1.5 flex-wrap">
              <button
                type="button"
                class="h-6 px-2 rounded-[3px] border text-[11px] leading-none inline-flex items-center gap-1 transition-colors cursor-pointer"
                :class="
                  draftRequireApproval
                    ? 'border-amber-500/50 bg-amber-500/15 text-amber-200'
                    : 'border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
                "
                @click="draftRequireApproval = !draftRequireApproval"
              >
                <AlertTriangle class="w-3 h-3" :class="draftRequireApproval ? 'text-amber-400' : 'text-zinc-500'" />
                <span>{{ t('workspace.ruleRequireApprovalToggle') }}</span>
              </button>

              <button
                v-if="agents.length > 0"
                type="button"
                class="h-6 px-2 rounded-[3px] border text-[11px] leading-none transition-colors cursor-pointer"
                :class="
                  draftAgentIds.length === 0
                    ? 'border-zinc-700 bg-zinc-800 text-zinc-100'
                    : 'border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
                "
                @click="draftAgentIds = []"
              >
                {{ t('workspace.ruleScopeAllSeated') }}
              </button>

              <button
                v-for="ag in agents"
                :key="ag.id"
                type="button"
                class="h-6 px-2 rounded-[3px] border text-[11px] leading-none transition-colors cursor-pointer"
                :class="
                  draftAgentIds.includes(ag.id)
                    ? 'border-amber-500/50 bg-amber-500/15 text-amber-200'
                    : 'border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
                "
                @click="toggleDraftAgent(ag.id)"
              >
                @{{ ag.display_name || ag.slug }}
              </button>
            </div>

            <div class="flex items-center gap-1.5 ml-auto">
              <button
                type="button"
                class="h-7 px-2.5 rounded-[4px] border border-zinc-800 bg-zinc-900 text-xs text-zinc-300 hover:text-zinc-100 cursor-pointer"
                @click="cancelForm"
              >
                {{ t('common.cancel') }}
              </button>
              <button
                type="button"
                class="h-7 px-3 rounded-[4px] bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-xs cursor-pointer"
                :disabled="saving || !draftTitle.trim() || !draftContent.trim()"
                @click="submitDraft"
              >
                {{ saving ? t('common.saving') : t('common.save') }}
              </button>
            </div>
          </div>
        </div>

        <!--加载骨架屏-->
        <div
          v-if="loading && rulesList.length === 0 && !addingRule"
          aria-busy="true"
          class="divide-y divide-zinc-800/70"
        >
          <div
            v-for="rk in 4"
            :key="`rule-skel-${rk}`"
            class="px-4 py-3.5 flex items-start justify-between gap-3"
            :class="rk === 4 ? 'h-[88px]' : 'h-[69px]'"
          >
            <div class="min-w-0 flex-1 space-y-1.5">
              <div class="flex items-center gap-2">
                <Skeleton class="h-4 w-28" />
                <Skeleton class="h-4 w-16" />
              </div>
              <Skeleton class="h-3.5 w-11/12" />
              <Skeleton v-if="rk === 4" class="h-3.5 w-3/4" />
            </div>
            <Skeleton class="h-5 w-9 rounded-full shrink-0 mt-0.5" />
          </div>
        </div>

        <!--空状态-->
        <div
          v-else-if="rulesList.length === 0 && !addingRule"
          class="py-12 px-4 flex flex-col items-center justify-center gap-2.5 text-zinc-500"
        >
          <span>{{ t('workspace.ruleEmptyHint') }}</span>
          <button
            type="button"
            class="h-7 px-3 rounded-[4px] border border-zinc-800 bg-zinc-900 hover:border-amber-500/45 text-xs text-zinc-200 hover:text-amber-300 transition-colors cursor-pointer"
            @click="openAddForm"
          >
            {{ t('workspace.ruleAddBtn') }}
          </button>
        </div>

        <!--规则条目列表-->
        <div v-for="rule in rulesList" :key="rule.id" class="px-4 py-3.5 transition-colors hover:bg-zinc-900/35">
          <!--行内编辑态-->
          <div v-if="editingRuleId === rule.id" class="space-y-2.5">
            <input
              v-model="draftTitle"
              type="text"
              :placeholder="t('workspace.ruleTitlePlaceholder')"
              class="w-full h-8 px-2.5 rounded-[4px] border border-amber-500/45 bg-zinc-950 text-xs text-zinc-100 focus:outline-none"
            />
            <textarea
              v-model="draftContent"
              rows="2"
              :placeholder="t('workspace.ruleContentPlaceholder')"
              class="w-full px-2.5 py-2 rounded-[4px] border border-amber-500/45 bg-zinc-950 text-xs leading-relaxed text-zinc-100 focus:outline-none resize-none"
              @keydown.meta.enter.prevent="submitDraft"
              @keydown.ctrl.enter.prevent="submitDraft"
            />
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div class="flex items-center gap-1.5 flex-wrap">
                <button
                  type="button"
                  class="h-6 px-2 rounded-[3px] border text-[11px] leading-none inline-flex items-center gap-1 cursor-pointer"
                  :class="
                    draftRequireApproval
                      ? 'border-amber-500/50 bg-amber-500/15 text-amber-200'
                      : 'border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
                  "
                  @click="draftRequireApproval = !draftRequireApproval"
                >
                  <AlertTriangle class="w-3 h-3" :class="draftRequireApproval ? 'text-amber-400' : 'text-zinc-500'" />
                  <span>{{ t('workspace.ruleRequireApprovalToggle') }}</span>
                </button>

                <button
                  v-if="agents.length > 0"
                  type="button"
                  class="h-6 px-2 rounded-[3px] border text-[11px] leading-none cursor-pointer"
                  :class="
                    draftAgentIds.length === 0
                      ? 'border-zinc-700 bg-zinc-800 text-zinc-100'
                      : 'border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
                  "
                  @click="draftAgentIds = []"
                >
                  {{ t('workspace.ruleScopeAllSeated') }}
                </button>

                <button
                  v-for="ag in agents"
                  :key="ag.id"
                  type="button"
                  class="h-6 px-2 rounded-[3px] border text-[11px] leading-none cursor-pointer"
                  :class="
                    draftAgentIds.includes(ag.id)
                      ? 'border-amber-500/50 bg-amber-500/15 text-amber-200'
                      : 'border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
                  "
                  @click="toggleDraftAgent(ag.id)"
                >
                  @{{ ag.display_name || ag.slug }}
                </button>
              </div>

              <div class="flex items-center gap-1.5 ml-auto">
                <button
                  type="button"
                  class="h-7 px-2.5 rounded-[4px] border border-zinc-800 bg-zinc-900 text-xs text-zinc-300 hover:text-zinc-100 cursor-pointer"
                  @click="cancelForm"
                >
                  {{ t('common.cancel') }}
                </button>
                <button
                  type="button"
                  class="h-7 px-3 rounded-[4px] bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-xs cursor-pointer"
                  :disabled="saving || !draftTitle.trim() || !draftContent.trim()"
                  @click="submitDraft"
                >
                  {{ saving ? t('common.saving') : t('common.save') }}
                </button>
              </div>
            </div>
          </div>

          <!--常规展示态-->
          <div v-else class="group/rule flex items-start justify-between gap-3">
            <div class="min-w-0 flex-1 space-y-1">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span
                  class="text-[13px] font-medium"
                  :class="rule.enabled ? 'text-zinc-100' : 'text-zinc-500 line-through'"
                >
                  {{ rule.title }}
                </span>

                <span
                  v-if="rule.require_approval"
                  class="px-1.5 py-0.5 rounded-[3px] border border-amber-500/35 bg-amber-500/10 text-[10px] leading-none text-amber-300 inline-flex items-center gap-1"
                >
                  <AlertTriangle class="w-2.5 h-2.5" />
                  <span>{{ t('workspace.ruleBlockBadge') }}</span>
                </span>

                <template v-if="formatScopeNames(rule.agent_ids).length > 0">
                  <span
                    v-for="agName in formatScopeNames(rule.agent_ids)"
                    :key="agName"
                    class="px-1.5 py-0.5 rounded-[3px] border border-zinc-800 bg-zinc-900 text-[10px] font-mono leading-none text-zinc-300"
                  >
                    {{ agName }}
                  </span>
                </template>
                <span v-else class="text-[11px] text-zinc-500">
                  {{ t('workspace.ruleScopeAllSeated') }}
                </span>
              </div>

              <div
                class="text-xs leading-relaxed whitespace-pre-line break-words"
                :class="rule.enabled ? 'text-zinc-300' : 'text-zinc-600'"
              >
                {{ rule.content }}
              </div>
            </div>

            <div class="flex items-center gap-1.5 shrink-0 pt-0.5">
              <button
                type="button"
                :aria-label="t('workspace.bbRenameItemTitle')"
                class="p-1 rounded text-zinc-500 hover:text-zinc-200 hover:bg-zinc-800 opacity-0 group-hover/rule:opacity-100 transition-opacity cursor-pointer"
                @click="startEditRule(rule)"
              >
                <Pencil class="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                :aria-label="t('common.delete')"
                class="p-1 rounded text-zinc-500 hover:text-red-400 hover:bg-zinc-800 opacity-0 group-hover/rule:opacity-100 transition-opacity cursor-pointer"
                @click="removeRule(rule)"
              >
                <Trash2 class="w-3.5 h-3.5" />
              </button>
              <Switch
                :model-value="rule.enabled"
                @update:model-value="toggleRuleEnabled(rule, Boolean($event))"
              />
            </div>
          </div>
        </div>
      </div>
    </DialogContent>
  </Dialog>
</template>
