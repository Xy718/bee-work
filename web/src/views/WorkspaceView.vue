<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft,
  ArrowUp,
  BookOpen,
  ChevronDown,
  ChevronRight,
  Clock,
  FileText,
  FolderOpen,
  Hexagon,
  LayoutGrid,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Plus,
  RefreshCw,
  Save,
  Send,
  Square,
  Trash2,
  X,
} from 'lucide-vue-next'
import { api, getStoredToken } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import HexWorkspace3D, { type WorkspaceAgentItem } from '@/components/hex3d/HexWorkspace3D.vue'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

interface ChatMessage {
  id: string
  sender_type: string
  sender_id: string | null
  sender_name: string
  content: string
  meta?: { thoughts?: string; tool_calls?: Array<{ name: string }>; provider_id?: string; driver_id?: string }
  created_at: string
}

interface DeviceOption {
  id: string
  name: string
  status: string
  allowed_roots: string[]
  providers_report: Array<{
    provider_id: string
    display_name: string
    available: boolean
    preferred_driver_id: string | null
    drivers: Array<{ driver_id: string; driver_kind: string; available: boolean; status: string; models: string[] }>
  }>
}

interface TaskItem {
  id: string
  title: string
  description: string
  status: string
  priority: string
  assignee_agent_id: string | null
}

interface ScheduleItem {
  id: string
  name: string
  cron_expr: string
  prompt: string
  target_agent_id: string | null
  enabled: boolean
  next_run_at: string | null
}

interface SkillSummary {
  id: string
  slug: string
  name: string
}

interface AgentSkillBinding {
  id: string
  skill_id: string
  slug: string
  name: string
  sync_status: string
  synced_path: string
}

interface FileEntry {
  name: string
  path: string
  is_dir: boolean
  size: number
}

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const workspaceId = computed(() => String(route.params.id))

const workspaceName = ref('')
const agents = ref<WorkspaceAgentItem[]>([])
const messages = ref<ChatMessage[]>([])
const devices = ref<DeviceOption[]>([])
const selectedAgent = ref<WorkspaceAgentItem | null>(null)
const chatInput = ref('')
const chatScrollRef = ref<HTMLElement | null>(null)
const blackboardInputRef = ref<HTMLElement | null>(null)
const streamingBuffers = ref<Record<string, { text: string; thoughts: string }>>({})

// Unified left console state (Blackboard + Tasks + Files + Schedules merged)
const leftConsoleOpen = ref(true)
const sections = reactive({
  blackboard: true,
  tasks: true,
  files: true,
  schedules: true,
})
const showTaskForm = ref(false)
const showScheduleForm = ref(false)

// Blackboard
const blackboardText = ref('')
const blackboardVersion = ref(1)
const savingBb = ref(false)

// Tasks
const tasks = ref<TaskItem[]>([])
const newTaskTitle = ref('')
const newTaskAssignee = ref('')

// Files
const browseDeviceId = ref('')
const browsePath = ref('')
const fileEntries = ref<FileEntry[]>([])
const previewContent = ref('')
const previewPath = ref('')
const fileError = ref('')
const loadingFiles = ref(false)

// Schedules
const schedules = ref<ScheduleItem[]>([])
const newSched = ref({ name: '', cron_expr: '0 9 * * *', prompt: '', target_agent_id: '' })

// Skills modal
const skillDialogOpen = ref(false)
const allSkills = ref<SkillSummary[]>([])
const agentSkills = ref<AgentSkillBinding[]>([])

// Add agent modal
const addDialogOpen = ref(false)
const newAgent = ref({
  slug: '',
  display_name: '',
  role_title: 'AI Partner',
  system_prompt: '',
  device_id: '',
  provider_id: 'claude',
  driver_id: '',
  model: '',
  working_dir: '',
  is_coordinator: false,
  hex_q: 1,
  hex_r: 0,
})

const selectedDevice = computed(() => devices.value.find((d) => d.id === newAgent.value.device_id) || null)
const availableProviders = computed(() => selectedDevice.value?.providers_report || [])
const selectedProviderObj = computed(
  () => availableProviders.value.find((p) => p.provider_id === newAgent.value.provider_id) || null,
)

const parentBrowsePath = computed(() => {
  const clean = browsePath.value.replace(/\/+$/, '')
  if (!clean || clean === '/') return ''
  const idx = clean.lastIndexOf('/')
  return idx <= 0 ? '/' : clean.slice(0, idx)
})

let eventSource: EventSource | null = null

function scrollChatToBottom() {
  nextTick(() => {
    const el = chatScrollRef.value
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  })
}

