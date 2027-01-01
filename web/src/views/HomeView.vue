<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  ArrowRight,
  Crosshair,
  FolderPlus,
  Hexagon,
  Layers,
  LayoutList,
  Maximize2,
  Monitor,
  Plus,
  Trash2,
} from 'lucide-vue-next'
import { api, extractApiError } from '@/services/api'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import { generateSafeSuffix, isValidDnsLabel, toDnsSlug } from '@/lib/slug'
import { shortSessionId } from '@/lib/utils'
import HiveShaft3D, {
  type HiveAgentSummary,
  type HiveWorkspaceFloor,
} from '@/components/hex3d/HiveShaft3D.vue'
import { floorCode, floorDepthMeters } from '@/composables/useHiveLayout'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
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
  agents_spec?: Array<{ slug: string; display_name: string; provider_id: string }>
}

interface BridgeDeviceOption {
  id: string
  name: string
  status: string
  allowed_roots: string[]
}

const { t, te } = useI18n()
const router = useRouter()
const loading = ref(true)
const workspaces = ref<WorkspaceSummary[]>([])
const templates = ref<TemplateItem[]>([])
const devices = ref<BridgeDeviceOption[]>([])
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
const selectedTemplateDeviceId = ref('')
const errorMsg = ref('')
const confirmDeleteId = ref<string | null>(null)

const onlineDevices = computed(() => devices.value.filter((d) => d.status === 'online'))

const selectedTemplateDevice = computed(
  () => onlineDevices.value.find((d) => d.id === selectedTemplateDeviceId.value) || onlineDevices.value[0] || null,
)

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

function templateTitle(tpl: TemplateItem): string {
  const key = `templates.${tpl.slug}.name`
  return te(key) ? t(key) : tpl.name
}

function templateDescription(tpl: TemplateItem): string {
  const key = `templates.${tpl.slug}.description`
  return te(key) ? t(key) : tpl.description
}

function selectTemplateOption(tplSlug: string, tpl?: TemplateItem) {
  selectedTemplate.value = tplSlug
  if (tpl && !newName.value.trim()) {
    newName.value = templateTitle(tpl)
  }
}

