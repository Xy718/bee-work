<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Plus, Boxes, Trash2, ArrowRight, Sparkles } from 'lucide-vue-next'
import { api } from '@/services/api'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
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

interface WorkspaceSummary {
  id: string
  slug: string
  name: string
  description: string
  agents: Array<{ id: string; display_name: string; provider_id: string; runtime_state: string }>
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
const createOpen = ref(false)
const newName = ref('')
const newSlug = ref('')
const newDesc = ref('')
const selectedTemplate = ref('')
const errorMsg = ref('')

async function loadData() {
  const [wsResp, tplResp] = await Promise.all([
    api.get('/workspaces'),
    api.get('/workspace-templates').catch(() => ({ data: { items: [] } })),
  ])
  workspaces.value = wsResp.data.items || []
  templates.value = tplResp.data.items || []
}

function autoSlug() {
  if (!newSlug.value && newName.value) {
    newSlug.value = newName.value
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '') || `ws-${Date.now().toString(36)}`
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
  await loadData()
}

onMounted(loadData)
</script>

<template>
  <div class="max-w-6xl mx-auto w-full p-6 space-y-6">
    <div class="flex items-center justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight">{{ t('nav.workspaces') }}</h1>
        <p class="text-sm text-muted-foreground">{{ t('app.subtitle') }}</p>
      </div>

      <Dialog v-model:open="createOpen">
        <DialogTrigger as-child>
          <Button size="sm" class="gap-1.5">
            <Plus class="w-4 h-4" />
            新建赛博办公室
          </Button>
        </DialogTrigger>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>创建赛博办公室</DialogTitle>
            <DialogDescription>可从空白工作区开始，或基于预置团队模板快速创建。</DialogDescription>
          </DialogHeader>
          <div class="space-y-4 py-2">
            <div class="space-y-2">
              <Label>名称</Label>
              <Input v-model="newName" placeholder="例如 核心研发工作室" @blur="autoSlug" />
            </div>
            <div class="space-y-2">
              <Label>标识 (slug)</Label>
              <Input v-model="newSlug" placeholder="例如 core-dev-studio" />
            </div>
            <div v-if="templates.length" class="space-y-2">
              <Label>预置模板（可选）</Label>
              <div class="grid gap-2">
                <button
                  type="button"
                  class="text-left p-2.5 rounded-lg border text-xs transition-colors"
                  :class="selectedTemplate === '' ? 'border-primary bg-primary/5' : 'hover:bg-muted'"
                  @click="selectedTemplate = ''"
                >
                  空白工作区
                </button>
                <button
                  v-for="tpl in templates"
                  :key="tpl.id"
                  type="button"
                  class="text-left p-2.5 rounded-lg border text-xs transition-colors flex items-start gap-2"
                  :class="selectedTemplate === tpl.slug ? 'border-primary bg-primary/5' : 'hover:bg-muted'"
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
              <Label>描述（可选）</Label>
              <Input v-model="newDesc" placeholder="描述这个办公室的业务目标" />
            </div>
            <p v-if="errorMsg" class="text-sm text-destructive">{{ errorMsg }}</p>
          </div>
          <DialogFooter>
            <Button @click="createWorkspace" :disabled="!newName.trim()">{{ t('common.create') }}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>

    <div v-if="workspaces.length === 0" class="border border-dashed rounded-xl p-12 text-center space-y-3">
      <Boxes class="w-10 h-10 text-muted-foreground mx-auto" />
      <div class="text-sm text-muted-foreground">还没有赛博办公室，点击右上角创建一个吧。</div>
    </div>

    <div class="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
      <Card v-for="ws in workspaces" :key="ws.id" class="flex flex-col justify-between">
        <CardHeader>
          <div class="flex items-start justify-between gap-2">
            <div>
              <CardTitle class="text-lg">{{ ws.name }}</CardTitle>
              <CardDescription class="text-xs font-mono">{{ ws.slug }}</CardDescription>
            </div>
            <Badge variant="secondary">{{ ws.agents.length }} 工位</Badge>
          </div>
        </CardHeader>
        <CardContent class="text-sm text-muted-foreground space-y-2">
          <p class="line-clamp-2">{{ ws.description || '人机协同赛博工作区' }}</p>
          <div class="flex flex-wrap gap-1.5">
            <Badge v-for="a in ws.agents" :key="a.id" variant="outline" class="text-xs">
              {{ a.display_name }} ({{ a.provider_id }})
            </Badge>
          </div>
        </CardContent>
        <CardFooter class="flex justify-between pt-2">
          <Button variant="ghost" size="sm" @click="removeWorkspace(ws.id)" class="text-destructive">
            <Trash2 class="w-4 h-4" />
          </Button>
          <Button size="sm" @click="router.push(`/workspaces/${ws.id}`)" class="gap-1.5">
            进入办公室
            <ArrowRight class="w-4 h-4" />
          </Button>
        </CardFooter>
      </Card>
    </div>
  </div>
</template>
