<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Check, Copy, Cpu, Plus, RefreshCw, Terminal, Trash2 } from 'lucide-vue-next'
import { api } from '@/services/api'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Dialog,
  DialogContent,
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

const onlineCount = computed(() => devices.value.filter((d) => d.status === 'online').length)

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
    createError.value = msg || '创建失败'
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
  <div class="max-w-5xl mx-auto w-full p-6 space-y-5">
    <div class="flex items-center justify-between gap-4">
      <div class="flex items-center gap-2.5">
        <h1 class="text-lg font-semibold tracking-tight text-zinc-100">{{ t('nav.devices') }}</h1>
        <span class="text-xs font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ onlineCount }} / {{ devices.length }} 在线
        </span>
      </div>

      <div class="flex items-center gap-2">
        <Button variant="outline" size="sm" :disabled="loading" class="h-8 text-xs gap-1.5" @click="loadDevices">
          <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loading }" />
          {{ t('common.refresh') }}
        </Button>

        <Dialog v-model:open="createOpen">
          <DialogTrigger as-child>
            <Button size="sm" class="h-8 text-xs gap-1.5" @click="pairCommand = ''">
              <Plus class="w-3.5 h-3.5" />
              添加设备
            </Button>
          </DialogTrigger>
          <DialogContent class="sm:max-w-md">
            <DialogHeader>
              <DialogTitle>添加设备</DialogTitle>
            </DialogHeader>
            <div v-if="!pairCommand" class="space-y-3 py-1">
              <div class="space-y-1.5">
                <Label class="text-xs">名称</Label>
                <Input v-model="newName" placeholder="macmini" />
              </div>
              <div class="space-y-1.5">
                <Label class="text-xs">备注（可选）</Label>
                <Input v-model="newNotes" placeholder="办公主机" />
              </div>
              <p v-if="createError" class="text-xs text-destructive">{{ createError }}</p>
            </div>
            <div v-else class="space-y-3 py-1">
              <div class="flex items-center gap-1.5 text-xs font-medium text-amber-400">
                <Terminal class="w-3.5 h-3.5" />
                终端执行配对命令
              </div>
              <pre class="p-3 rounded-md bg-zinc-950 border border-zinc-800 text-xs font-mono overflow-x-auto whitespace-pre-wrap break-all text-zinc-200">{{ pairCommand }}</pre>
              <Button variant="secondary" size="sm" class="h-8 text-xs gap-1.5" @click="copyPair">
                <Check v-if="copied" class="w-3.5 h-3.5 text-emerald-400" />
                <Copy v-else class="w-3.5 h-3.5" />
                {{ copied ? '已复制' : '复制' }}
              </Button>
            </div>
            <DialogFooter>
              <Button v-if="!pairCommand" size="sm" :disabled="!newName.trim()" @click="createDevice">
                生成配对命令
              </Button>
              <Button v-else variant="outline" size="sm" @click="createOpen = false">完成</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </div>

    <div
      v-if="devices.length === 0"
      class="border border-dashed border-zinc-800 rounded-lg p-10 text-center text-xs text-zinc-500"
    >
      暂无设备
    </div>

    <div class="grid gap-3.5">
      <div
        v-for="dev in devices"
        :key="dev.id"
        class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3.5"
      >
        <div class="flex items-start justify-between gap-4">
          <div class="space-y-1">
            <div class="flex items-center gap-2">
              <span
                class="w-2 h-2 rounded-full"
                :class="dev.status === 'online' ? 'bg-emerald-500' : 'bg-zinc-600'"
              />
              <Cpu class="w-4 h-4 text-amber-400" />
              <span class="font-semibold text-sm text-zinc-100">{{ dev.name }}</span>
              <span class="text-[11px] font-mono text-zinc-500">
                {{ dev.hostname || '-' }} / {{ dev.os_type || '-' }} {{ dev.arch || '' }}
              </span>
            </div>

            <div v-if="dev.allowed_roots.length" class="flex flex-wrap gap-1.5 pt-0.5">
              <span
                v-for="root in dev.allowed_roots"
                :key="root"
                class="text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-zinc-400"
              >
                {{ root }}
              </span>
            </div>
          </div>

          <div class="flex items-center gap-1.5">
            <Button
              v-if="dev.status === 'online'"
              variant="outline"
              size="sm"
              class="h-7 px-2.5 text-xs gap-1"
              @click="refreshProbe(dev.id)"
            >
              <RefreshCw class="w-3 h-3" />
              探测
            </Button>
            <button
              type="button"
              class="p-1.5 rounded text-zinc-500 hover:text-red-400 hover:bg-red-950/30 transition-colors"
              @click="removeDevice(dev.id)"
            >
              <Trash2 class="w-4 h-4" />
            </button>
          </div>
        </div>

        <div v-if="dev.providers_report.length" class="grid md:grid-cols-3 gap-2.5">
          <div
            v-for="p in dev.providers_report"
            :key="p.provider_id"
            class="rounded-md border border-zinc-800/90 p-3 space-y-2 bg-zinc-950/60"
          >
            <div class="flex items-center justify-between">
              <span class="font-medium text-xs text-zinc-200">{{ p.display_name }}</span>
              <span
                class="text-[10px] font-mono px-1.5 py-0.5 rounded"
                :class="
                  p.available
                    ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                    : 'bg-zinc-900 text-zinc-500 border border-zinc-800'
                "
              >
                {{ p.available ? '就绪' : '未就绪' }}
              </span>
            </div>

            <div class="space-y-1">
              <div
                v-for="d in p.drivers"
                :key="d.driver_id"
                class="text-[11px] font-mono flex items-center justify-between gap-2 text-zinc-500"
              >
                <span class="truncate">{{ d.driver_id }}</span>
                <span :class="d.available ? 'text-emerald-400' : 'text-zinc-600'">
                  {{ d.status }}
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
