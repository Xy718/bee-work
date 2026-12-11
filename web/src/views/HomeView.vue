<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  ArrowRight,
  Crosshair,
  Hexagon,
  Layers,
  LayoutList,
  Maximize2,
  Plus,
  Trash2,
} from 'lucide-vue-next'
import { api } from '@/services/api'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import { generateSafeSuffix, isValidDnsLabel, toDnsSlug } from '@/lib/slug'
import HiveShaft3D, {
  type HiveAgentSummary,
  type HiveWorkspaceFloor,
} from '@/components/hex3d/HiveShaft3D.vue'
import { floorCode, floorDepthMeters } from '@/composables/useHiveLayout'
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

interface WorkspaceSummary extends HiveWorkspaceFloor {
  created_at?: string | null
  agents: HiveAgentSummary[]
}

interface TemplateItem {
  id: string
  slug: string
  name: string
  description: string
  category: string
}

const { t } = useI18n()
const router = useRouter()
const workspaces = ref<WorkspaceSummary[]>([])
const templates = ref<TemplateItem[]>([])
const selectedWorkspaceId = ref<string | null>(null)
const viewMode = ref<'3d' | 'list'>('3d')
const cameraMode = ref<'overview' | 'floor'>('overview')
const hiveRef = ref<InstanceType<typeof HiveShaft3D> | null>(null)

const createOpen = ref(false)
const newName = ref('')
const newSlugBase = ref('')
const newSlugSuffix = ref(generateSafeSuffix(6))
const newSlugManual = ref(false)
const newDesc = ref('')
const selectedTemplate = ref('')
const errorMsg = ref('')
const confirmDeleteId = ref<string | null>(null)

const selectedIndex = computed(() => {
  if (!selectedWorkspaceId.value) return -1
  return workspaces.value.findIndex((w) => w.id === selectedWorkspaceId.value)
})

const selectedWorkspace = computed(() => {
  if (selectedIndex.value < 0) return null
  return workspaces.value[selectedIndex.value] ?? null
})

const totalStations = computed(() =>
  workspaces.value.reduce((sum, ws) => sum + (ws.agents?.length ?? 0), 0),
)

const nextFloorCode = computed(() => floorCode(workspaces.value.length))

async function loadData() {
  const [wsResp, tplResp] = await Promise.all([
    api.get('/workspaces'),
    api.get('/workspace-templates').catch(() => ({ data: { items: [] } })),
  ])
  const rawItems: WorkspaceSummary[] = wsResp.data.items || []
  rawItems.sort((a, b) => {
    const ta = a.created_at ? Date.parse(a.created_at) : 0
    const tb = b.created_at ? Date.parse(b.created_at) : 0
    return ta - tb
  })
  workspaces.value = rawItems
  templates.value = tplResp.data.items || []

  if (rawItems.length === 0) {
    selectedWorkspaceId.value = null
  } else if (!selectedWorkspaceId.value || !rawItems.some((w) => w.id === selectedWorkspaceId.value)) {
    selectedWorkspaceId.value = rawItems[0].id
  }
}

function selectAndFocusFloor(workspaceId: string, index: number) {
  selectedWorkspaceId.value = workspaceId
  confirmDeleteId.value = null
  cameraMode.value = 'floor'
  hiveRef.value?.focusFloor(index)
}

function onSelectFloorFrom3D(workspaceId: string) {
  const idx = workspaces.value.findIndex((w) => w.id === workspaceId)
  if (idx >= 0) {
    selectAndFocusFloor(workspaceId, idx)
  }
}

function switchToOverview() {
  cameraMode.value = 'overview'
  hiveRef.value?.focusOverview()
}

function enterWorkspace(workspaceId: string) {
  router.push(`/workspaces/${workspaceId}`)
}

const newSlugValid = computed(() => isValidDnsLabel(newSlugBase.value))
const fullNewWorkspaceSlug = computed(() =>
  newSlugBase.value ? `${newSlugBase.value}-${newSlugSuffix.value}` : '',
)

watch(newName, (val) => {
  if (!newSlugManual.value) {
    newSlugBase.value = toDnsSlug(val, 24)
  }
})

watch(createOpen, (open) => {
  if (open) {
    newName.value = ''
    newSlugBase.value = ''
    newSlugSuffix.value = generateSafeSuffix(6)
    newSlugManual.value = false
    newDesc.value = ''
    errorMsg.value = ''
  }
})