async function loadWorkspace() {
  const [wsResp, msgResp, devResp, bbResp, taskResp, schedResp, skillResp] = await Promise.all([
    api.get(`/workspaces/${workspaceId.value}`),
    api.get(`/workspaces/${workspaceId.value}/messages`),
    api.get('/devices'),
    api.get(`/workspaces/${workspaceId.value}/blackboard`),
    api.get(`/workspaces/${workspaceId.value}/tasks`),
    api.get(`/workspaces/${workspaceId.value}/schedules`),
    api.get('/skills'),
  ])
  workspaceName.value = wsResp.data.name
  agents.value = wsResp.data.agents || []
  messages.value = msgResp.data.items || []
  devices.value = devResp.data.items || []
  blackboardText.value = bbResp.data.content || ''
  blackboardVersion.value = bbResp.data.version || 1
  tasks.value = taskResp.data.items || []
  schedules.value = schedResp.data.items || []
  allSkills.value = skillResp.data.items || []

  if (!browseDeviceId.value) {
    const bound = agents.value.find((a) => a.device_id && a.device_online)
    const fallbackOnline = devices.value.find((d) => d.status === 'online')
    if (bound && bound.device_id) {
      browseDeviceId.value = bound.device_id
      browsePath.value = bound.working_dir || ''
    } else if (fallbackOnline) {
      browseDeviceId.value = fallbackOnline.id
      browsePath.value = fallbackOnline.allowed_roots?.[0] || ''
    }
    if (browseDeviceId.value && browsePath.value) {
      loadFiles()
    }
  }

  scrollChatToBottom()
}

async function connectSse() {
  let url = `/api/v1/workspaces/${workspaceId.value}/events`
  if (auth.authRequired && getStoredToken()) {
    const { data } = await api.post('/auth/sse-token')
    if (data.sse_token) {
      url += `?sse_token=${encodeURIComponent(data.sse_token)}`
    }
  }
  eventSource = new EventSource(url)
  eventSource.addEventListener('message.created', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const item = parsed.data as ChatMessage
    if (!messages.value.some((m) => m.id === item.id)) {
      messages.value.push(item)
    }
    if (item.sender_id && streamingBuffers.value[item.sender_id]) {
      delete streamingBuffers.value[item.sender_id]
    }
    scrollChatToBottom()
  })
  eventSource.addEventListener('agent.state', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data
    const target = agents.value.find((a) => a.id === d.agent_id)
    if (target) {
      target.runtime_state = d.state
      target.last_error = d.error || ''
    }
  })
  eventSource.addEventListener('agent.stream', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    const d = parsed.data
    if (!streamingBuffers.value[d.agent_id]) {
      streamingBuffers.value[d.agent_id] = { text: '', thoughts: '' }
    }
    if (d.kind === 'text') {
      streamingBuffers.value[d.agent_id].text += d.delta || ''
    } else if (d.kind === 'thought') {
      streamingBuffers.value[d.agent_id].thoughts += d.delta || ''
    }
    scrollChatToBottom()
  })
  eventSource.addEventListener('blackboard.updated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    blackboardText.value = parsed.data.content
    blackboardVersion.value = parsed.data.version
  })
}

function focusBlackboardSection() {
  leftConsoleOpen.value = true
  sections.blackboard = true
  nextTick(() => {
    blackboardInputRef.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  })
}

async function sendMessage() {
  const text = chatInput.value.trim()
  if (!text) return
  chatInput.value = ''
  await api.post(`/workspaces/${workspaceId.value}/chat`, { content: text })
}

function insertMention(slug: string) {
  chatInput.value = `${chatInput.value ? chatInput.value + ' ' : ''}@${slug} `
}

async function cancelTurn(agentId: string) {
  await api.post(`/agents/${agentId}/cancel`)
}

function openCreateAt(coord: { q: number; r: number }) {
  const firstOnline = devices.value.find((d) => d.status === 'online') || devices.value[0]
  newAgent.value = {
    slug: '',
    display_name: '',
    role_title: 'AI Partner',
    system_prompt: '',
    device_id: firstOnline?.id || '',
    provider_id: firstOnline?.providers_report.find((p) => p.available)?.provider_id || 'claude',
    driver_id: '',
    model: '',
    working_dir: firstOnline?.allowed_roots?.[0] || '',
    is_coordinator: agents.value.length === 0,
    hex_q: coord.q,
    hex_r: coord.r,
  }
  addDialogOpen.value = true
}

async function submitNewAgent() {
  await api.post(`/workspaces/${workspaceId.value}/agents`, {
    ...newAgent.value,
    driver_id: newAgent.value.driver_id || null,
  })
  addDialogOpen.value = false
  await loadWorkspace()
}

async function removeAgent(id: string) {
  await api.delete(`/agents/${id}`)
  if (selectedAgent.value?.id === id) selectedAgent.value = null
  await loadWorkspace()
}

