<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { BookOpen, Plus, Trash2 } from 'lucide-vue-next'
import { api } from '@/services/api'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'

interface SkillItem {
  id: string
  slug: string
  name: string
  description: string
  category: string
  content_md: string
  is_builtin: boolean
}

const { t } = useI18n()
const skills = ref<SkillItem[]>([])
const open = ref(false)
const form = ref({
  slug: '',
  name: '',
  description: '',
  category: 'engineering',
  content_md: '---\nname: my-skill\ndescription: Skill description\n---\n\n# Instructions\n',
})

async function loadSkills() {
  const { data } = await api.get('/skills')
  skills.value = data.items || []
}

async function createSkill() {
  await api.post('/skills', form.value)
  open.value = false
  form.value.slug = ''
  form.value.name = ''
  form.value.description = ''
  await loadSkills()
}

async function removeSkill(id: string) {
  await api.delete(`/skills/${id}`)
  await loadSkills()
}

onMounted(loadSkills)
</script>

<template>
  <div class="max-w-6xl mx-auto w-full p-6 space-y-6">
    <div class="flex items-center justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight">{{ t('nav.skills') }}</h1>
        <p class="text-sm text-muted-foreground">
          标准 `SKILL.md` 技能库，可一键下发同步到电脑端对应个人 Agent 原生技能目录
        </p>
      </div>
      <Dialog v-model:open="open">
        <DialogTrigger as-child>
          <Button size="sm" class="gap-1.5">
            <Plus class="w-4 h-4" /> 新建技能
          </Button>
        </DialogTrigger>
        <DialogContent class="max-w-xl">
          <DialogHeader>
            <DialogTitle>创建 SKILL.md 技能</DialogTitle>
            <DialogDescription>同步到工位时会自动写入对应工作目录的原生技能文件夹。</DialogDescription>
          </DialogHeader>
          <div class="space-y-3 py-2 text-sm">
            <div class="grid grid-cols-2 gap-3">
              <div class="space-y-1">
                <Label>Slug</Label>
                <Input v-model="form.slug" placeholder="例如 code-review" />
              </div>
              <div class="space-y-1">
                <Label>名称</Label>
                <Input v-model="form.name" placeholder="例如 代码审查规范" />
              </div>
            </div>
            <div class="grid grid-cols-2 gap-3">
              <div class="space-y-1">
                <Label>分类</Label>
                <Input v-model="form.category" placeholder="engineering" />
              </div>
              <div class="space-y-1">
                <Label>简介</Label>
                <Input v-model="form.description" placeholder="简短说明技能用途" />
              </div>
            </div>
            <div class="space-y-1">
              <Label>SKILL.md 内容</Label>
              <Textarea v-model="form.content_md" rows="8" class="font-mono text-xs" />
            </div>
          </div>
          <DialogFooter>
            <Button @click="createSkill" :disabled="!form.slug.trim() || !form.name.trim()">保存技能</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>

    <div class="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
      <Card v-for="s in skills" :key="s.id">
        <CardHeader class="pb-2">
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2">
              <BookOpen class="w-4 h-4 text-primary" />
              <CardTitle class="text-base">{{ s.name }}</CardTitle>
            </div>
            <div class="flex items-center gap-1">
              <Badge variant="outline">{{ s.category }}</Badge>
              <Button v-if="!s.is_builtin" variant="ghost" size="sm" @click="removeSkill(s.id)" class="h-7 w-7 p-0 text-destructive">
                <Trash2 class="w-3.5 h-3.5" />
              </Button>
            </div>
          </div>
          <CardDescription class="font-mono text-xs">{{ s.slug }}</CardDescription>
        </CardHeader>
        <CardContent class="space-y-2">
          <p class="text-sm text-muted-foreground">{{ s.description }}</p>
          <pre class="text-xs bg-muted/60 p-2 rounded max-h-28 overflow-hidden whitespace-pre-wrap">{{ s.content_md }}</pre>
        </CardContent>
      </Card>
    </div>
  </div>
</template>