async function loadData() {
  loading.value = true
  try {
    const [wsResp, tplResp, devResp] = await Promise.all([
      api.get('/workspaces'),
      api.get('/workspace-templates').catch(() => ({ data: { items: [] } })),
      api.get('/devices').catch(() => ({ data: { items: [] } })),
    ])
    const rawItems: WorkspaceSummary[] = wsResp.data.items || []
    rawItems.sort((a, b) => {
      const ta = a.created_at ? Date.parse(a.created_at) : 0
      const tb = b.created_at ? Date.parse(b.created_at) : 0
      return ta - tb
    })
    workspaces.value = rawItems
    templates.value = tplResp.data.items || []
    devices.value = devResp.data.items || []

    if (!selectedTemplateDeviceId.value && onlineDevices.value.length > 0) {
      selectedTemplateDeviceId.value = onlineDevices.value[0].id
    }

    if (rawItems.length === 0) {
      selectedWorkspaceId.value = null
    } else if (!selectedWorkspaceId.value || !rawItems.some((w) => w.id === selectedWorkspaceId.value)) {
      selectedWorkspaceId.value = rawItems[0].id
    }
  } finally {
    loading.value = false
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

const templatePreviewRoot = computed(() => {
  const dev = selectedTemplateDevice.value
  const root = dev?.allowed_roots?.[0] || ''
  return root.replace(/\/+$/, '')
})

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
    selectedTemplate.value = ''
    selectedTemplateDeviceId.value = onlineDevices.value[0]?.id || ''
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
      const dev = selectedTemplateDevice.value
      const { data } = await api.post('/workspaces/from-template', {
        template_slug: selectedTemplate.value,
        name: newName.value,
        slug,
        device_id: dev?.id || null,
        working_dir: dev?.allowed_roots?.[0] || '',
        auto_create_subdirs: true,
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
    errorMsg.value = extractApiError(err, t('home.createFailed'))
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
  <div class="flex-none h-[calc(100dvh-3rem)] w-full bg-[#0a0a0b] text-zinc-100 flex overflow-hidden relative">
    <!-- Left Vertical Elevator Spine -->
    <aside
      class="w-60 shrink-0 border-r border-zinc-800/80 bg-zinc-950/95 flex flex-col z-20"
    >
      <!-- Compact Header -->
      <div class="h-11 px-3.5 border-b border-zinc-800/80 flex items-center justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0 whitespace-nowrap">
          <span class="text-xs font-semibold tracking-wide text-zinc-100">{{ t('home.undergroundHive') }}</span>
          <Skeleton v-if="loading && workspaces.length === 0" class="h-[17px] w-[67px]" />
          <span v-else class="text-[11px] font-mono text-zinc-500">
            {{ t('home.floorStationSummary', { floors: workspaces.length, stations: totalStations }) }}
          </span>
        </div>

        <div class="flex items-center gap-1">
          <button
            type="button"
            :title="t('home.overviewCutaway')"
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
            :title="viewMode === '3d' ? t('home.listView') : t('home.shaftView')"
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
          <span class="text-zinc-300">{{ t('home.surfacePortal') }}</span>
          <span class="text-[10px] font-mono text-zinc-500">00M</span>
        </button>

        <!-- Vertical Shaft Line -->
        <div class="relative pl-3 border-l border-zinc-800 ml-2.5 space-y-1.5 py-0.5">
          <template v-if="loading && workspaces.length === 0">
            <div
              aria-busy="true"
              class="relative"
            >
              <Skeleton class="absolute -left-[15px] top-1/2 -translate-y-1/2 w-2 h-2 rounded-full" />
              <div class="w-full h-[38px] px-2.5 rounded-md border border-zinc-800/70 bg-zinc-900/40 flex items-center justify-between gap-2">
                <div class="flex items-center gap-2 min-w-0 flex-1">
                  <Skeleton class="h-3.5 w-6 shrink-0" />
                  <Skeleton class="h-4 w-28" />
                </div>
                <Skeleton class="h-4 w-7 shrink-0" />
              </div>
            </div>
          </template>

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
                  :title="t('home.enter')"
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
        <Skeleton v-if="loading && workspaces.length === 0" class="w-full h-8 rounded-md" />
        <Button
          v-else
          size="sm"
          class="w-full h-8 text-xs gap-1.5"
          @click="createOpen = true"
        >
          <Plus class="w-3.5 h-3.5" />
          {{ t('home.newFloor', { code: nextFloorCode }) }}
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
          v-if="!loading && workspaces.length === 0"
          class="absolute inset-0 z-10 flex items-center justify-center pointer-events-none"
        >
          <div
            class="pointer-events-auto rounded-lg border border-zinc-800 bg-zinc-950/90 backdrop-blur p-6 text-center space-y-3"
          >
            <Hexagon class="w-8 h-8 text-amber-500 mx-auto stroke-[1.5]" />
            <div class="text-sm font-medium text-zinc-200">{{ t('home.emptyFloors') }}</div>
            <Button size="sm" class="h-8 text-xs gap-1.5" @click="createOpen = true">
              <Plus class="w-3.5 h-3.5" />
              {{ t('home.newB1Floor') }}
            </Button>
          </div>
        </div>

        <!-- Compact Right Inspector Card Skeleton (Exact 288x360 Box Match) -->
        <div
          v-if="loading && workspaces.length === 0"
          aria-busy="true"
          class="w-72 h-[360px] absolute top-3 right-3 z-20 rounded-lg border border-zinc-800 bg-zinc-950/90 backdrop-blur-md shadow-2xl p-3.5 flex flex-col justify-between"
        >
          <div class="space-y-3">
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2">
                  <Skeleton class="h-[22px] w-8 rounded" />
                  <Skeleton class="h-4 w-10" />
                </div>
                <Skeleton class="h-5 w-36 mt-1.5" />
                <Skeleton class="h-4 w-28 mt-0.5" />
              </div>
              <Skeleton class="w-7 h-7 rounded shrink-0" />
            </div>

            <div class="h-8 flex flex-col justify-between">
              <Skeleton class="h-3.5 w-full" />
              <Skeleton class="h-3.5 w-3/4" />
            </div>

            <div class="space-y-1.5 pt-1 border-t border-zinc-800/80">
              <div class="flex items-center justify-between text-[11px] text-zinc-500">
                <span>{{ t('home.stations') }}</span>
                <Skeleton class="h-3.5 w-4" />
              </div>
              <div class="space-y-1">
                <div
                  v-for="st in 4"
                  :key="`insp-skel-${st}`"
                  class="h-[30px] flex items-center justify-between gap-2 px-2 rounded bg-zinc-900/80 border border-zinc-800/80"
                >
                  <div class="flex items-center gap-2">
                    <Skeleton class="w-1.5 h-1.5 rounded-full" />
                    <Skeleton class="h-3.5" :class="st % 2 === 1 ? 'w-20' : 'w-24'" />
                  </div>
                  <Skeleton class="h-3.5 w-20" />
                </div>
              </div>
            </div>
          </div>

          <div class="pt-2 border-t border-zinc-800/80 flex items-center justify-between gap-2">
            <Skeleton class="w-7 h-7 rounded" />
            <Skeleton class="h-7 w-[92px] rounded-md" />
          </div>
        </div>

        <!-- Compact Right Inspector Card -->
        <div
          v-else-if="selectedWorkspace"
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
              :title="t('home.focusFloor')"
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
              <span>{{ t('home.stations') }}</span>
              <span class="font-mono">{{ selectedWorkspace.agents.length }}</span>
            </div>

            <div
              v-if="selectedWorkspace.agents.length === 0"
              class="text-xs text-zinc-500 py-1"
            >
              {{ t('home.noStations') }}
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
                  <span>{{ ag.external_session_id ? `${ag.provider_id} #${shortSessionId(ag.external_session_id, 6)}` : ag.provider_id }}</span>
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
                  {{ t('common.confirm') }}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  class="h-7 px-2 text-xs text-zinc-400"
                  @click="confirmDeleteId = null"
                >
                  {{ t('common.cancel') }}
                </Button>
              </div>
            </template>
            <button
              v-else
              type="button"
              :title="t('home.deleteFloor')"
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
              {{ t('home.enterFloor', { code: floorCode(selectedIndex) }) }}
              <ArrowRight class="w-3.5 h-3.5" />
            </Button>
          </div>
        </div>
      </template>

      <!-- Planar Directory Mode -->
      <div v-else class="h-full overflow-y-auto p-6">
        <div v-if="loading && workspaces.length === 0" aria-busy="true" class="max-w-4xl mx-auto space-y-2.5">
          <div
            v-for="row in 1"
            :key="`list-skel-${row}`"
            class="h-[73px] rounded-lg border border-zinc-800 bg-zinc-900/60 px-4 py-3 flex items-center justify-between gap-4"
          >
            <div class="flex items-center gap-3.5 min-w-0 flex-1">
              <Skeleton class="w-12 h-[45px] rounded shrink-0" />
              <div class="space-y-1 flex-1">
                <div class="flex items-center gap-2">
                  <Skeleton class="h-5 w-36" />
                  <Skeleton class="h-4 w-28" />
                </div>
                <div class="flex items-center gap-1.5">
                  <Skeleton class="h-[22px] w-20" />
                  <Skeleton class="h-[22px] w-20" />
                  <Skeleton class="h-[22px] w-24" />
                  <Skeleton class="h-[22px] w-24" />
                </div>
              </div>
            </div>
            <div class="flex items-center gap-1.5 shrink-0">
              <Skeleton class="w-8 h-8 rounded" />
              <Skeleton class="h-8 w-[72px] rounded-md" />
            </div>
          </div>
        </div>

        <div v-else class="max-w-4xl mx-auto space-y-2.5">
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
                :title="t('common.delete')"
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
                {{ t('home.enter') }}
                <ArrowRight class="w-3.5 h-3.5" />
              </Button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- Create Floor Dialog -->
    <Dialog v-model:open="createOpen">
      <DialogContent class="sm:max-w-lg max-h-[88vh] flex flex-col">
        <DialogHeader>
          <DialogTitle>{{ t('home.newFloor', { code: nextFloorCode }) }}</DialogTitle>
        </DialogHeader>
        <div class="space-y-3.5 py-1 overflow-y-auto pr-1">
          <div class="space-y-1.5">
            <Label class="text-xs">{{ t('home.floorName') }}</Label>
            <Input v-model="newName" :placeholder="t('home.floorNamePlaceholder')" />
          </div>
          <div class="space-y-1.5">
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                <Label class="text-xs">{{ t('home.slugLabel') }}</Label>
                <span
                  v-if="newSlugBase && !newSlugManual"
                  class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
                >
                  {{ t('common.autoGenerated') }}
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
                {{ t('common.restoreAuto') }}
              </button>
            </div>
            <div class="flex items-center">
              <Input
                v-model="newSlugBase"
                :placeholder="t('home.slugPlaceholder')"
                class="font-mono text-xs rounded-r-none flex-1"
                :class="newSlugBase && !newSlugValid ? 'border-destructive' : ''"
                @input="newSlugManual = true"
              />
              <span class="h-9 px-2.5 flex items-center rounded-r-md border border-l-0 border-zinc-800 bg-zinc-900 font-mono text-xs text-zinc-400 select-none whitespace-nowrap shrink-0">
                -{{ newSlugSuffix }}
              </span>
            </div>
            <p v-if="newSlugBase && !newSlugValid" class="text-[11px] text-destructive">
              {{ t('common.slugRuleError') }}
            </p>
          </div>
          <div v-if="loading && templates.length === 0" aria-busy="true" class="space-y-1.5">
            <Skeleton class="h-3.5 w-20" />
            <div class="grid gap-1.5">
              <div v-for="tk in 2" :key="`tpl-skel-${tk}`" class="px-3 py-2.5 rounded-md border border-zinc-800 bg-zinc-900/40 space-y-1.5">
                <Skeleton class="h-3.5 w-28" />
                <Skeleton class="h-3 w-52" />
              </div>
            </div>
          </div>
          <div v-else-if="templates.length" class="space-y-1.5">
            <Label class="text-xs">{{ t('home.templateLabel') }}</Label>
            <div class="grid gap-1.5">
              <button
                type="button"
                class="text-left px-3 py-2 rounded-md border text-xs transition-colors space-y-0.5"
                :class="
                  selectedTemplate === ''
                    ? 'border-amber-500/60 bg-amber-500/10 text-amber-200'
                    : 'border-zinc-800 hover:bg-zinc-900 text-zinc-300'
                "
                @click="selectTemplateOption('')"
              >
                <div class="font-medium">{{ t('templates.blank.name') }}</div>
                <div class="text-[11px] text-zinc-500">{{ t('templates.blank.description') }}</div>
              </button>
              <button
                v-for="tpl in templates"
                :key="tpl.id"
                type="button"
                class="text-left px-3 py-2 rounded-md border text-xs transition-colors space-y-1"
                :class="
                  selectedTemplate === tpl.slug
                    ? 'border-amber-500/60 bg-amber-500/10 text-amber-200'
                    : 'border-zinc-800 hover:bg-zinc-900 text-zinc-300'
                "
                @click="selectTemplateOption(tpl.slug, tpl)"
              >
                <div class="flex items-center justify-between gap-2">
                  <span class="font-medium">{{ templateTitle(tpl) }}</span>
                  <div v-if="tpl.agents_spec?.length" class="flex items-center gap-1 shrink-0">
                    <span
                      v-for="sp in tpl.agents_spec"
                      :key="sp.slug"
                      class="inline-flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-zinc-300"
                    >
                      <ProviderGlyph :provider-id="sp.provider_id" class="w-2.5 h-2.5" />
                      {{ sp.slug }}
                    </span>
                  </div>
                </div>
                <div class="text-[11px] text-zinc-400 leading-snug">
                  {{ templateDescription(tpl) }}
                </div>
              </button>
            </div>
          </div>

          <!-- Template Live Device & Auto-Subdirectory Provisioning Preview -->
          <div v-if="selectedTemplate" class="space-y-1.5 rounded-md border border-zinc-800 bg-zinc-900/50 p-2.5">
            <Label class="text-xs text-zinc-300">{{ t('home.templateDeviceLabel') }}</Label>
            <template v-if="onlineDevices.length > 0">
              <Select v-model="selectedTemplateDeviceId">
                <SelectTrigger size="sm" class="w-full h-8 text-xs bg-zinc-950 border-zinc-800 px-2.5">
                  <div v-if="selectedTemplateDevice" class="flex items-center gap-2 min-w-0">
                    <span class="w-2 h-2 rounded-full bg-emerald-500 shrink-0" />
                    <Monitor class="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                    <span class="truncate font-mono text-zinc-100">{{ selectedTemplateDevice.name }}</span>
                  </div>
                </SelectTrigger>
                <SelectContent class="bg-zinc-950 border-zinc-800">
                  <SelectItem
                    v-for="dev in onlineDevices"
                    :key="dev.id"
                    :value="dev.id"
                    class="text-xs"
                  >
                    <span class="inline-flex items-center gap-2">
                      <span class="w-2 h-2 rounded-full bg-emerald-500 shrink-0" />
                      <Monitor class="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                      <span class="font-mono">{{ dev.name }}</span>
                    </span>
                  </SelectItem>
                </SelectContent>
              </Select>
              <div
                v-if="templatePreviewRoot"
                class="flex items-center gap-1.5 text-[11px] font-mono text-amber-300/90 pt-0.5 truncate"
              >
                <FolderPlus class="w-3.5 h-3.5 text-amber-400 shrink-0" />
                <span class="truncate">
                  {{
                    t('home.templateSubdirPreview', {
                      root: templatePreviewRoot,
                      slug: fullNewWorkspaceSlug || `sector-${newSlugSuffix}`,
                    })
                  }}
                </span>
              </div>
            </template>
            <div v-else class="text-[11px] text-zinc-500">
              {{ t('home.templateNoOnlineDevice') }}
            </div>
          </div>

          <div v-if="!selectedTemplate" class="space-y-1.5">
            <Label class="text-xs">{{ t('home.notesLabel') }}</Label>
            <Input v-model="newDesc" :placeholder="t('home.notesPlaceholder')" />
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