async function saveBlackboard() {
  savingBb.value = true
  try {
    const { data } = await api.put(`/workspaces/${workspaceId.value}/blackboard`, { content: blackboardText.value })
    blackboardVersion.value = data.version
  } finally {
    savingBb.value = false
  }
}

async function createTask() {
  if (!newTaskTitle.value.trim()) return
  await api.post(`/workspaces/${workspaceId.value}/tasks`, {
    title: newTaskTitle.value.trim(),
    assignee_agent_id: newTaskAssignee.value || null,
  })
  newTaskTitle.value = ''
  showTaskForm.value = false
  const { data } = await api.get(`/workspaces/${workspaceId.value}/tasks`)
  tasks.value = data.items || []
}

async function setTaskStatus(taskId: string, statusVal: string) {
  await api.patch(`/workspaces/${workspaceId.value}/tasks/${taskId}`, { status: statusVal })
  const { data } = await api.get(`/workspaces/${workspaceId.value}/tasks`)
  tasks.value = data.items || []
}

async function dispatchTask(taskId: string) {
  await api.post(`/workspaces/${workspaceId.value}/tasks/${taskId}/dispatch`)
}

async function loadFiles(targetPath?: string) {
  if (!browseDeviceId.value) return
  const pathToUse = targetPath ?? browsePath.value
  if (!pathToUse) return
  fileError.value = ''
  loadingFiles.value = true
  try {
    const { data } = await api.get(`/workspaces/${workspaceId.value}/files`, {
      params: { device_id: browseDeviceId.value, path: pathToUse },
    })
    browsePath.value = data.path
    fileEntries.value = data.entries || []
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    fileError.value = msg || '读取失败'
  } finally {
    loadingFiles.value = false
  }
}

function onDeviceChange() {
  const dev = devices.value.find((d) => d.id === browseDeviceId.value)
  if (dev?.allowed_roots?.[0]) {
    browsePath.value = dev.allowed_roots[0]
    loadFiles(dev.allowed_roots[0])
  }
}

async function openEntry(entry: FileEntry) {
  if (entry.is_dir) {
    await loadFiles(entry.path)
    return
  }
  const { data } = await api.get(`/workspaces/${workspaceId.value}/files/read`, {
    params: { device_id: browseDeviceId.value, path: entry.path },
  })
  previewPath.value = data.path
  previewContent.value = data.content || ''
}

async function createSchedule() {
  if (!newSched.value.name.trim() || !newSched.value.prompt.trim()) return
  await api.post(`/workspaces/${workspaceId.value}/schedules`, {
    ...newSched.value,
    target_agent_id: newSched.value.target_agent_id || null,
  })
  newSched.value.name = ''
  newSched.value.prompt = ''
  showScheduleForm.value = false
  const { data } = await api.get(`/workspaces/${workspaceId.value}/schedules`)
  schedules.value = data.items || []
}

async function removeSchedule(id: string) {
  await api.delete(`/workspaces/${workspaceId.value}/schedules/${id}`)
  const { data } = await api.get(`/workspaces/${workspaceId.value}/schedules`)
  schedules.value = data.items || []
}

async function openAgentSkills() {
  if (!selectedAgent.value) return
  const { data } = await api.get(`/agents/${selectedAgent.value.id}/skills`)
  agentSkills.value = data.items || []
  skillDialogOpen.value = true
}

async function toggleSkill(skillId: string) {
  if (!selectedAgent.value) return
  const existing = agentSkills.value.find((s) => s.skill_id === skillId)
  if (existing) {
    await api.delete(`/agents/${selectedAgent.value.id}/skills/${skillId}`)
  } else {
    await api.post(`/agents/${selectedAgent.value.id}/skills`, { skill_id: skillId })
  }
  const { data } = await api.get(`/agents/${selectedAgent.value.id}/skills`)
  agentSkills.value = data.items || []
}

onMounted(async () => {
  await loadWorkspace()
  await connectSse()
})

onUnmounted(() => {
  eventSource?.close()
})
</script>

