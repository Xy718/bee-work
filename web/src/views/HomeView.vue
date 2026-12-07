<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  ArrowDownUp,
  ArrowRight,
  Boxes,
  Crosshair,
  Layers,
  LayoutGrid,
  Maximize2,
  Plus,
  Sparkles,
  Trash2,
} from 'lucide-vue-next'
import { api } from '@/services/api'
import HiveShaft3D, {
  type HiveAgentSummary,
  type HiveWorkspaceFloor,
} from '@/components/hex3d/HiveShaft3D.vue'
import { floorCode, floorDepthMeters } from '@/composables/useHiveLayout'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Dialog,
  DialogContent,
  DialogDescription,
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
const newSlug = ref('')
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

const maxDepthMeters = computed(() =>
  workspaces.value.length > 0 ? floorDepthMeters(workspaces.value.length - 1) : 0,
)

const nextFloorLabel = computed(() => {
  const idx = workspaces.value.length
  return `${floorCode(idx)} (-${floorDepthMeters(idx)}M)`
})

async function loadData() {
  const [wsResp, tplResp] = await Promise.all([
    api.get('/workspaces'),
    api.get('/workspace-templates').catch(() => ({ data: { items: [] } })),
  ])
  const rawItems: WorkspaceSummary[] = wsResp.data.items || []
  // Sort chronologically so B1 is the uppermost underground floor and newly created floors stack deeper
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

function autoSlug() {
  if (!newSlug.value && newName.value) {
    newSlug.value =
      newName.value
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-|-$/g, '') || `sector-${Date.now().toString(36)}`
  }
}

