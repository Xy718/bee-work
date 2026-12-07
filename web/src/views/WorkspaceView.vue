<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft,
  BookOpen,
  Bot,
  Clock,
  FileText,
  FolderOpen,
  LayoutGrid,
  MessageSquare,
  Play,
  Plus,
  Save,
  Send,
  Sparkles,
  Square,
  Trash2,
} from 'lucide-vue-next'
import { api, getStoredToken } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import HexWorkspace3D, { type WorkspaceAgentItem } from '@/components/hex3d/HexWorkspace3D.vue'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  Dialog,
  DialogContent,
  DialogDescription,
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
const activeTab = ref('chat')
const chatInput = ref('')
const streamingBuffers = ref<Record<string, { text: string; thoughts: string }>>({})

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

// Schedules
const schedules = ref<ScheduleItem[]>([])
const newSched = ref({ name: '', cron_expr: '0 9 * * *', prompt: '', target_agent_id: '' })

// Skills modal for selected agent
const skillDialogOpen = ref(false)
const allSkills = ref<SkillSummary[]>([])
const agentSkills = ref<AgentSkillBinding[]>([])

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

let eventSource: EventSource | null = null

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
    if (bound && bound.device_id) {
      browseDeviceId.value = bound.device_id
      browsePath.value = bound.working_dir || ''
    }
  }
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
  })
  eventSource.addEventListener('blackboard.updated', (ev) => {
    const parsed = JSON.parse((ev as MessageEvent).data)
    blackboardText.value = parsed.data.content
    blackboardVersion.value = parsed.data.version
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
  activeTab.value = 'chat'
}

async function loadFiles(targetPath?: string) {
  if (!browseDeviceId.value) return
  const pathToUse = targetPath ?? browsePath.value
  if (!pathToUse) return
  fileError.value = ''
  try {
    const { data } = await api.get(`/workspaces/${workspaceId.value}/files`, {
      params: { device_id: browseDeviceId.value, path: pathToUse },
    })
    browsePath.value = data.path
    fileEntries.value = data.entries || []
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    fileError.value = msg || '目录读取失败'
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

watch(activeTab, (tab) => {
  if (tab === 'files' && browseDeviceId.value && browsePath.value && fileEntries.value.length === 0) {
    loadFiles()
  }
})

onMounted(async () => {
  await loadWorkspace()
  await connectSse()
})

onUnmounted(() => {
  eventSource?.close()
})
</script>

<template>
  <div class="flex-1 flex flex-col h-[calc(100vh-3.5rem)] overflow-hidden">
    <div class="h-12 border-b px-4 flex items-center justify-between bg-card shrink-0">
      <div class="flex items-center gap-3">
        <Button variant="ghost" size="sm" @click="router.push('/')" class="gap-1">
          <ArrowLeft class="w-4 h-4" /> 返回
        </Button>
        <span class="font-semibold text-sm">{{ workspaceName || '赛博办公室' }}</span>
        <Badge variant="outline">{{ agents.length }} 工位</Badge>
      </div>
      <Button size="sm" @click="openCreateAt({ q: 1, r: 0 })" class="gap-1.5">
        <Plus class="w-4 h-4" /> 添加 AI 员工
      </Button>
    </div>

    <div class="flex-1 grid lg:grid-cols-[1.2fr_1fr] min-h-0">
      <div class="p-3 bg-slate-950/95 flex flex-col min-h-0">
        <HexWorkspace3D
          :agents="agents"
          :selected-agent-id="selectedAgent?.id || null"
          @agent-click="(a) => (selectedAgent = a)"
          @empty-click="openCreateAt"
          @blackboard-click="activeTab = 'blackboard'"
        />
      </div>

      <div class="border-l flex flex-col min-h-0 bg-background">
        <Tabs v-model="activeTab" class="flex-1 flex flex-col min-h-0">
          <div class="border-b px-3 pt-2 shrink-0">
            <TabsList class="w-full justify-start">
              <TabsTrigger value="chat" class="gap-1.5 text-xs">
                <MessageSquare class="w-3.5 h-3.5" /> 群聊
              </TabsTrigger>
              <TabsTrigger value="blackboard" class="gap-1.5 text-xs">
                <FileText class="w-3.5 h-3.5" /> 黑板
              </TabsTrigger>
              <TabsTrigger value="tasks" class="gap-1.5 text-xs">
                <LayoutGrid class="w-3.5 h-3.5" /> 看板
              </TabsTrigger>
              <TabsTrigger value="files" class="gap-1.5 text-xs">
                <FolderOpen class="w-3.5 h-3.5" /> 文件
              </TabsTrigger>
              <TabsTrigger value="schedules" class="gap-1.5 text-xs">
                <Clock class="w-3.5 h-3.5" /> 巡检
              </TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="chat" class="flex-1 flex flex-col min-h-0 m-0">
            <div v-if="selectedAgent" class="px-4 py-2 border-b bg-muted/30 flex items-center justify-between text-xs">
              <div class="flex items-center gap-2">
                <Bot class="w-4 h-4 text-primary" />
                <span class="font-medium">{{ selectedAgent.display_name }}</span>
                <Badge variant="secondary">{{ selectedAgent.provider_id }}</Badge>
                <Badge :variant="selectedAgent.device_online ? 'default' : 'outline'">
                  {{ selectedAgent.runtime_state }}
                </Badge>
              </div>
              <div class="flex items-center gap-1">
                <Button variant="outline" size="sm" @click="openAgentSkills" class="h-7 px-2 text-xs gap-1">
                  <BookOpen class="w-3 h-3" /> 技能
                </Button>
                <Button
                  v-if="selectedAgent.runtime_state === 'thinking' || selectedAgent.runtime_state === 'tool_running'"
                  variant="destructive"
                  size="sm"
                  @click="cancelTurn(selectedAgent.id)"
                  class="h-7 px-2 text-xs gap-1"
                >
                  <Square class="w-3 h-3" /> 停止
                </Button>
                <Button variant="ghost" size="sm" @click="removeAgent(selectedAgent.id)" class="h-7 px-2 text-destructive">
                  <Trash2 class="w-3.5 h-3.5" />
                </Button>
              </div>
            </div>

            <div class="flex-1 overflow-y-auto p-4 space-y-3">
              <div v-for="m in messages" :key="m.id" class="rounded-lg border p-3 text-sm space-y-1 bg-card">
                <div class="flex items-center justify-between text-xs text-muted-foreground">
                  <span class="font-medium text-foreground">{{ m.sender_name }}</span>
                  <span v-if="m.meta?.provider_id">{{ m.meta.provider_id }} / {{ m.meta.driver_id || 'auto' }}</span>
                </div>
                <details v-if="m.meta?.thoughts" class="text-xs text-muted-foreground bg-muted/40 rounded p-2">
                  <summary class="cursor-pointer">思考过程</summary>
                  <pre class="whitespace-pre-wrap mt-1">{{ m.meta.thoughts }}</pre>
                </details>
                <div class="whitespace-pre-wrap leading-relaxed">{{ m.content }}</div>
              </div>

              <div
                v-for="(buf, aid) in streamingBuffers"
                :key="aid"
                class="rounded-lg border border-primary/40 p-3 text-sm space-y-1 bg-primary/5"
              >
                <div class="text-xs text-primary font-medium flex items-center gap-1.5">
                  <Sparkles class="w-3.5 h-3.5 animate-pulse" />
                  {{ agents.find((a) => a.id === aid)?.display_name || 'Agent' }} 正在输出...
                </div>
                <div class="whitespace-pre-wrap text-xs text-muted-foreground" v-if="buf.thoughts">{{ buf.thoughts }}</div>
                <div class="whitespace-pre-wrap">{{ buf.text }}</div>
              </div>
            </div>

            <div class="border-t p-3 space-y-2 shrink-0 bg-card">
              <div class="flex flex-wrap gap-1.5">
                <button
                  v-for="a in agents"
                  :key="a.id"
                  type="button"
                  @click="insertMention(a.slug)"
                  class="text-xs px-2 py-0.5 rounded bg-muted hover:bg-accent transition-colors"
                >
                  @{{ a.slug }}
                </button>
              </div>
              <form @submit.prevent="sendMessage" class="flex gap-2">
                <Input v-model="chatInput" placeholder="输入指令或 @指定员工，例如 @coder 请检查测试" />
                <Button type="submit" size="sm" class="gap-1.5 shrink-0">
                  <Send class="w-4 h-4" /> 发送
                </Button>
              </form>
            </div>
          </TabsContent>

          <TabsContent value="blackboard" class="flex-1 flex flex-col min-h-0 m-0 p-4 space-y-3">
            <div class="flex items-center justify-between">
              <span class="text-xs text-muted-foreground">版本号 v{{ blackboardVersion }}（所有 AI 员工执行前自动读取）</span>
              <Button size="sm" @click="saveBlackboard" :disabled="savingBb" class="gap-1.5">
                <Save class="w-3.5 h-3.5" /> 保存黑板
              </Button>
            </div>
            <Textarea v-model="blackboardText" class="flex-1 font-mono text-xs min-h-[300px]" />
          </TabsContent>

          <TabsContent value="tasks" class="flex-1 flex flex-col min-h-0 m-0 p-4 space-y-3 overflow-y-auto">
            <form @submit.prevent="createTask" class="flex gap-2">
              <Input v-model="newTaskTitle" placeholder="新增协作任务标题" />
              <select v-model="newTaskAssignee" class="h-9 rounded-md border bg-background px-2 text-xs">
                <option value="">未指派</option>
                <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.display_name }}</option>
              </select>
              <Button type="submit" size="sm">添加</Button>
            </form>
            <div class="space-y-2">
              <div v-for="tk in tasks" :key="tk.id" class="border rounded-lg p-3 text-sm flex items-center justify-between gap-2">
                <div class="space-y-1">
                  <div class="font-medium">{{ tk.title }}</div>
                  <div class="text-xs text-muted-foreground flex items-center gap-2">
                    <Badge variant="outline">{{ tk.status }}</Badge>
                    <span v-if="tk.assignee_agent_id">
                      指派: {{ agents.find((a) => a.id === tk.assignee_agent_id)?.display_name || '-' }}
                    </span>
                  </div>
                </div>
                <div class="flex items-center gap-1">
                  <select
                    :value="tk.status"
                    @change="setTaskStatus(tk.id, ($event.target as HTMLSelectElement).value)"
                    class="h-7 rounded border bg-background px-1.5 text-xs"
                  >
                    <option value="todo">todo</option>
                    <option value="in_progress">in_progress</option>
                    <option value="review">review</option>
                    <option value="done">done</option>
                  </select>
                  <Button size="sm" variant="secondary" @click="dispatchTask(tk.id)" class="h-7 px-2 text-xs gap-1">
                    <Play class="w-3 h-3" /> 派发
                  </Button>
                </div>
              </div>
            </div>
          </TabsContent>

          <TabsContent value="files" class="flex-1 flex flex-col min-h-0 m-0 p-4 space-y-3 overflow-y-auto">
            <div class="flex gap-2">
              <select v-model="browseDeviceId" class="h-9 rounded-md border bg-background px-2 text-xs">
                <option value="">选择在线设备</option>
                <option v-for="d in devices" :key="d.id" :value="d.id">{{ d.name }} ({{ d.status }})</option>
              </select>
              <Input v-model="browsePath" placeholder="输入设备授权目录路径" class="text-xs" />
              <Button size="sm" @click="loadFiles()">浏览</Button>
            </div>
            <p v-if="fileError" class="text-xs text-destructive">{{ fileError }}</p>
            <div class="grid gap-1 text-xs">
              <button
                v-for="entry in fileEntries"
                :key="entry.path"
                type="button"
                @click="openEntry(entry)"
                class="text-left px-2.5 py-1.5 rounded hover:bg-muted flex items-center justify-between"
              >
                <span class="truncate">{{ entry.is_dir ? '[DIR] ' : '' }}{{ entry.name }}</span>
                <span class="text-muted-foreground">{{ entry.is_dir ? '' : `${entry.size} B` }}</span>
              </button>
            </div>
            <div v-if="previewPath" class="border rounded-lg p-3 space-y-1 bg-muted/30">
              <div class="text-xs font-mono text-muted-foreground truncate">{{ previewPath }}</div>
              <pre class="text-xs overflow-x-auto max-h-60 whitespace-pre-wrap">{{ previewContent }}</pre>
            </div>
          </TabsContent>

          <TabsContent value="schedules" class="flex-1 flex flex-col min-h-0 m-0 p-4 space-y-3 overflow-y-auto">
            <form @submit.prevent="createSchedule" class="space-y-2 border rounded-lg p-3 bg-muted/20">
              <div class="grid grid-cols-2 gap-2">
                <Input v-model="newSched.name" placeholder="巡检名称，如每日代码巡检" class="text-xs" />
                <Input v-model="newSched.cron_expr" placeholder="Cron 如 0 9 * * *" class="text-xs font-mono" />
              </div>
              <div class="flex gap-2">
                <Input v-model="newSched.prompt" placeholder="定时触发指令" class="text-xs" />
                <select v-model="newSched.target_agent_id" class="h-9 rounded-md border bg-background px-2 text-xs">
                  <option value="">默认协调员</option>
                  <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.display_name }}</option>
                </select>
                <Button type="submit" size="sm">新增</Button>
              </div>
            </form>
            <div class="space-y-2">
              <div v-for="s in schedules" :key="s.id" class="border rounded-lg p-3 text-xs flex items-center justify-between">
                <div class="space-y-1">
                  <div class="font-medium text-sm">{{ s.name }} <span class="font-mono text-xs text-muted-foreground">({{ s.cron_expr }})</span></div>
                  <div class="text-muted-foreground">{{ s.prompt }}</div>
                </div>
                <Button variant="ghost" size="sm" @click="removeSchedule(s.id)" class="text-destructive">
                  <Trash2 class="w-4 h-4" />
                </Button>
              </div>
            </div>
          </TabsContent>
        </Tabs>
      </div>
    </div>

    <Dialog v-model:open="addDialogOpen">
      <DialogContent class="max-w-lg">
        <DialogHeader>
          <DialogTitle>添加 AI 员工工位 ({{ newAgent.hex_q }}, {{ newAgent.hex_r }})</DialogTitle>
          <DialogDescription>从在线电脑设备中选择个人 Agent 产品并绑定本地工作目录。</DialogDescription>
        </DialogHeader>
        <div class="grid gap-3 py-2 text-sm">
          <div class="grid grid-cols-2 gap-3">
            <div class="space-y-1">
              <Label>显示名称</Label>
              <Input v-model="newAgent.display_name" placeholder="例如 架构师 Claude" />
            </div>
            <div class="space-y-1">
              <Label>唯一标识 (slug)</Label>
              <Input v-model="newAgent.slug" placeholder="例如 architect" />
            </div>
          </div>
          <div class="space-y-1">
            <Label>绑定设备 (bee-bridge)</Label>
            <select v-model="newAgent.device_id" class="w-full h-9 rounded-md border bg-background px-3 text-sm">
              <option value="">暂不绑定设备</option>
              <option v-for="d in devices" :key="d.id" :value="d.id">{{ d.name }} ({{ d.status }})</option>
            </select>
          </div>
          <div class="grid grid-cols-2 gap-3">
            <div class="space-y-1">
              <Label>个人 Agent 产品</Label>
              <select v-model="newAgent.provider_id" class="w-full h-9 rounded-md border bg-background px-3 text-sm">
                <option v-for="p in availableProviders" :key="p.provider_id" :value="p.provider_id">
                  {{ p.display_name }} ({{ p.available ? '就绪' : '未就绪' }})
                </option>
                <option v-if="availableProviders.length === 0" value="claude">Claude</option>
                <option v-if="availableProviders.length === 0" value="codex">Codex</option>
                <option v-if="availableProviders.length === 0" value="antigravity">Antigravity</option>
              </select>
            </div>
            <div class="space-y-1">
              <Label>指定 Driver 通道（可选）</Label>
              <select v-model="newAgent.driver_id" class="w-full h-9 rounded-md border bg-background px-3 text-sm">
                <option value="">自动选择可用通道</option>
                <option v-for="dr in selectedProviderObj?.drivers || []" :key="dr.driver_id" :value="dr.driver_id">
                  {{ dr.driver_id }} ({{ dr.status }})
                </option>
              </select>
            </div>
          </div>
          <div class="space-y-1">
            <Label>本地工作目录 (working_dir)</Label>
            <Input v-model="newAgent.working_dir" placeholder="/Users/you/workspace/project" />
          </div>
          <div class="space-y-1">
            <Label>角色设定 (System Prompt)</Label>
            <Textarea v-model="newAgent.system_prompt" rows="3" placeholder="描述该员工的职责、输出风格与协作边界" />
          </div>
        </div>
        <DialogFooter>
          <Button @click="submitNewAgent" :disabled="!newAgent.slug.trim() || !newAgent.display_name.trim()">创建工位</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="skillDialogOpen">
      <DialogContent>
        <DialogHeader>
          <DialogTitle>工位技能装配 ({{ selectedAgent?.display_name }})</DialogTitle>
          <DialogDescription>勾选技能后将自动同步至该设备工作目录的原生技能路径。</DialogDescription>
        </DialogHeader>
        <div class="space-y-2 py-2">
          <div v-for="sk in allSkills" :key="sk.id" class="flex items-center justify-between border rounded-lg p-2.5 text-sm">
            <div>
              <div class="font-medium">{{ sk.name }}</div>
              <div class="text-xs text-muted-foreground font-mono">
                {{ sk.slug }}
                <span v-if="agentSkills.find((b) => b.skill_id === sk.id)">
                  ({{ agentSkills.find((b) => b.skill_id === sk.id)?.sync_status }})
                </span>
              </div>
            </div>
            <Button
              size="sm"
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
