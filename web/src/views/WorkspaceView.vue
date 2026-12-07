<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft,
  Bot,
  FolderOpen,
  LayoutGrid,
  MessageSquare,
  Plus,
  Send,
  Square,
  Trash2,
  Clock,
  FileText,
  Sparkles,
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
  const [wsResp, msgResp, devResp] = await Promise.all([
    api.get(`/workspaces/${workspaceId.value}`),
    api.get(`/workspaces/${workspaceId.value}/messages`),
    api.get('/devices'),
  ])
  workspaceName.value = wsResp.data.name
  agents.value = wsResp.data.agents || []
  messages.value = msgResp.data.items || []
  devices.value = devResp.data.items || []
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
          <ArrowLeft class="w-4 h-4" />
          返回
        </Button>
        <span class="font-semibold text-sm">{{ workspaceName || '赛博办公室' }}</span>
        <Badge variant="outline">{{ agents.length }} 工位</Badge>
      </div>
      <Button size="sm" @click="openCreateAt({ q: 1, r: 0 })" class="gap-1.5">
        <Plus class="w-4 h-4" />
        添加 AI 员工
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
                <MessageSquare class="w-3.5 h-3.5" /> 群聊协同
              </TabsTrigger>
              <TabsTrigger value="blackboard" class="gap-1.5 text-xs">
                <FileText class="w-3.5 h-3.5" /> 共享黑板
              </TabsTrigger>
              <TabsTrigger value="tasks" class="gap-1.5 text-xs">
                <LayoutGrid class="w-3.5 h-3.5" /> 任务看板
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

          <TabsContent value="blackboard" class="p-4 text-sm text-muted-foreground">
            共享黑板模块将在下一步接入完整编辑与实时同步。
          </TabsContent>
          <TabsContent value="tasks" class="p-4 text-sm text-muted-foreground">
            任务看板模块将在下一步接入。
          </TabsContent>
          <TabsContent value="files" class="p-4 text-sm text-muted-foreground">
            经由 Bridge 代理的本地工作目录浏览器将在下一步接入。
          </TabsContent>
          <TabsContent value="schedules" class="p-4 text-sm text-muted-foreground">
            定时巡检面板将在下一步接入。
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
              <option v-for="d in devices" :key="d.id" :value="d.id">
                {{ d.name }} ({{ d.status }})
              </option>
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
                <option
                  v-for="dr in selectedProviderObj?.drivers || []"
                  :key="dr.driver_id"
                  :value="dr.driver_id"
                >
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
          <Button @click="submitNewAgent" :disabled="!newAgent.slug.trim() || !newAgent.display_name.trim()">
            创建工位
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