async function createWorkspace() {
  errorMsg.value = ''
  const slug =
    fullNewWorkspaceSlug.value ||
    `${toDnsSlug(newName.value, 24) || 'sector'}-${newSlugSuffix.value}`
  try {
    let createdId = ''
    if (selectedTemplate.value) {
      const { data } = await api.post('/workspaces/from-template', {
        template_slug: selectedTemplate.value,
        name: newName.value,
        slug,
      })
      createdId = data.id
    } else {
      const { data } = await api.post('/workspaces', {
        name: newName.value,
        slug,
        description: newDesc.value,
      })
      createdId = data.id
    }
    createOpen.value = false
    selectedTemplate.value = ''
    await router.push(`/workspaces/${createdId}`)
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    errorMsg.value = msg || '创建失败'
  }
}

async function removeWorkspace(id: string) {
  await api.delete(`/workspaces/${id}`)
  confirmDeleteId.value = null
  await loadData()
}

function agentStateDotClass(agent: HiveAgentSummary): string {
  if (agent.device_online === false || agent.runtime_state === 'offline') {
    return 'bg-zinc-600'
  }
  if (
    agent.runtime_state === 'thinking' ||
    agent.runtime_state === 'tool_running' ||
    agent.runtime_state === 'replying'
  ) {
    return 'bg-amber-400 animate-pulse'
  }
  if (agent.runtime_state === 'error') {
    return 'bg-red-500'
  }
  return 'bg-emerald-500'
}