<template>
  <div class="flex-1 flex flex-col h-[calc(100vh-3rem)] overflow-hidden bg-[#0a0a0b]">
    <!-- Top Workspace Bar -->
    <div class="h-11 border-b border-zinc-800/80 px-3.5 flex items-center justify-between bg-zinc-950 shrink-0">
      <div class="flex items-center gap-2">
        <button
          type="button"
          class="p-1.5 rounded-md text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 transition-colors"
          title="返回蜂巢"
          @click="router.push('/')"
        >
          <ArrowLeft class="w-4 h-4" />
        </button>
        <button
          type="button"
          class="p-1.5 rounded-md transition-colors"
          :class="
            leftConsoleOpen
              ? 'text-amber-400 bg-amber-500/10 hover:bg-amber-500/20'
              : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900'
          "
          :title="leftConsoleOpen ? '收起左侧面板' : '展开左侧面板'"
          @click="leftConsoleOpen = !leftConsoleOpen"
        >
          <PanelLeftClose v-if="leftConsoleOpen" class="w-4 h-4" />
          <PanelLeftOpen v-else class="w-4 h-4" />
        </button>
        <span class="font-semibold text-sm text-zinc-100 ml-0.5">{{ workspaceName || '工作区' }}</span>
        <span class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ agents.length }} 工位
        </span>
      </div>

      <Button size="sm" class="h-7 text-xs gap-1" @click="openCreateAt({ q: 1, r: 0 })">
        <Plus class="w-3.5 h-3.5" /> 新增工位
      </Button>
    </div>

    <!-- Main Workspace Body: [Left Merged Ops + 3D Hex] | [Right Pure Chat] -->
    <div class="flex-1 flex min-h-0 overflow-hidden">
      <!-- LEFT MERGED CONSOLE (Blackboard + Tasks + Files + Schedules) -->
      <aside
        v-show="leftConsoleOpen"
        class="w-80 xl:w-[350px] shrink-0 border-r border-zinc-800/80 bg-zinc-950/90 flex flex-col min-h-0"
      >
        <div class="flex-1 overflow-y-auto divide-y divide-zinc-800/80">
          <!-- 1. Blackboard Section -->
          <section ref="blackboardInputRef">
            <div class="px-3 py-2 flex items-center justify-between bg-zinc-900/40">
              <button
                type="button"
                class="flex items-center gap-1.5 text-xs font-medium text-zinc-200 hover:text-amber-400 transition-colors"
                @click="sections.blackboard = !sections.blackboard"
              >
                <ChevronDown v-if="sections.blackboard" class="w-3.5 h-3.5 text-zinc-500" />
                <ChevronRight v-else class="w-3.5 h-3.5 text-zinc-500" />
                <FileText class="w-3.5 h-3.5 text-amber-400" />
                <span>黑板</span>
                <span class="text-[10px] font-mono text-zinc-500">v{{ blackboardVersion }}</span>
              </button>

              <button
                v-if="sections.blackboard"
                type="button"
                :disabled="savingBb"
                class="px-2 py-0.5 rounded text-[11px] font-medium bg-amber-500/15 text-amber-400 hover:bg-amber-500/25 border border-amber-500/30 transition-colors flex items-center gap-1"
                @click="saveBlackboard"
              >
                <Save class="w-3 h-3" />
                保存
              </button>
            </div>

            <div v-show="sections.blackboard" class="p-2.5">
              <Textarea
                v-model="blackboardText"
                rows="6"
                placeholder="共享上下文与目标记录"
                class="font-mono text-xs bg-zinc-900/60 border-zinc-800 resize-y min-h-[110px]"
              />
            </div>
          </section>

          <!-- 2. Tasks Section -->
          <section>
            <div class="px-3 py-2 flex items-center justify-between bg-zinc-900/40">
              <button
                type="button"
                class="flex items-center gap-1.5 text-xs font-medium text-zinc-200 hover:text-amber-400 transition-colors"
                @click="sections.tasks = !sections.tasks"
              >
                <ChevronDown v-if="sections.tasks" class="w-3.5 h-3.5 text-zinc-500" />
                <ChevronRight v-else class="w-3.5 h-3.5 text-zinc-500" />
                <LayoutGrid class="w-3.5 h-3.5 text-amber-400" />
                <span>任务</span>
                <span class="text-[10px] font-mono text-zinc-500">{{ tasks.length }}</span>
              </button>

              <button
                type="button"
                title="新增任务"
                class="p-1 rounded text-zinc-400 hover:text-amber-400 hover:bg-zinc-800 transition-colors"
                @click="
                  sections.tasks = true;
                  showTaskForm = !showTaskForm
                "
              >
                <Plus class="w-3.5 h-3.5" />
              </button>
            </div>

            <div v-show="sections.tasks" class="p-2.5 space-y-2">
              <form
                v-if="showTaskForm"
                class="space-y-1.5 p-2 rounded-md border border-zinc-800 bg-zinc-900/60"
                @submit.prevent="createTask"
              >
                <Input v-model="newTaskTitle" placeholder="任务标题" class="h-7 text-xs" />
                <div class="flex items-center gap-1.5">
                  <select
                    v-model="newTaskAssignee"
                    class="flex-1 h-7 rounded border border-zinc-800 bg-zinc-950 px-2 text-xs text-zinc-200"
                  >
                    <option value="">未指派</option>
                    <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.display_name }}</option>
                  </select>
                  <Button type="submit" size="sm" class="h-7 px-2.5 text-xs">添加</Button>
                </div>
              </form>

              <div v-if="tasks.length === 0 && !showTaskForm" class="text-[11px] text-zinc-500 py-1 px-0.5">
                暂无任务
              </div>

              <div class="space-y-1.5">
                <div
                  v-for="tk in tasks"
                  :key="tk.id"
                  class="border border-zinc-800/90 rounded-md p-2 text-xs space-y-1.5 bg-zinc-900/40"
                >
                  <div class="font-medium text-zinc-100 leading-snug">{{ tk.title }}</div>
                  <div class="flex items-center justify-between gap-1.5">
                    <span class="text-[11px] text-zinc-500 truncate">
                      {{ agents.find((a) => a.id === tk.assignee_agent_id)?.display_name || '未指派' }}
                    </span>
                    <div class="flex items-center gap-1 shrink-0">
                      <select
                        :value="tk.status"
                        class="h-6 rounded border border-zinc-800 bg-zinc-950 px-1.5 text-[11px] font-mono text-zinc-300"
                        @change="setTaskStatus(tk.id, ($event.target as HTMLSelectElement).value)"
                      >
                        <option value="todo">todo</option>
                        <option value="in_progress">doing</option>
                        <option value="review">review</option>
                        <option value="done">done</option>
                      </select>
                      <button
                        type="button"
                        title="派发执行"
                        class="h-6 px-1.5 rounded bg-zinc-800 hover:bg-amber-500/20 text-zinc-300 hover:text-amber-400 border border-zinc-700/70 transition-colors flex items-center gap-1 text-[11px]"
                        @click="dispatchTask(tk.id)"
                      >
                        <Play class="w-2.5 h-2.5" />
                        派发
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <!-- 3. Files Section -->
          <section>
            <div class="px-3 py-2 flex items-center justify-between bg-zinc-900/40">
              <button
                type="button"
                class="flex items-center gap-1.5 text-xs font-medium text-zinc-200 hover:text-amber-400 transition-colors"
                @click="sections.files = !sections.files"
              >
                <ChevronDown v-if="sections.files" class="w-3.5 h-3.5 text-zinc-500" />
                <ChevronRight v-else class="w-3.5 h-3.5 text-zinc-500" />
                <FolderOpen class="w-3.5 h-3.5 text-amber-400" />
                <span>文件</span>
                <span class="text-[10px] font-mono text-zinc-500">{{ fileEntries.length }}</span>
              </button>

              <button
                v-if="sections.files"
                type="button"
                title="刷新目录"
                class="p-1 rounded text-zinc-400 hover:text-amber-400 hover:bg-zinc-800 transition-colors"
                @click="loadFiles()"
              >
                <RefreshCw class="w-3 h-3" :class="{ 'animate-spin': loadingFiles }" />
              </button>
            </div>

            <div v-show="sections.files" class="p-2.5 space-y-2">
              <select
                v-model="browseDeviceId"
                class="w-full h-7 rounded border border-zinc-800 bg-zinc-900 px-2 text-xs text-zinc-200"
                @change="onDeviceChange"
              >
                <option value="">选择在线设备</option>
                <option v-for="d in devices" :key="d.id" :value="d.id">{{ d.name }} ({{ d.status }})</option>
              </select>

              <form class="flex gap-1.5" @submit.prevent="loadFiles()">
                <Input v-model="browsePath" placeholder="目录路径" class="h-7 text-xs font-mono" />
                <Button type="submit" variant="secondary" size="sm" class="h-7 px-2.5 text-xs shrink-0">
                  打开
                </Button>
              </form>

              <p v-if="fileError" class="text-[11px] text-destructive">{{ fileError }}</p>

              <div v-if="browsePath && fileEntries.length > 0" class="max-h-44 overflow-y-auto border border-zinc-800/80 rounded-md bg-zinc-900/40 divide-y divide-zinc-800/50 text-xs">
                <button
                  v-if="parentBrowsePath"
                  type="button"
                  class="w-full text-left px-2 py-1 hover:bg-zinc-800/70 flex items-center gap-1.5 font-mono text-[11px] text-zinc-400"
                  @click="loadFiles(parentBrowsePath)"
                >
                  <ArrowUp class="w-3 h-3" />
                  <span>..</span>
                </button>
                <button
                  v-for="entry in fileEntries"
                  :key="entry.path"
                  type="button"
                  class="w-full text-left px-2 py-1 hover:bg-zinc-800/70 flex items-center justify-between gap-2 font-mono text-[11px]"
                  @click="openEntry(entry)"
                >
                  <span class="truncate" :class="entry.is_dir ? 'text-amber-300' : 'text-zinc-200'">
                    {{ entry.is_dir ? `${entry.name}/` : entry.name }}
                  </span>
                  <span class="text-zinc-500 text-[10px] shrink-0">
                    {{ entry.is_dir ? '' : `${entry.size}B` }}
                  </span>
                </button>
              </div>

              <div v-if="previewPath" class="border border-zinc-800 rounded-md p-2 space-y-1.5 bg-zinc-950">
                <div class="flex items-center justify-between gap-1.5">
                  <span class="text-[10px] font-mono text-amber-400 truncate">{{ previewPath }}</span>
                  <button
                    type="button"
                    class="p-0.5 rounded text-zinc-500 hover:text-zinc-200"
                    @click="previewPath = ''"
                  >
                    <X class="w-3 h-3" />
                  </button>
                </div>
                <pre class="text-[11px] font-mono overflow-x-auto max-h-48 whitespace-pre-wrap text-zinc-300">{{ previewContent }}</pre>
              </div>
            </div>
          </section>

          <!-- 4. Schedules Section -->
          <section>
            <div class="px-3 py-2 flex items-center justify-between bg-zinc-900/40">
              <button
                type="button"
                class="flex items-center gap-1.5 text-xs font-medium text-zinc-200 hover:text-amber-400 transition-colors"
                @click="sections.schedules = !sections.schedules"
              >
                <ChevronDown v-if="sections.schedules" class="w-3.5 h-3.5 text-zinc-500" />
                <ChevronRight v-else class="w-3.5 h-3.5 text-zinc-500" />
                <Clock class="w-3.5 h-3.5 text-amber-400" />
                <span>定时</span>
                <span class="text-[10px] font-mono text-zinc-500">{{ schedules.length }}</span>
              </button>

              <button
                type="button"
                title="新增定时"
                class="p-1 rounded text-zinc-400 hover:text-amber-400 hover:bg-zinc-800 transition-colors"
                @click="
                  sections.schedules = true;
                  showScheduleForm = !showScheduleForm
                "
              >
                <Plus class="w-3.5 h-3.5" />
              </button>
            </div>

            <div v-show="sections.schedules" class="p-2.5 space-y-2">
              <form
                v-if="showScheduleForm"
                class="space-y-1.5 p-2 rounded-md border border-zinc-800 bg-zinc-900/60"
                @submit.prevent="createSchedule"
              >
                <div class="grid grid-cols-2 gap-1.5">
                  <Input v-model="newSched.name" placeholder="名称" class="h-7 text-xs" />
                  <Input v-model="newSched.cron_expr" placeholder="0 9 * * *" class="h-7 text-xs font-mono" />
                </div>
                <Input v-model="newSched.prompt" placeholder="触发指令" class="h-7 text-xs" />
                <div class="flex items-center gap-1.5">
                  <select
                    v-model="newSched.target_agent_id"
                    class="flex-1 h-7 rounded border border-zinc-800 bg-zinc-950 px-2 text-xs text-zinc-200"
                  >
                    <option value="">默认协调员</option>
                    <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.display_name }}</option>
                  </select>
                  <Button type="submit" size="sm" class="h-7 px-2.5 text-xs">保存</Button>
                </div>
              </form>

              <div v-if="schedules.length === 0 && !showScheduleForm" class="text-[11px] text-zinc-500 py-1 px-0.5">
                暂无定时任务
              </div>

              <div class="space-y-1.5">
                <div
                  v-for="s in schedules"
                  :key="s.id"
                  class="border border-zinc-800/90 rounded-md p-2 text-xs flex items-start justify-between gap-2 bg-zinc-900/40"
                >
                  <div class="space-y-0.5 min-w-0">
                    <div class="flex items-center gap-1.5">
                      <span class="font-medium text-zinc-100 truncate">{{ s.name }}</span>
                      <span class="font-mono text-[10px] px-1 py-0.2 rounded bg-zinc-950 border border-zinc-800 text-amber-400 shrink-0">
                        {{ s.cron_expr }}
                      </span>
                    </div>
                    <div class="text-[11px] text-zinc-400 truncate">{{ s.prompt }}</div>
                  </div>
                  <button
                    type="button"
                    class="p-1 rounded text-zinc-500 hover:text-red-400 transition-colors shrink-0"
                    @click="removeSchedule(s.id)"
                  >
                    <Trash2 class="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </div>
          </section>
        </div>
      </aside>

      <!-- CENTER 3D HEXAGONAL WORKSPACE -->
      <div class="flex-1 p-2.5 bg-[#0a0a0b] flex flex-col min-w-0 min-h-0">
        <HexWorkspace3D
          :agents="agents"
          :selected-agent-id="selectedAgent?.id || null"
          @agent-click="(a) => (selectedAgent = a)"
          @empty-click="openCreateAt"
          @blackboard-click="focusBlackboardSection"
        />
      </div>

      <!-- RIGHT DEDICATED CHAT PANEL (Chat ONLY) -->
      <section
        class="w-96 lg:w-[420px] xl:w-[480px] shrink-0 border-l border-zinc-800/80 flex flex-col min-h-0 bg-zinc-950/85"
      >
        <!-- Dedicated Chat Header -->
        <div class="h-10 px-3.5 border-b border-zinc-800/80 flex items-center justify-between shrink-0 bg-zinc-950">
          <div class="flex items-center gap-2">
            <MessageSquare class="w-3.5 h-3.5 text-amber-400" />
            <span class="text-xs font-semibold text-zinc-100">对话</span>
            <span class="text-[10px] font-mono text-zinc-500">{{ messages.length }}</span>
          </div>
        </div>

        <!-- Selected Agent Strip -->
        <div
          v-if="selectedAgent"
          class="px-3.5 py-2 border-b border-zinc-800/80 bg-zinc-900/60 flex items-center justify-between text-xs shrink-0"
        >
          <div class="flex items-center gap-2 min-w-0">
            <Hexagon class="w-3.5 h-3.5 text-amber-400 shrink-0" />
            <span class="font-medium text-zinc-100 truncate">{{ selectedAgent.display_name }}</span>
            <span class="text-[11px] font-mono text-zinc-400 shrink-0">{{ selectedAgent.provider_id }}</span>
            <Badge :variant="selectedAgent.device_online ? 'default' : 'outline'" class="text-[10px] h-5 shrink-0">
              {{ selectedAgent.runtime_state }}
            </Badge>
          </div>
          <div class="flex items-center gap-1 shrink-0">
            <Button variant="outline" size="sm" class="h-6 px-2 text-xs gap-1" @click="openAgentSkills">
              <BookOpen class="w-3 h-3" /> 技能
            </Button>
            <Button
              v-if="selectedAgent.runtime_state === 'thinking' || selectedAgent.runtime_state === 'tool_running'"
              variant="destructive"
              size="sm"
              class="h-6 px-2 text-xs gap-1"
              @click="cancelTurn(selectedAgent.id)"
            >
              <Square class="w-3 h-3" /> 停止
            </Button>
            <button
              type="button"
              title="删除工位"
              class="p-1 rounded text-zinc-500 hover:text-red-400 transition-colors"
              @click="removeAgent(selectedAgent.id)"
            >
              <Trash2 class="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              title="取消选中"
              class="p-1 rounded text-zinc-500 hover:text-zinc-200 transition-colors"
              @click="selectedAgent = null"
            >
              <X class="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        <!-- Chat Stream -->
        <div ref="chatScrollRef" class="flex-1 overflow-y-auto p-3.5 space-y-2.5">
          <div
            v-if="messages.length === 0 && Object.keys(streamingBuffers).length === 0"
            class="h-full flex items-center justify-center text-xs text-zinc-500"
          >
            暂无对话
          </div>

          <div
            v-for="m in messages"
            :key="m.id"
            class="rounded-md border p-3 text-sm space-y-1.5"
            :class="
              m.sender_type === 'user'
                ? 'border-amber-500/25 bg-amber-500/5'
                : 'border-zinc-800/90 bg-zinc-900/70'
            "
          >
            <div class="flex items-center justify-between text-xs text-zinc-500">
              <span class="font-medium text-zinc-200">{{ m.sender_name }}</span>
              <span v-if="m.meta?.provider_id" class="font-mono text-[11px]">
                {{ m.meta.provider_id }}
              </span>
            </div>
            <details
              v-if="m.meta?.thoughts"
              class="text-xs text-zinc-400 bg-zinc-950/70 rounded p-2 border border-zinc-800/70"
            >
              <summary class="cursor-pointer select-none">思考过程</summary>
              <pre class="whitespace-pre-wrap mt-1.5 font-mono text-[11px]">{{ m.meta.thoughts }}</pre>
            </details>
            <div class="whitespace-pre-wrap leading-relaxed text-zinc-100">{{ m.content }}</div>
          </div>

          <div
            v-for="(buf, aid) in streamingBuffers"
            :key="aid"
            class="rounded-md border border-amber-500/40 p-3 text-sm space-y-1 bg-amber-500/5"
          >
            <div class="text-xs text-amber-400 font-medium flex items-center gap-1.5">
              <span class="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
              {{ agents.find((a) => a.id === aid)?.display_name || 'Agent' }}
            </div>
            <div v-if="buf.thoughts" class="whitespace-pre-wrap text-xs text-zinc-400 font-mono">
              {{ buf.thoughts }}
            </div>
            <div class="whitespace-pre-wrap text-zinc-100">{{ buf.text }}</div>
          </div>
        </div>

        <!-- Chat Composer -->
        <div class="border-t border-zinc-800/80 p-3 space-y-2 shrink-0 bg-zinc-950">
          <div v-if="agents.length" class="flex flex-wrap gap-1">
            <button
              v-for="a in agents"
              :key="a.id"
              type="button"
              class="text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-300 hover:border-amber-500/40 hover:text-amber-300 transition-colors"
              @click="insertMention(a.slug)"
            >
              @{{ a.slug }}
            </button>
          </div>
          <form class="flex gap-2" @submit.prevent="sendMessage">
            <Input v-model="chatInput" placeholder="输入指令，支持 @工位" class="h-8 text-xs" />
            <Button type="submit" size="sm" class="h-8 px-3 text-xs gap-1 shrink-0">
              <Send class="w-3.5 h-3.5" /> 发送
            </Button>
          </form>
        </div>
      </section>
    </div>

    <!-- Add Agent Dialog -->
    <Dialog v-model:open="addDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>新增工位 ({{ newAgent.hex_q }}, {{ newAgent.hex_r }})</DialogTitle>
        </DialogHeader>
        <div class="grid gap-3 py-1 text-xs">
          <div class="grid grid-cols-2 gap-3">
            <div class="space-y-1">
              <Label class="text-xs">名称</Label>
              <Input v-model="newAgent.display_name" placeholder="架构师 Claude" />
            </div>
            <div class="space-y-1">
              <Label class="text-xs">标识 (slug)</Label>
              <Input v-model="newAgent.slug" placeholder="architect" class="font-mono" />
            </div>
          </div>
          <div class="space-y-1">
            <Label class="text-xs">设备</Label>
            <select
              v-model="newAgent.device_id"
              class="w-full h-9 rounded-md border border-zinc-800 bg-zinc-900 px-3 text-xs text-zinc-100"
            >
              <option value="">不绑定</option>
              <option v-for="d in devices" :key="d.id" :value="d.id">{{ d.name }} ({{ d.status }})</option>
            </select>
          </div>
          <div class="grid grid-cols-2 gap-3">
            <div class="space-y-1">
              <Label class="text-xs">Agent 产品</Label>
              <select
                v-model="newAgent.provider_id"
                class="w-full h-9 rounded-md border border-zinc-800 bg-zinc-900 px-3 text-xs text-zinc-100"
              >
                <option v-for="p in availableProviders" :key="p.provider_id" :value="p.provider_id">
                  {{ p.display_name }} ({{ p.available ? '就绪' : '未就绪' }})
                </option>
                <option v-if="availableProviders.length === 0" value="claude">Claude</option>
                <option v-if="availableProviders.length === 0" value="codex">Codex</option>
                <option v-if="availableProviders.length === 0" value="antigravity">Antigravity</option>
              </select>
            </div>
            <div class="space-y-1">
              <Label class="text-xs">通道</Label>
              <select
                v-model="newAgent.driver_id"
                class="w-full h-9 rounded-md border border-zinc-800 bg-zinc-900 px-3 text-xs text-zinc-100"
              >
                <option value="">自动</option>
                <option v-for="dr in selectedProviderObj?.drivers || []" :key="dr.driver_id" :value="dr.driver_id">
                  {{ dr.driver_id }} ({{ dr.status }})
                </option>
              </select>
            </div>
          </div>
          <div class="space-y-1">
            <Label class="text-xs">工作目录</Label>
            <Input v-model="newAgent.working_dir" placeholder="/Users/you/workspace/project" class="font-mono" />
          </div>
          <div class="space-y-1">
            <Label class="text-xs">系统提示词</Label>
            <Textarea v-model="newAgent.system_prompt" rows="3" placeholder="角色职责与约束" />
          </div>
        </div>
        <DialogFooter>
          <Button size="sm" :disabled="!newAgent.slug.trim() || !newAgent.display_name.trim()" @click="submitNewAgent">
            创建
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Agent Skills Dialog -->
    <Dialog v-model:open="skillDialogOpen">
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>技能装配 ({{ selectedAgent?.display_name }})</DialogTitle>
        </DialogHeader>
        <div class="space-y-2 py-1">
          <div
            v-for="sk in allSkills"
            :key="sk.id"
            class="flex items-center justify-between border border-zinc-800 rounded-md p-2.5 text-xs bg-zinc-900/50"
          >
            <div>
              <div class="font-medium text-zinc-100">{{ sk.name }}</div>
              <div class="text-[11px] text-zinc-500 font-mono">
                {{ sk.slug }}
                <span v-if="agentSkills.find((b) => b.skill_id === sk.id)" class="text-amber-400 ml-1">
                  {{ agentSkills.find((b) => b.skill_id === sk.id)?.sync_status }}
                </span>
              </div>
            </div>
            <Button
              size="sm"
              class="h-7 text-xs"
              :variant="agentSkills.some((b) => b.skill_id === sk.id) ? 'secondary' : 'default'"
              @click="toggleSkill(sk.id)"
            >
              {{ agentSkills.some((b) => b.skill_id === sk.id) ? '卸载' : '装配' }}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  </div>
</template>
