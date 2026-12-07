<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, FolderOpen, GitBranch, Hexagon, Plus, Radio, RefreshCw, Search } from 'lucide-vue-next'
import { api } from '@/services/api'
import { floorCode } from '@/composables/useHiveLayout'
import { spiralLayout } from '@/composables/useHexLayout'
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

interface SharedSessionItem {
  external_session_id: string
  provider_id: string
  title: string
  working_dir: string
  updated_at: string
  git_branch?: string
  device_id: string
  device_name: string
}

interface AggregatedProviderItem {
  provider_id: string
  display_name: string
  available: boolean
}

interface WorkspaceFloorItem {
  id: string
  slug: string
  name: string
  created_at?: string | null
  agents: Array<{
    id: string
    slug: string
    display_name: string
    provider_id: string
    external_session_id?: string | null
    hex_q: number
    hex_r: number
  }>
}

const router = useRouter()
const loading = ref(false)
const onlineNodes = ref(0)
const providers = ref<AggregatedProviderItem[]>([])
const sessions = ref<SharedSessionItem[]>([])
const workspaces = ref<WorkspaceFloorItem[]>([])

const activeProvider = ref('')
const keyword = ref('')

// Quick mount into floor dialog
const mountDialogOpen = ref(false)
const targetSession = ref<SharedSessionItem | null>(null)
const targetWorkspaceId = ref('')
const targetSlug = ref('')
const mountError = ref('')

async function loadPool() {
  loading.value = true
  try {
    const [sessResp, wsResp] = await Promise.all([
      api.get('/sessions', { params: { limit: 60 } }),
      api.get('/workspaces'),
    ])
    onlineNodes.value = sessResp.data.online_nodes ?? 0
    providers.value = sessResp.data.providers || []
    sessions.value = sessResp.data.items || []

    const rawWs: WorkspaceFloorItem[] = wsResp.data.items || []
    rawWs.sort((a, b) => {
      const ta = a.created_at ? Date.parse(a.created_at) : 0
      const tb = b.created_at ? Date.parse(b.created_at) : 0
      return ta - tb
    })
    workspaces.value = rawWs
    if (!targetWorkspaceId.value && rawWs.length > 0) {
      targetWorkspaceId.value = rawWs[0].id
    }
  } finally {
    loading.value = false
  }
}

const filteredSessions = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return sessions.value.filter((s) => {
    if (activeProvider.value && s.provider_id !== activeProvider.value) return false
    if (!kw) return true
    return (
      s.title.toLowerCase().includes(kw) ||
      s.working_dir.toLowerCase().includes(kw) ||
      s.external_session_id.toLowerCase().includes(kw)
    )
  })
})

// Map external_session_id -> list of mounted Hive floors
const mountedMap = computed(() => {
  const map: Record<string, Array<{ workspaceId: string; floorLabel: string; slug: string }>> = {}
  workspaces.value.forEach((ws, idx) => {
    const code = floorCode(idx)
    for (const ag of ws.agents || []) {
      if (!ag.external_session_id) continue
      if (!map[ag.external_session_id]) map[ag.external_session_id] = []
      map[ag.external_session_id].push({
        workspaceId: ws.id,
        floorLabel: code,
        slug: ag.slug,
      })
    }
  })
  return map
})

function dirBasename(pathStr: string): string {
  const clean = (pathStr || '').replace(/\/+$/, '')
  const parts = clean.split('/').filter(Boolean)
  return parts[parts.length - 1] || ''
}

function formatTime(iso: string): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function suggestSlugForWorkspace(wsId: string, baseRaw: string): string {
  const ws = workspaces.value.find((w) => w.id === wsId)
  const clean =
    baseRaw
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 24) || 'seat'
  const used = new Set((ws?.agents || []).map((a) => a.slug.toLowerCase()))
  if (!used.has(clean)) return clean
  let i = 2
  while (used.has(`${clean}-${i}`)) i++
  return `${clean}-${i}`
}

function pickNextEmptyHex(wsId: string): { q: number; r: number } {
  const ws = workspaces.value.find((w) => w.id === wsId)
  const occupied = new Set<string>(['0:0'])
  for (const ag of ws?.agents || []) {
    occupied.add(`${ag.hex_q}:${ag.hex_r}`)
  }
  const spiral = spiralLayout(24)
  for (const c of spiral) {
    if (!occupied.has(`${c.q}:${c.r}`)) return c
  }
  return { q: 1, r: 0 }
}