function onKeyDown(e: KeyboardEvent) {
  if (createOpen.value) return
  const tag = (e.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
  if (workspaces.value.length === 0) return

  if (e.key === 'ArrowDown') {
    e.preventDefault()
    const nextIdx = Math.min(selectedIndex.value + 1, workspaces.value.length - 1)
    const target = workspaces.value[nextIdx]
    if (target) selectAndFocusFloor(target.id, nextIdx)
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    const prevIdx = Math.max(selectedIndex.value - 1, 0)
    const target = workspaces.value[prevIdx]
    if (target) selectAndFocusFloor(target.id, prevIdx)
  } else if (e.key === 'Enter' && selectedWorkspace.value) {
    e.preventDefault()
    enterWorkspace(selectedWorkspace.value.id)
  }
}

onMounted(() => {
  loadData()
  window.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <div class="h-[calc(100vh-3rem)] w-full bg-[#0a0a0b] text-zinc-100 flex overflow-hidden relative">
    <!-- Left Vertical Elevator Spine -->
    <aside
      class="w-60 shrink-0 border-r border-zinc-800/80 bg-zinc-950/95 flex flex-col z-20"
    >
      <!-- Compact Header -->
      <div class="h-11 px-3.5 border-b border-zinc-800/80 flex items-center justify-between">
        <div class="flex items-center gap-2">
          <span class="text-xs font-semibold tracking-wide text-zinc-100">地下蜂巢</span>
          <span class="text-[11px] font-mono text-zinc-500">
            {{ workspaces.length }}层 / {{ totalStations }}工位
          </span>
        </div>

        <div class="flex items-center gap-1">
          <button
            type="button"
            title="全景纵剖"
            class="p-1.5 rounded transition-colors"
            :class="
              viewMode === '3d' && cameraMode === 'overview'
                ? 'bg-amber-500/15 text-amber-400'
                : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900'
            "
            @click="
              viewMode = '3d';
              switchToOverview()
            "
          >
            <Maximize2 class="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            :title="viewMode === '3d' ? '列表视图' : '3D 竖井'"
            class="p-1.5 rounded transition-colors"
            :class="
              viewMode === 'list'
                ? 'bg-amber-500/15 text-amber-400'
                : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900'
            "
            @click="viewMode = viewMode === '3d' ? 'list' : '3d'"
          >
            <LayoutList v-if="viewMode === '3d'" class="w-3.5 h-3.5" />
            <Layers v-else class="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <!-- Floor Directory -->
      <div class="flex-1 overflow-y-auto px-2.5 py-3">
        <!-- Surface Datum -->
        <button
          type="button"
          class="w-full text-left px-2.5 py-1.5 mb-2 rounded-md border border-zinc-800/80 bg-zinc-900/40 hover:bg-zinc-900 hover:border-zinc-700 transition-colors flex items-center justify-between text-xs"
          @click="
            viewMode = '3d';
            switchToOverview()
          "
        >
          <span class="text-zinc-300">地表井口</span>
          <span class="text-[10px] font-mono text-zinc-500">00M</span>
        </button>

        <!-- Vertical Shaft Line -->
        <div class="relative pl-3 border-l border-zinc-800 ml-2.5 space-y-1.5 py-0.5">
          <div
            v-for="(ws, idx) in workspaces"
            :key="ws.id"
            class="relative group"
          >
            <span
              class="absolute -left-[15px] top-1/2 -translate-y-1/2 w-2 h-2 rounded-full transition-colors"
              :class="
                selectedWorkspaceId === ws.id
                  ? 'bg-amber-400 ring-4 ring-amber-500/15'
                  : 'bg-zinc-800 group-hover:bg-zinc-600'
              "
            />

            <div
              role="button"
              tabindex="0"
              class="w-full text-left px-2.5 py-2 rounded-md border transition-colors flex items-center justify-between gap-2"
              :class="
                selectedWorkspaceId === ws.id
                  ? 'border-amber-500/50 bg-amber-500/10 text-zinc-100'
                  : 'border-zinc-800/70 bg-zinc-900/40 text-zinc-300 hover:border-zinc-700 hover:bg-zinc-900'
              "
              @click="selectAndFocusFloor(ws.id, idx)"
              @dblclick="enterWorkspace(ws.id)"
            >
              <div class="flex items-center gap-2 min-w-0">
                <span
                  class="text-[11px] font-mono font-semibold w-6 shrink-0"
                  :class="selectedWorkspaceId === ws.id ? 'text-amber-400' : 'text-zinc-500'"
                >
                  {{ floorCode(idx) }}
                </span>
                <span class="text-xs font-medium truncate">{{ ws.name }}</span>
              </div>

              <div class="flex items-center gap-1.5 shrink-0">
                <span class="text-[10px] font-mono text-zinc-500">{{ ws.agents.length }}</span>
                <button
                  type="button"
                  title="进入"
                  class="p-1 rounded text-zinc-400 hover:text-amber-400 hover:bg-zinc-800 transition-colors"
                  @click.stop="enterWorkspace(ws.id)"
                >
                  <ArrowRight class="w-3 h-3" />
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Footer Action -->
      <div class="p-2.5 border-t border-zinc-800/80">
        <Button
          size="sm"
          class="w-full h-8 text-xs gap-1.5"
          @click="createOpen = true"
        >
          <Plus class="w-3.5 h-3.5" />
          新建楼层 ({{ nextFloorCode }})
        </Button>
      </div>
    </aside>

    <!-- Center Stage -->
    <section class="flex-1 relative overflow-hidden">
      <template v-if="viewMode === '3d'">
        <HiveShaft3D
          ref="hiveRef"
          :workspaces="workspaces"
          :selected-workspace-id="selectedWorkspaceId"
          :safe-inset-right="selectedWorkspace ? 300 : 0"
          @select-floor="onSelectFloorFrom3D"
          @enter-floor="enterWorkspace"
          @create-floor="createOpen = true"
        />

        <!-- Minimal Empty State -->
        <div
          v-if="workspaces.length === 0"
          class="absolute inset-0 z-10 flex items-center justify-center pointer-events-none"
        >
          <div
            class="pointer-events-auto rounded-lg border border-zinc-800 bg-zinc-950/90 backdrop-blur p-6 text-center space-y-3"
          >
            <Hexagon class="w-8 h-8 text-amber-500 mx-auto stroke-[1.5]" />
            <div class="text-sm font-medium text-zinc-200">暂无地下工作层</div>
            <Button size="sm" class="h-8 text-xs gap-1.5" @click="createOpen = true">
              <Plus class="w-3.5 h-3.5" />
              新建 B1 楼层
            </Button>
          </div>
        </div>

        <!-- Compact Right Inspector Card -->
        <div
          v-if="selectedWorkspace"
          class="w-72 absolute top-3 right-3 z-20 rounded-lg border border-zinc-800 bg-zinc-950/90 backdrop-blur-md shadow-2xl p-3.5 space-y-3"
        >
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="text-[11px] font-mono font-semibold px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400 border border-amber-500/30">
                  {{ floorCode(selectedIndex) }}
                </span>
                <span class="text-[11px] font-mono text-zinc-500">
                  -{{ floorDepthMeters(selectedIndex) }}m
                </span>
              </div>
              <h2 class="text-sm font-semibold text-zinc-100 truncate mt-1.5">
                {{ selectedWorkspace.name }}
              </h2>
              <div class="text-[11px] font-mono text-zinc-500 truncate">
                {{ selectedWorkspace.slug }}
              </div>
            </div>

            <button
              type="button"
              title="聚焦该层"
              class="p-1.5 rounded border border-zinc-800 bg-zinc-900 hover:border-zinc-700 text-zinc-400 hover:text-amber-400 transition-colors shrink-0"
              @click="selectAndFocusFloor(selectedWorkspace.id, selectedIndex)"
            >
              <Crosshair class="w-3.5 h-3.5" />
            </button>
          </div>

          <p v-if="selectedWorkspace.description" class="text-xs text-zinc-400 line-clamp-2">
            {{ selectedWorkspace.description }}
          </p>

          <!-- Compact Agent List -->
          <div class="space-y-1.5 pt-1 border-t border-zinc-800/80">
            <div class="flex items-center justify-between text-[11px] text-zinc-500">
              <span>工位</span>
              <span class="font-mono">{{ selectedWorkspace.agents.length }}</span>
            </div>

            <div
              v-if="selectedWorkspace.agents.length === 0"
              class="text-xs text-zinc-500 py-1"
            >
              暂无工位
            </div>

            <div v-else class="max-h-40 overflow-y-auto space-y-1">
              <div
                v-for="ag in selectedWorkspace.agents"
                :key="ag.id"
                class="flex items-center justify-between gap-2 px-2 py-1.5 rounded bg-zinc-900/80 border border-zinc-800/80 text-xs"
              >
                <div class="flex items-center gap-2 min-w-0">
                  <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="agentStateDotClass(ag)" />
                  <span class="text-zinc-200 truncate">
                    {{ ag.display_name || ag.slug }}
                  </span>
                </div>
                <span class="inline-flex items-center gap-1.5 text-[10px] font-mono text-zinc-400 shrink-0">
                  <ProviderGlyph :provider-id="ag.provider_id" class="w-3.5 h-3.5 shrink-0" />
                  <span>{{ ag.external_session_id ? `${ag.provider_id} #${ag.external_session_id.slice(0, 6)}` : ag.provider_id }}</span>
                </span>
              </div>
            </div>
          </div>

          <!-- Actions -->
          <div class="pt-2 border-t border-zinc-800/80 flex items-center justify-between gap-2">
            <template v-if="confirmDeleteId === selectedWorkspace.id">
              <div class="flex items-center gap-1">
                <Button
                  variant="destructive"
                  size="sm"
                  class="h-7 px-2 text-xs"
                  @click="removeWorkspace(selectedWorkspace.id)"
                >
                  确认
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  class="h-7 px-2 text-xs text-zinc-400"
                  @click="confirmDeleteId = null"
                >
                  取消
                </Button>
              </div>
            </template>
            <button
              v-else
              type="button"
              title="删除楼层"
              class="p-1.5 rounded text-zinc-500 hover:text-red-400 hover:bg-red-950/30 transition-colors"
              @click="confirmDeleteId = selectedWorkspace.id"
            >
              <Trash2 class="w-3.5 h-3.5" />
            </button>

            <Button
              size="sm"
              class="h-7 px-3 text-xs gap-1.5"
              @click="enterWorkspace(selectedWorkspace.id)"
            >
              进入 {{ floorCode(selectedIndex) }}
              <ArrowRight class="w-3.5 h-3.5" />
            </Button>
          </div>
        </div>
      </template>

      <!-- Planar Directory Mode -->
      <div v-else class="h-full overflow-y-auto p-6">
        <div class="max-w-4xl mx-auto space-y-2.5">
          <div
            v-for="(ws, idx) in workspaces"
            :key="ws.id"
            class="rounded-lg border border-zinc-800 bg-zinc-900/60 px-4 py-3 flex items-center justify-between gap-4 hover:border-zinc-700 transition-colors"
          >
            <div class="flex items-center gap-3.5 min-w-0">
              <div
                class="w-12 py-1.5 rounded bg-amber-500/10 border border-amber-500/25 text-center shrink-0"
              >
                <div class="text-xs font-mono font-bold text-amber-400">{{ floorCode(idx) }}</div>
                <div class="text-[10px] font-mono text-zinc-500">-{{ floorDepthMeters(idx) }}m</div>
              </div>

              <div class="min-w-0 space-y-1">
                <div class="flex items-center gap-2">
                  <span class="text-sm font-medium text-zinc-100 truncate">{{ ws.name }}</span>
                  <span class="text-xs font-mono text-zinc-500">{{ ws.slug }}</span>
                </div>
                <div v-if="ws.agents.length" class="flex flex-wrap gap-1.5">
                  <span
                    v-for="a in ws.agents"
                    :key="a.id"
                    class="text-[11px] px-1.5 py-0.5 rounded bg-zinc-800/80 text-zinc-300 border border-zinc-700/60"
                  >
                    {{ a.display_name }}
                  </span>
                </div>
              </div>
            </div>

            <div class="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                title="删除"
                class="p-2 rounded text-zinc-500 hover:text-red-400 hover:bg-red-950/30 transition-colors"
                @click="removeWorkspace(ws.id)"
              >
                <Trash2 class="w-4 h-4" />
              </button>
              <Button
                size="sm"
                class="h-8 text-xs gap-1.5"
                @click="enterWorkspace(ws.id)"
              >
                进入
                <ArrowRight class="w-3.5 h-3.5" />
              </Button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- Create Floor Dialog -->
    <Dialog v-model:open="createOpen">
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>新建楼层 ({{ nextFloorCode }})</DialogTitle>
        </DialogHeader>
        <div class="space-y-3.5 py-1">
          <div class="space-y-1.5">
            <Label class="text-xs">名称</Label>
            <Input v-model="newName" placeholder="核心研发室" />
          </div>
          <div class="space-y-1.5">
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                <Label class="text-xs">标识 (Slug)</Label>
                <span
                  v-if="newSlugBase && !newSlugManual"
                  class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
                >
                  自动生成
                </span>
              </div>
              <button
                v-if="newSlugManual"
                type="button"
                class="text-[11px] text-amber-400 hover:text-amber-300"
                @click="
                  newSlugManual = false;
                  newSlugBase = toDnsSlug(newName, 24)
                "
              >
                恢复自动生成
              </button>
            </div>
            <div class="flex items-center">
              <Input
                v-model="newSlugBase"
                placeholder="he-xin-yan-fa-shi"
                class="font-mono text-xs rounded-r-none flex-1"
                :class="newSlugBase && !newSlugValid ? 'border-destructive' : ''"
                @input="newSlugManual = true"
              />
              <span class="h-9 px-2.5 flex items-center rounded-r-md border border-l-0 border-zinc-800 bg-zinc-900 font-mono text-xs text-zinc-400 select-none whitespace-nowrap shrink-0">
                -{{ newSlugSuffix }}
              </span>
            </div>
            <p v-if="newSlugBase && !newSlugValid" class="text-[11px] text-destructive">
              仅允许小写字母、数字和连字符 (-)，且需以字母或数字开头结尾
            </p>
          </div>
          <div v-if="templates.length" class="space-y-1.5">
            <Label class="text-xs">模板</Label>
            <div class="grid gap-1.5">
              <button
                type="button"
                class="text-left px-3 py-2 rounded-md border text-xs transition-colors"
                :class="
                  selectedTemplate === ''
                    ? 'border-amber-500/60 bg-amber-500/10 text-amber-300'
                    : 'border-zinc-800 hover:bg-zinc-900 text-zinc-300'
                "
                @click="selectedTemplate = ''"
              >
                空白楼层
              </button>
              <button
                v-for="tpl in templates"
                :key="tpl.id"
                type="button"
                class="text-left px-3 py-2 rounded-md border text-xs transition-colors"
                :class="
                  selectedTemplate === tpl.slug
                    ? 'border-amber-500/60 bg-amber-500/10 text-amber-200'
                    : 'border-zinc-800 hover:bg-zinc-900 text-zinc-300'
                "
                @click="selectedTemplate = tpl.slug"
              >
                <div class="font-medium">{{ tpl.name }}</div>
              </button>
            </div>
          </div>
          <div v-if="!selectedTemplate" class="space-y-1.5">
            <Label class="text-xs">备注（可选）</Label>
            <Input v-model="newDesc" placeholder="楼层职责简述" />
          </div>
          <p v-if="errorMsg" class="text-xs text-destructive">{{ errorMsg }}</p>
        </div>
        <DialogFooter>
          <Button size="sm" :disabled="!newName.trim() || !newSlugValid" @click="createWorkspace">
            {{ t('common.create') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
