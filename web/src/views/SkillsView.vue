<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { BookOpen, Plus, Trash2 } from 'lucide-vue-next'
import { api } from '@/services/api'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import {
  Dialog,
  DialogContent,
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
  <div class="max-w-5xl mx-auto w-full p-6 space-y-5">
    <div class="flex items-center justify-between gap-4">
      <div class="flex items-center gap-2.5">
        <h1 class="text-lg font-semibold tracking-tight text-zinc-100">{{ t('nav.skills') }}</h1>
        <span class="text-xs font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ skills.length }}
        </span>
      </div>

      <Dialog v-model:open="open">
        <DialogTrigger as-child>
          <Button size="sm" class="h-8 text-xs gap-1.5">
            <Plus class="w-3.5 h-3.5" /> 新建技能
          </Button>
        </DialogTrigger>
        <DialogContent class="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>新建技能</DialogTitle>
          </DialogHeader>
          <div class="space-y-3 py-1 text-xs">
            <div class="grid grid-cols-2 gap-3">
              <div class="space-y-1">
                <Label class="text-xs">标识 (slug)</Label>
                <Input v-model="form.slug" placeholder="code-review" class="font-mono" />
              </div>
              <div class="space-y-1">
                <Label class="text-xs">名称</Label>
                <Input v-model="form.name" placeholder="代码审查规范" />
              </div>
            </div>
            <div class="grid grid-cols-2 gap-3">
              <div class="space-y-1">
                <Label class="text-xs">分类</Label>
                <Input v-model="form.category" placeholder="engineering" class="font-mono" />
              </div>
              <div class="space-y-1">
                <Label class="text-xs">简介（可选）</Label>
                <Input v-model="form.description" placeholder="用途简述" />
              </div>
            </div>
            <div class="space-y-1">
              <Label class="text-xs">SKILL.md</Label>
              <Textarea v-model="form.content_md" rows="8" class="font-mono text-xs" />
            </div>
          </div>
          <DialogFooter>
            <Button size="sm" :disabled="!form.slug.trim() || !form.name.trim()" @click="createSkill">
              保存
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>

    <div class="grid md:grid-cols-2 lg:grid-cols-3 gap-3.5">
      <div
        v-for="s in skills"
        :key="s.id"
        class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-2.5 flex flex-col justify-between"
      >
        <div class="space-y-2">
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <BookOpen class="w-4 h-4 text-amber-400 shrink-0" />
              <span class="font-semibold text-sm text-zinc-100 truncate">{{ s.name }}</span>
            </div>
            <div class="flex items-center gap-1 shrink-0">
              <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-zinc-400">
                {{ s.category }}
              </span>
              <button
                v-if="!s.is_builtin"
                type="button"
                class="p-1 rounded text-zinc-500 hover:text-red-400 transition-colors"
                @click="removeSkill(s.id)"
              >
                <Trash2 class="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div class="font-mono text-[11px] text-zinc-500">{{ s.slug }}</div>
          <p v-if="s.description" class="text-xs text-zinc-400 line-clamp-2">{{ s.description }}</p>
        </div>

        <pre class="text-[11px] font-mono bg-zinc-950/80 border border-zinc-800/80 p-2.5 rounded max-h-24 overflow-hidden whitespace-pre-wrap text-zinc-400">{{ s.content_md }}</pre>
      </div>
    </div>
  </div>
</template>