function openMountToFloor(item: SharedSessionItem) {
  targetSession.value = item
  mountError.value = ''
  if (!targetWorkspaceId.value && workspaces.value.length > 0) {
    targetWorkspaceId.value = workspaces.value[0].id
  }
  const base = dirBasename(item.working_dir) || item.provider_id
  targetSlug.value = suggestSlugForWorkspace(targetWorkspaceId.value, base)
  mountDialogOpen.value = true
}

function onTargetFloorChange() {
  if (!targetSession.value) return
  const base = dirBasename(targetSession.value.working_dir) || targetSession.value.provider_id
  targetSlug.value = suggestSlugForWorkspace(targetWorkspaceId.value, base)
}

async function submitMountToFloor() {
  if (!targetSession.value || !targetWorkspaceId.value || !targetSlug.value.trim()) return
  mountError.value = ''
  const coord = pickNextEmptyHex(targetWorkspaceId.value)
  try {
    await api.post(`/workspaces/${targetWorkspaceId.value}/agents`, {
      slug: targetSlug.value.trim(),
      display_name: targetSession.value.title || targetSlug.value.trim(),
      device_id: targetSession.value.device_id,
      provider_id: targetSession.value.provider_id,
      external_session_id: targetSession.value.external_session_id,
      session_title: targetSession.value.title,
      working_dir: targetSession.value.working_dir,
      hex_q: coord.q,
      hex_r: coord.r,
    })
    mountDialogOpen.value = false
    await router.push(`/workspaces/${targetWorkspaceId.value}`)
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    mountError.value = msg || '挂载失败'
  }
}

function openBridgePairing() {
  window.dispatchEvent(new CustomEvent('open-bridge-modal'))
}

onMounted(loadPool)
</script>