async function createWorkspace() {
  errorMsg.value = ''
  autoSlug()
  try {
    let createdId = ''
    if (selectedTemplate.value) {
      const { data } = await api.post('/workspaces/from-template', {
        template_slug: selectedTemplate.value,
        name: newName.value,
        slug: newSlug.value,
      })
      createdId = data.id
    } else {
      const { data } = await api.post('/workspaces', {
        name: newName.value,
        slug: newSlug.value,
        description: newDesc.value,
      })
      createdId = data.id
    }
    createOpen.value = false
    newName.value = ''
    newSlug.value = ''
    newDesc.value = ''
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
    return 'bg-slate-500'
  }
  if (
    agent.runtime_state === 'thinking' ||
    agent.runtime_state === 'tool_running' ||
    agent.runtime_state === 'replying'
  ) {
    return 'bg-sky-400 animate-pulse'
  }
  if (agent.runtime_state === 'error') {
    return 'bg-red-500'
  }
  return 'bg-emerald-400'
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
  <div class="h-[calc(100vh-3.5rem)] w-full bg-[#040814] text-slate-100 flex overflow-hidden relative">
    <!-- Left Vertical Shaft Elevator Rail -->
    <aside
      class="w-72 shrink-0 border-r border-sky-500/20 bg-slate-950/92 backdrop-blur-md flex flex-col z-20"
    >
      <!-- Hive Facility Header -->
      <div class="p-4 border-b border-sky-500/15 space-y-2.5">
        <div class="flex items-center justify-between">
          <span class="inline-flex items-center gap-1.5 text-[10px] font-mono tracking-widest uppercase text-red-400">
            <span class="w-2 h-2 rounded-full bg-red-500 animate-pulse" />
            RED QUEEN MATRIX
          </span>
          <span class="text-[10px] font-mono text-sky-400/80">SHAFT 01</span>
        </div>

        <div>
          <h1 class="text-base font-semibold tracking-wide text-slate-50 flex items-center gap-2">
            THE HIVE
            <span class="text-xs font-normal text-sky-300/80">// 地下蜂巢</span>
          </h1>
          <p class="text-xs text-slate-400 mt-0.5">
            {{ workspaces.length }} 层扇区 / {{ totalStations }} 工位 / 深 -{{ maxDepthMeters }}M
          </p>
        </div>

        <!-- View & Camera Controls -->
        <div class="grid grid-cols-2 gap-1.5 pt-1">
          <button
            type="button"
            class="flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-medium border transition-colors"
            :class="
              viewMode === '3d' && cameraMode === 'overview'
                ? 'border-sky-400/60 bg-sky-500/15 text-sky-200'
                : 'border-slate-800 bg-slate-900/70 text-slate-300 hover:border-sky-500/40 hover:text-sky-200'
            "
            @click="
              viewMode = '3d';
              switchToOverview()
            "
          >
            <Maximize2 class="w-3.5 h-3.5" />
            全景纵剖
          </button>

          <button
            type="button"
            class="flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-medium border transition-colors"
            :class="
              viewMode === 'list'
                ? 'border-sky-400/60 bg-sky-500/15 text-sky-200'
                : 'border-slate-800 bg-slate-900/70 text-slate-300 hover:border-sky-500/40 hover:text-sky-200'
            "
            @click="viewMode = viewMode === '3d' ? 'list' : '3d'"
          >
            <LayoutGrid v-if="viewMode === '3d'" class="w-3.5 h-3.5" />
            <Layers v-else class="w-3.5 h-3.5" />
            {{ viewMode === '3d' ? '平面目录' : '3D 竖井' }}
          </button>
        </div>
      </div>

      <!-- Vertical Elevator Floor Spine -->
      <div class="flex-1 overflow-y-auto px-3 py-3 space-y-1.5">
        <!-- Surface Datum Node -->
        <button
          type="button"
          class="w-full text-left px-3 py-2 rounded-lg border border-dashed border-sky-500/25 bg-slate-900/40 hover:bg-sky-950/30 transition-colors flex items-center justify-between group"
          @click="
            viewMode = '3d';
            switchToOverview()
          "
        >
          <div class="flex items-center gap-2.5">
            <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30">
              S0
            </span>
            <div>
              <div class="text-xs font-medium text-sky-200">地表封锁井口</div>
              <div class="text-[10px] font-mono text-slate-400">ELEVATION 00M // 全景俯瞰</div>
            </div>
          </div>
        </button>

        <!-- Vertical Shaft Floors (B1 .. BN) -->
        <div class="relative pl-3 border-l-2 border-sky-500/25 ml-3 space-y-2 py-1">
          <div
            v-for="(ws, idx) in workspaces"
            :key="ws.id"
            class="relative group"
          >
            <!-- Spine connector dot -->
            <span
              class="absolute -left-[17px] top-4 w-2.5 h-2.5 rounded-full border-2 transition-colors"
              :class="
                selectedWorkspaceId === ws.id
                  ? 'bg-red-500 border-red-300 shadow-[0_0_8px_rgba(239,68,68,0.85)]'
                  : 'bg-slate-900 border-sky-500/50 group-hover:border-sky-300'
              "
            />

            <div
              role="button"
              tabindex="0"
              class="w-full text-left p-2.5 rounded-lg border transition-all cursor-pointer"
              :class="
                selectedWorkspaceId === ws.id
                  ? 'border-red-500/65 bg-gradient-to-r from-red-950/45 via-slate-900/90 to-sky-950/35 shadow-[0_0_18px_rgba(239,68,68,0.14)]'
                  : 'border-slate-800/90 bg-slate-900/55 hover:border-sky-500/40 hover:bg-slate-900/90'
              "
              @click="selectAndFocusFloor(ws.id, idx)"
              @dblclick="enterWorkspace(ws.id)"
            >
              <div class="flex items-center justify-between gap-1.5">
                <div class="flex items-center gap-1.5 min-w-0">
                  <span
                    class="text-[11px] font-mono font-bold px-1.5 py-0.5 rounded shrink-0"
                    :class="
                      selectedWorkspaceId === ws.id
                        ? 'bg-red-500/25 text-red-300 border border-red-500/40'
                        : 'bg-sky-500/15 text-sky-300 border border-sky-500/25'
                    "
                  >
                    {{ floorCode(idx) }}
                  </span>
                  <span class="text-[10px] font-mono text-slate-400 shrink-0">
                    -{{ floorDepthMeters(idx) }}M
                  </span>
                </div>

                <span class="text-[10px] font-mono text-slate-400 shrink-0">
                  {{ ws.agents.length }} 工位
                </span>
              </div>

              <div class="mt-1.5 flex items-center justify-between gap-2">
                <div class="min-w-0">
                  <div class="text-xs font-medium text-slate-100 truncate">{{ ws.name }}</div>
                  <div class="text-[10px] font-mono text-slate-400 truncate">{{ ws.slug }}</div>
                </div>

                <button
                  type="button"
                  title="进入该层办公室"
                  class="shrink-0 p-1 rounded bg-sky-500/15 text-sky-300 hover:bg-sky-500/30 border border-sky-500/30 transition-colors"
                  @click.stop="enterWorkspace(ws.id)"
                >
                  <ArrowRight class="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>

          <!-- Bottom Excavation Slot -->
          <div class="relative pt-1">
            <span
              class="absolute -left-[16px] top-4 w-2 h-2 rounded-full bg-sky-500/40 border border-sky-400/60"
            />
            <button
              type="button"
              class="w-full text-left px-3 py-2 rounded-lg border border-dashed border-sky-500/35 bg-sky-950/20 hover:bg-sky-950/45 text-sky-300 transition-colors flex items-center gap-2 text-xs"
              @click="createOpen = true"
            >
              <Plus class="w-3.5 h-3.5 shrink-0" />
              <span class="truncate">掘进新层 {{ nextFloorLabel }}</span>
            </button>
          </div>
        </div>
      </div>

      <!-- Bottom Action & Keyboard Hint -->
      <div class="p-3 border-t border-sky-500/15 space-y-2 bg-slate-950/95">
        <Button
          size="sm"
          class="w-full gap-1.5 bg-sky-600 hover:bg-sky-500 text-white"
          @click="createOpen = true"
        >
          <Plus class="w-4 h-4" />
          新建地下蜂巢层
        </Button>
        <div class="flex items-center justify-center gap-1.5 text-[10px] font-mono text-slate-400">
          <ArrowDownUp class="w-3 h-3 text-sky-400" />
          方向键上下切层 / 回车进入扇区
        </div>
      </div>
    </aside>

    <!-- Main Center Stage -->
    <section class="flex-1 relative overflow-hidden">
      <!-- 3D Vertical Underground Hive View -->
      <template v-if="viewMode === '3d'">
        <HiveShaft3D
          ref="hiveRef"
          :workspaces="workspaces"
          :selected-workspace-id="selectedWorkspaceId"
          @select-floor="onSelectFloorFrom3D"
          @enter-floor="enterWorkspace"
          @create-floor="createOpen = true"
        />

        <!-- Top-left Holographic Facility Telemetry -->
        <div
          class="pointer-events-none absolute top-4 left-4 z-10 rounded-lg border border-sky-500/25 bg-slate-950/75 backdrop-blur px-3.5 py-2 space-y-0.5"
        >
          <div class="text-[10px] font-mono tracking-widest text-sky-400 uppercase">
            BEE-WORK SUBTERRANEAN ARCHITECTURE
          </div>
          <div class="text-xs font-mono text-slate-300">
            CONTAINMENT: ACTIVE // SECTORS: {{ workspaces.length }} // MAX DEPTH: -{{ maxDepthMeters }}M
          </div>
        </div>

        <!-- Empty State Overlay -->
        <div
          v-if="workspaces.length === 0"
          class="absolute inset-0 z-10 flex items-center justify-center pointer-events-none"
        >
          <div
            class="pointer-events-auto rounded-xl border border-sky-500/35 bg-slate-950/90 backdrop-blur-md p-8 text-center max-w-sm space-y-4 shadow-2xl"
          >
            <Boxes class="w-10 h-10 text-sky-400 mx-auto" />
            <div class="space-y-1">
              <div class="text-base font-semibold text-slate-100">地下蜂巢竖井尚无扇区</div>
              <div class="text-xs text-slate-400">
                在主电梯井道下方掘进第一层赛博办公室 (B1 -120M)。
              </div>
            </div>
            <Button
              size="sm"
              class="gap-1.5 bg-sky-600 hover:bg-sky-500 text-white"
              @click="createOpen = true"
            >
              <Plus class="w-4 h-4" />
              掘进首层办公室 (B1)
            </Button>
          </div>
        </div>

        <!-- Right Floating Selected Sector Tactical HUD -->
        <div
          v-if="selectedWorkspace"
          class="w-80 absolute top-4 right-4 z-20 rounded-xl border border-sky-500/30 bg-slate-950/88 backdrop-blur-md shadow-2xl p-4 space-y-4"
        >
          <div class="flex items-start justify-between gap-2 border-b border-sky-500/15 pb-3">
            <div class="space-y-1 min-w-0">
              <div class="flex items-center gap-2">
                <span
                  class="text-[11px] font-mono font-bold px-2 py-0.5 rounded bg-red-500/20 text-red-300 border border-red-500/40"
                >
                  SECTOR {{ floorCode(selectedIndex) }}
                </span>
                <span class="text-[11px] font-mono text-sky-300">
                  DEPTH -{{ floorDepthMeters(selectedIndex) }}M
                </span>
              </div>
              <h2 class="text-base font-semibold text-slate-50 truncate">
                {{ selectedWorkspace.name }}
              </h2>
              <div class="text-xs font-mono text-slate-400 truncate">
                {{ selectedWorkspace.slug }}
              </div>
            </div>

            <button
              type="button"
              title="镜头聚焦该层"
              class="p-1.5 rounded-md border border-slate-800 bg-slate-900 hover:border-sky-500/50 text-sky-300 transition-colors shrink-0"
              @click="selectAndFocusFloor(selectedWorkspace.id, selectedIndex)"
            >
              <Crosshair class="w-4 h-4" />
            </button>
          </div>

          <p class="text-xs text-slate-300 leading-relaxed line-clamp-3">
            {{ selectedWorkspace.description || '地下蜂巢独立隔离工作扇区，支持多智能体协同作业。' }}
          </p>

          <!-- Stationed AI Agents List -->
          <div class="space-y-2">
            <div class="flex items-center justify-between text-[11px] font-mono text-slate-400">
              <span>驻扎 AI 工位</span>
              <span>{{ selectedWorkspace.agents.length }} UNITS</span>
            </div>

            <div
              v-if="selectedWorkspace.agents.length === 0"
              class="rounded-lg border border-dashed border-slate-800 bg-slate-900/50 p-3 text-xs text-slate-400"
            >
              当前扇区暂无驻扎 AI 员工，进入办公室后可在六边形网格部署。
            </div>

            <div v-else class="max-h-44 overflow-y-auto space-y-1.5 pr-0.5">
              <div
                v-for="ag in selectedWorkspace.agents"
                :key="ag.id"
                class="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-md bg-slate-900/80 border border-slate-800 text-xs"
              >
                <div class="flex items-center gap-2 min-w-0">
                  <span class="w-2 h-2 rounded-full shrink-0" :class="agentStateDotClass(ag)" />
                  <span class="text-slate-100 truncate font-medium">{{ ag.display_name }}</span>
                </div>
                <span class="text-[10px] font-mono text-sky-300/85 shrink-0">
                  {{ ag.provider_id }}
                </span>
              </div>
            </div>
          </div>

          <!-- Sector Actions -->
          <div class="pt-2 border-t border-sky-500/15 flex items-center justify-between gap-2">
            <template v-if="confirmDeleteId === selectedWorkspace.id">
              <div class="flex items-center gap-1.5">
                <Button
                  variant="destructive"
                  size="sm"
                  class="h-8 px-2.5 text-xs"
                  @click="removeWorkspace(selectedWorkspace.id)"
                >
                  确认销毁
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  class="h-8 px-2 text-xs text-slate-300 hover:text-white"
                  @click="confirmDeleteId = null"
                >
                  取消
                </Button>
              </div>
            </template>
            <button
              v-else
              type="button"
              title="销毁该扇区"
              class="p-2 rounded-md text-slate-400 hover:text-red-400 hover:bg-red-950/40 transition-colors"
              @click="confirmDeleteId = selectedWorkspace.id"
            >
              <Trash2 class="w-4 h-4" />
            </button>

            <Button
              size="sm"
              class="gap-1.5 bg-red-600 hover:bg-red-500 text-white shadow-lg shadow-red-950/50"
              @click="enterWorkspace(selectedWorkspace.id)"
            >
              进入 {{ floorCode(selectedIndex) }} 办公室
              <ArrowRight class="w-4 h-4" />
            </Button>
          </div>
        </div>
      </template>

      <!-- Fallback Planar Cross-Section Directory Mode -->
      <div v-else class="h-full overflow-y-auto p-6">
        <div class="max-w-5xl mx-auto space-y-4">
          <div class="flex items-center justify-between">
            <div>
              <h2 class="text-lg font-semibold text-slate-100">地下蜂巢扇区平面目录</h2>
              <p class="text-xs text-slate-400">按地下纵深顺序列出所有隔离办公室扇区</p>
            </div>
            <Button
              size="sm"
              variant="outline"
              class="border-sky-500/40 bg-slate-900 text-sky-200 hover:bg-sky-950"
              @click="viewMode = '3d'"
            >
              返回 3D 蜂巢竖井
            </Button>
          </div>

          <div class="space-y-3">
            <div
              v-for="(ws, idx) in workspaces"
              :key="ws.id"
              class="rounded-xl border border-sky-500/20 bg-slate-900/75 p-4 flex flex-col md:flex-row md:items-center justify-between gap-4 hover:border-sky-400/45 transition-colors"
            >
              <div class="flex items-start gap-4">
                <div
                  class="px-3 py-2 rounded-lg bg-red-500/15 border border-red-500/35 text-center shrink-0 min-w-[72px]"
                >
                  <div class="text-sm font-mono font-bold text-red-300">{{ floorCode(idx) }}</div>
                  <div class="text-[10px] font-mono text-slate-400">-{{ floorDepthMeters(idx) }}M</div>
                </div>

                <div class="space-y-1.5">
                  <div class="flex items-center gap-2">
                    <span class="text-base font-semibold text-slate-100">{{ ws.name }}</span>
                    <span class="text-xs font-mono text-slate-400">({{ ws.slug }})</span>
                  </div>
                  <p class="text-xs text-slate-400">
                    {{ ws.description || '人机协同地下工作扇区' }}
                  </p>
                  <div class="flex flex-wrap gap-1.5 pt-0.5">
                    <Badge
                      v-for="a in ws.agents"
                      :key="a.id"
                      variant="outline"
                      class="text-xs border-sky-500/30 text-sky-200 bg-sky-950/40"
                    >
                      {{ a.display_name }} ({{ a.provider_id }})
                    </Badge>
                  </div>
                </div>
              </div>

              <div class="flex items-center gap-2 shrink-0 self-end md:self-center">
                <Button
                  variant="ghost"
                  size="sm"
                  class="text-red-400 hover:text-red-300 hover:bg-red-950/40"
                  @click="removeWorkspace(ws.id)"
                >
                  <Trash2 class="w-4 h-4" />
                </Button>
                <Button
                  size="sm"
                  class="gap-1.5 bg-sky-600 hover:bg-sky-500 text-white"
                  @click="enterWorkspace(ws.id)"
                >
                  进入 {{ floorCode(idx) }} 办公室
                  <ArrowRight class="w-4 h-4" />
                </Button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- Excavate New Hive Floor Dialog -->
    <Dialog v-model:open="createOpen">
      <DialogContent>
        <DialogHeader>
          <DialogTitle>掘进新地下蜂巢层 {{ nextFloorLabel }}</DialogTitle>
          <DialogDescription>
            新办公室将挂载于主升降井道底部，可从空白扇区开始或基于预置团队模板快速创建。
          </DialogDescription>
        </DialogHeader>
        <div class="space-y-4 py-2">
          <div class="space-y-2">
            <Label>扇区名称</Label>
            <Input v-model="newName" placeholder="例如 核心研发实验室" @blur="autoSlug" />
          </div>
          <div class="space-y-2">
            <Label>扇区标识 (slug)</Label>
            <Input v-model="newSlug" placeholder="例如 core-dev-sector" />
          </div>
          <div v-if="templates.length" class="space-y-2">
            <Label>预置编制模板（可选）</Label>
            <div class="grid gap-2">
              <button
                type="button"
                class="text-left p-2.5 rounded-lg border text-xs transition-colors"
                :class="
                  selectedTemplate === '' ? 'border-primary bg-primary/5' : 'hover:bg-muted'
                "
                @click="selectedTemplate = ''"
              >
                空白地下扇区
              </button>
              <button
                v-for="tpl in templates"
                :key="tpl.id"
                type="button"
                class="text-left p-2.5 rounded-lg border text-xs transition-colors flex items-start gap-2"
                :class="
                  selectedTemplate === tpl.slug ? 'border-primary bg-primary/5' : 'hover:bg-muted'
                "
                @click="selectedTemplate = tpl.slug"
              >
                <Sparkles class="w-3.5 h-3.5 text-primary shrink-0 mt-0.5" />
                <div>
                  <div class="font-medium">{{ tpl.name }}</div>
                  <div class="text-muted-foreground">{{ tpl.description }}</div>
                </div>
              </button>
            </div>
          </div>
          <div v-if="!selectedTemplate" class="space-y-2">
            <Label>职责描述（可选）</Label>
            <Input v-model="newDesc" placeholder="描述该层地下办公室的研发或业务目标" />
          </div>
          <p v-if="errorMsg" class="text-sm text-destructive">{{ errorMsg }}</p>
        </div>
        <DialogFooter>
          <Button :disabled="!newName.trim()" @click="createWorkspace">
            {{ t('common.create') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
