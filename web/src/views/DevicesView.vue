<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Cpu, Plus, RefreshCw, Trash2, Copy, Check, Terminal } from 'lucide-vue-next'
import { api } from '@/services/api'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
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
  DialogTrigger,
} from '@/components/ui/dialog'

interface DriverReport {
  driver_id: string
  driver_kind: string
  available: boolean
  status: string
  version: string
  detail: string
  models: string[]
  capabilities: Record<string, boolean>
}

interface ProviderReport {
  provider_id: string
  display_name: string
  description: string
  skill_dir_rel: string
  available: boolean
  preferred_driver_id: string | null
  drivers: DriverReport[]
}

interface DeviceItem {
  id: string
  name: string
  hostname: string
  os_type: string
  arch: string
  bridge_version: string
  status: string
  last_seen_at: string | null
  allowed_roots: string[]
  providers_report: ProviderReport[]
  notes: string
}

const { t } = useI18n()
const devices = ref<DeviceItem[]>([])
const loading = ref(false)
const createOpen = ref(false)
const newName = ref('')
const newNotes = ref('')
const pairCommand = ref('')
const copied = ref(false)
const createError = ref('')

async function loadDevices() {
  loading.value = true
  try {
    const { data } = await api.get('/devices')
    devices.value = data.items || []
  } finally {
    loading.value = false
  }
}

async function createDevice() {
  createError.value = ''
  try {
    const { data } = await api.post('/devices', {
      name: newName.value,
      notes: newNotes.value,
    })
    pairCommand.value = data.pair_command
    newName.value = ''
    newNotes.value = ''
    await loadDevices()
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    createError.value = msg || '创建设备失败'
  }
}

async function refreshProbe(id: string) {
  await api.post(`/devices/${id}/refresh-probe`)
  setTimeout(loadDevices, 800)
}

async function removeDevice(id: string) {
  await api.delete(`/devices/${id}`)
  await loadDevices()
}

async function copyPair() {
  if (!pairCommand.value) return
  await navigator.clipboard.writeText(pairCommand.value)
  copied.value = true
  setTimeout(() => {
    copied.value = false
  }, 1500)
}

onMounted(loadDevices)
</script>

<template>
  <div class="max-w-6xl mx-auto w-full p-6 space-y-6">
    <div class="flex items-center justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight">{{ t('nav.devices') }}</h1>
        <p class="text-sm text-muted-foreground">
          管理连接到工作台的个人电脑 `bee-bridge` 节点与宿主机个人 Agent 通道能力
        </p>
      </div>
      <div class="flex items-center gap-2">
        <Button variant="outline" size="sm" @click="loadDevices" :disabled="loading" class="gap-1.5">
          <RefreshCw class="w-4 h-4" :class="{ 'animate-spin': loading }" />
          {{ t('common.refresh') }}
        </Button>
        <Dialog v-model:open="createOpen">
          <DialogTrigger as-child>
            <Button size="sm" class="gap-1.5" @click="pairCommand = ''">
              <Plus class="w-4 h-4" />
              添加设备
            </Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>注册个人电脑 Bridge 设备</DialogTitle>
              <DialogDescription>
                生成一次性配对命令，在目标电脑终端运行后即可通过出站隧道接入赛博办公室。
              </DialogDescription>
            </DialogHeader>
            <div v-if="!pairCommand" class="space-y-4 py-2">
              <div class="space-y-2">
                <Label>设备名称</Label>
                <Input v-model="newName" placeholder="例如 macmini-home" />
              </div>
              <div class="space-y-2">
                <Label>备注（可选）</Label>
                <Input v-model="newNotes" placeholder="例如 家里的 Mac mini" />
              </div>
              <p v-if="createError" class="text-sm text-destructive">{{ createError }}</p>
            </div>
            <div v-else class="space-y-3 py-2">
              <div class="flex items-center gap-2 text-sm font-medium">
                <Terminal class="w-4 h-4 text-primary" />
                请在目标电脑运行以下配对命令
              </div>
              <pre class="p-3 rounded-md bg-muted text-xs overflow-x-auto whitespace-pre-wrap break-all">{{ pairCommand }}</pre>
              <Button variant="secondary" size="sm" @click="copyPair" class="gap-1.5">
                <Check v-if="copied" class="w-4 h-4" />
                <Copy v-else class="w-4 h-4" />
                {{ copied ? '已复制' : '复制命令' }}
              </Button>
            </div>
            <DialogFooter>
              <Button v-if="!pairCommand" @click="createDevice" :disabled="!newName.trim()">生成配对 Token</Button>
              <Button v-else variant="outline" @click="createOpen = false">完成</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </div>

    <div v-if="devices.length === 0" class="border border-dashed rounded-xl p-10 text-center text-sm text-muted-foreground">
      暂无已注册设备。点击右上角「添加设备」并在你的电脑上启动 `bee-bridge`。
    </div>

    <div class="grid gap-4">
      <Card v-for="dev in devices" :key="dev.id">
        <CardHeader class="flex flex-row items-start justify-between space-y-0 pb-3">
          <div class="space-y-1">
            <div class="flex items-center gap-2.5">
              <Cpu class="w-5 h-5 text-primary" />
              <CardTitle class="text-lg">{{ dev.name }}</CardTitle>
              <Badge :variant="dev.status === 'online' ? 'default' : 'secondary'">
                {{ dev.status === 'online' ? t('common.online') : t('common.offline') }}
              </Badge>
            </div>
            <CardDescription>
              {{ dev.hostname || '-' }} / {{ dev.os_type || '-' }} {{ dev.arch || '' }}
              <span v-if="dev.allowed_roots.length"> | 授权目录: {{ dev.allowed_roots.join(', ') }}</span>
            </CardDescription>
          </div>
          <div class="flex items-center gap-2">
            <Button
              v-if="dev.status === 'online'"
              variant="outline"
              size="sm"
              @click="refreshProbe(dev.id)"
              class="gap-1.5"
            >
              <RefreshCw class="w-3.5 h-3.5" />
              重新探测
            </Button>
            <Button variant="ghost" size="sm" @click="removeDevice(dev.id)" class="text-destructive">
              <Trash2 class="w-4 h-4" />
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          <div v-if="dev.providers_report.length === 0" class="text-sm text-muted-foreground">
            等待设备上线并上报可用个人 Agent 通道探测结果...
          </div>
          <div v-else class="grid md:grid-cols-3 gap-3">
            <div
              v-for="p in dev.providers_report"
              :key="p.provider_id"
              class="rounded-lg border p-3 space-y-2 bg-muted/20"
            >
              <div class="flex items-center justify-between">
                <span class="font-medium text-sm">{{ p.display_name }}</span>
                <Badge :variant="p.available ? 'default' : 'outline'">
                  {{ p.available ? '就绪' : '未就绪' }}
                </Badge>
              </div>
              <div class="space-y-1">
                <div
                  v-for="d in p.drivers"
                  :key="d.driver_id"
                  class="text-xs flex items-center justify-between gap-2 text-muted-foreground"
                >
                  <span class="truncate">{{ d.driver_id }} ({{ d.driver_kind }})</span>
                  <span :class="d.available ? 'text-emerald-600 font-medium' : ''">
                    {{ d.status }}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  </div>
</template>