<template>
  <div class="max-w-5xl mx-auto w-full p-6 space-y-5">
    <!-- Top Header & Filters -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div class="flex items-center gap-2.5">
        <h1 class="text-lg font-semibold tracking-tight text-zinc-100">会话池</h1>
        <span class="text-xs font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ sessions.length }} 已分享
        </span>
      </div>

      <div class="flex items-center gap-2">
        <div class="relative w-56">
          <Search class="w-3.5 h-3.5 text-zinc-500 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <Input v-model="keyword" placeholder="搜索会话或目录" class="h-8 pl-8 text-xs" />
        </div>
        <Button variant="outline" size="sm" :disabled="loading" class="h-8 text-xs gap-1.5" @click="loadPool">
          <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loading }" />
          刷新
        </Button>
      </div>
    </div>

    <!-- Provider Filter Pills -->
    <div v-if="providers.length > 0" class="flex flex-wrap items-center gap-1.5">
      <button
        type="button"
        class="px-2.5 py-1 rounded-md text-xs font-medium border transition-colors"
        :class="
          activeProvider === ''
            ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
            : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
        "
        @click="activeProvider = ''"
      >
        全部
      </button>
      <button
        v-for="p in providers"
        :key="p.provider_id"
        type="button"
        class="px-2.5 py-1 rounded-md text-xs font-medium border transition-colors"
        :class="
          activeProvider === p.provider_id
            ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
            : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
        "
        @click="activeProvider = p.provider_id"
      >
        {{ p.display_name }}
      </button>
    </div>

    <!-- Offline / Empty States -->
    <div
      v-if="onlineNodes === 0 && !loading"
      class="rounded-lg border border-dashed border-zinc-800 p-10 text-center space-y-3"
    >
      <Radio class="w-7 h-7 text-amber-400 mx-auto" />
      <div class="text-xs text-zinc-400">当前无在线 Bridge 节点</div>
      <Button size="sm" class="h-8 text-xs gap-1.5" @click="openBridgePairing">
        <Plus class="w-3.5 h-3.5" />
        接入 Bridge
      </Button>
    </div>

    <div
      v-else-if="filteredSessions.length === 0 && !loading"
      class="rounded-lg border border-dashed border-zinc-800 p-10 text-center text-xs text-zinc-500"
    >
      暂无允许分享的会话（可在电脑状态栏 Bee 图标的「分享会话权限」中勾选开放）
    </div>

    <!-- Shared Sessions List -->
    <div v-else class="grid gap-2.5">
      <div
        v-for="item in filteredSessions"
        :key="`${item.device_id}:${item.provider_id}:${item.external_session_id}`"
        class="rounded-lg border border-zinc-800 bg-zinc-900/45 hover:border-zinc-700 px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 transition-colors"
      >
        <div class="space-y-1.5 min-w-0">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-amber-400">
              {{ item.provider_id }}
            </span>
            <span class="text-sm font-medium text-zinc-100 truncate max-w-xl">
              {{ item.title }}
            </span>
            <span class="text-[11px] font-mono text-zinc-500">
              #{{ item.external_session_id.slice(0, 8) }}
            </span>
          </div>

          <div class="flex items-center gap-3 flex-wrap text-[11px] font-mono text-zinc-500">
            <span class="inline-flex items-center gap-1 text-zinc-400">
              <FolderOpen class="w-3 h-3 text-zinc-500" />
              {{ item.working_dir }}
            </span>
            <span v-if="item.git_branch" class="inline-flex items-center gap-1">
              <GitBranch class="w-3 h-3" />
              {{ item.git_branch }}
            </span>
            <span>{{ formatTime(item.updated_at) }}</span>
            <span class="text-zinc-600">{{ item.device_name }}</span>
          </div>
        </div>

        <!-- Mounted Floor Badges + Mount Action -->
        <div class="flex items-center gap-2 shrink-0 self-end sm:self-center">
          <button
            v-for="m in mountedMap[item.external_session_id] || []"
            :key="`${m.workspaceId}:${m.slug}`"
            type="button"
            class="px-2 py-1 rounded bg-amber-500/15 border border-amber-500/35 text-amber-300 hover:bg-amber-500/25 text-xs font-mono flex items-center gap-1 transition-colors"
            @click="router.push(`/workspaces/${m.workspaceId}`)"
          >
            <Hexagon class="w-3 h-3" />
            <span>{{ m.floorLabel }} / @{{ m.slug }}</span>
            <ArrowRight class="w-3 h-3" />
          </button>

          <Button
            variant="outline"
            size="sm"
            class="h-7 px-2.5 text-xs gap-1"
            :disabled="workspaces.length === 0"
            @click="openMountToFloor(item)"
          >
            <Plus class="w-3 h-3" />
            挂载到楼层
          </Button>
        </div>
      </div>
    </div>

    <!-- Mount Shared Session to Floor Dialog -->
    <Dialog v-model:open="mountDialogOpen">
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>挂载到蜂巢楼层</DialogTitle>
        </DialogHeader>

        <div v-if="targetSession" class="space-y-3 py-1 text-xs">
          <div class="rounded-md border border-zinc-800 bg-zinc-900/60 p-2.5 space-y-1">
            <div class="font-medium text-zinc-100 truncate">{{ targetSession.title }}</div>
            <div class="text-[11px] font-mono text-zinc-500 truncate">
              {{ targetSession.provider_id }} / #{{ targetSession.external_session_id.slice(0, 8) }} / {{ targetSession.working_dir }}
            </div>
          </div>

          <div class="space-y-1">
            <Label class="text-xs">目标楼层</Label>
            <select
              v-model="targetWorkspaceId"
              class="w-full h-8 rounded-md border border-zinc-800 bg-zinc-900 px-2.5 text-xs text-zinc-100"
              @change="onTargetFloorChange"
            >
              <option v-for="(ws, idx) in workspaces" :key="ws.id" :value="ws.id">
                {{ floorCode(idx) }}  {{ ws.name }} ({{ ws.agents.length }} 会话)
              </option>
            </select>
          </div>

          <div class="space-y-1">
            <Label class="text-xs">房间呼号 (@slug)</Label>
            <Input v-model="targetSlug" placeholder="server" class="h-8 font-mono text-xs" />
          </div>

          <p v-if="mountError" class="text-xs text-destructive">{{ mountError }}</p>
        </div>

        <DialogFooter>
          <Button size="sm" :disabled="!targetWorkspaceId || !targetSlug.trim()" @click="submitMountToFloor">
            挂载并进入楼层
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
