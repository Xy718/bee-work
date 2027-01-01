<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { BookOpen, Check, Copy, FileCode2, FolderOpen, Plus, Radio, RefreshCw, Search, X } from 'lucide-vue-next'
import { api } from '@/services/api'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from '@/components/ui/dialog'

interface SharedSkillItem {
  id: string
  slug: string
  name: string
  description: string
  scopes: string[]
  location_scope: string
  skill_dir: string
  files: string[]
  content_md: string
  device_id: string
  device_name: string
  updated_at: string
}

const { t } = useI18n()
const loading = ref(true)
const onlineNodes = ref(0)
const skills = ref<SharedSkillItem[]>([])
const activeScope = ref('')
const keyword = ref('')

const detailOpen = ref(false)
const activeSkill = ref<SharedSkillItem | null>(null)
const copiedMd = ref(false)

async function loadSkills() {
  loading.value = true
  try {
    const { data } = await api.get('/skills')
    onlineNodes.value = data.online_nodes ?? 0
    skills.value = data.items || []
  } finally {
    loading.value = false
  }
}

const availableScopes = computed(() => {
  const set = new Set<string>()
  for (const s of skills.value) {
    for (const sc of s.scopes || []) {
      if (sc) set.add(sc)
    }
  }
  return Array.from(set).sort()
})

const filteredSkills = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return skills.value.filter((s) => {
    if (activeScope.value && !(s.scopes || []).includes(activeScope.value)) return false
    if (!kw) return true
    return (
      s.name.toLowerCase().includes(kw) ||
      s.slug.toLowerCase().includes(kw) ||
      s.description.toLowerCase().includes(kw)
    )
  })
})

function openDetail(item: SharedSkillItem) {
  activeSkill.value = item
  copiedMd.value = false
  detailOpen.value = true
}

async function copySkillMd() {
  if (!activeSkill.value?.content_md) return
  await navigator.clipboard.writeText(activeSkill.value.content_md)
  copiedMd.value = true
  setTimeout(() => {
    copiedMd.value = false
  }, 1500)
}

function openBridgePairing() {
  window.dispatchEvent(new CustomEvent('open-bridge-modal'))
}

onMounted(loadSkills)
</script>

<template>
  <div class="max-w-5xl mx-auto w-full p-6 space-y-5">
    <!-- Top Header & Search -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div class="flex items-center gap-2.5">
        <h1 class="text-lg font-semibold tracking-tight text-zinc-100">{{ t('nav.skills') }}</h1>
        <Skeleton v-if="loading && skills.length === 0" class="h-[22px] w-[76px]" />
        <span v-else class="text-xs font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ t('skills.sharedCount', { count: skills.length }) }}
        </span>
      </div>

      <div class="flex items-center gap-2">
        <div class="relative w-56">
          <Search class="w-3.5 h-3.5 text-zinc-500 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <Input v-model="keyword" :placeholder="t('skills.searchPlaceholder')" class="h-8 pl-8 text-xs" />
        </div>
        <Button variant="outline" size="sm" :disabled="loading" class="h-8 text-xs gap-1.5" @click="loadSkills">
          <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loading }" />
          {{ t('common.refresh') }}
        </Button>
      </div>
    </div>

    <!-- Scope Filter Pills -->
    <div v-if="loading && availableScopes.length === 0" aria-busy="true" class="flex flex-wrap items-center gap-1.5">
      <Skeleton class="h-[26px] w-[47px] rounded-md" />
      <Skeleton class="h-[26px] w-[101px] rounded-md" />
      <Skeleton class="h-[26px] w-[73px] rounded-md" />
      <Skeleton class="h-[26px] w-[65px] rounded-md" />
      <Skeleton class="h-[26px] w-[58px] rounded-md" />
      <Skeleton class="h-[26px] w-[87px] rounded-md" />
    </div>
    <div v-else-if="availableScopes.length > 0" class="flex flex-wrap items-center gap-1.5">
      <button
        type="button"
        class="px-2.5 py-1 rounded-md text-xs font-medium border transition-colors"
        :class="
          activeScope === ''
            ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
            : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
        "
        @click="activeScope = ''"
      >
        {{ t('common.all') }}
      </button>
      <button
        v-for="sc in availableScopes"
        :key="sc"
        type="button"
        class="px-2.5 py-1 rounded-md text-xs font-mono border transition-colors"
        :class="
          activeScope === sc
            ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
            : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:text-zinc-200'
        "
        @click="activeScope = sc"
      >
        {{ sc }}
      </button>
    </div>

    <!-- Shared Skills Grid Skeleton (Exact 316x182 Card Geometry) -->
    <div v-if="loading && skills.length === 0" aria-busy="true" class="grid md:grid-cols-2 lg:grid-cols-3 gap-3.5">
      <div
        v-for="sk in 9"
        :key="`skill-skel-${sk}`"
        class="h-[182px] rounded-lg border border-zinc-800 bg-zinc-900/45 p-4 flex flex-col justify-between"
      >
        <div class="space-y-2">
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0 flex-1">
              <Skeleton class="w-4 h-4 shrink-0" />
              <Skeleton class="h-5" :class="sk % 2 === 0 ? 'w-28' : 'w-36'" />
            </div>
            <Skeleton class="h-[22px] w-14 shrink-0" />
          </div>
          <div class="flex items-center justify-between gap-2">
            <Skeleton class="h-4 w-28" />
            <Skeleton class="h-4 w-20" />
          </div>
          <div class="space-y-1.5 pt-0.5">
            <Skeleton class="h-3.5 w-full" />
            <Skeleton class="h-3.5 w-11/12" />
            <Skeleton class="h-3.5 w-3/4" />
          </div>
        </div>
        <div class="pt-2 border-t border-zinc-800/70 flex items-center justify-between">
          <Skeleton class="h-4 w-16" />
          <Skeleton class="h-4 w-14" />
        </div>
      </div>
    </div>

    <!-- Offline / Empty States -->
    <div
      v-else-if="onlineNodes === 0 && !loading"
      class="rounded-lg border border-dashed border-zinc-800 p-10 text-center space-y-3"
    >
      <Radio class="w-7 h-7 text-amber-400 mx-auto" />
      <div class="text-xs text-zinc-400">{{ t('bridge.noOnlineNodes') }}</div>
      <Button size="sm" class="h-8 text-xs gap-1.5" @click="openBridgePairing">
        <Plus class="w-3.5 h-3.5" />
        {{ t('nav.connectBridge') }}
      </Button>
    </div>

    <div
      v-else-if="filteredSkills.length === 0 && !loading"
      class="rounded-lg border border-dashed border-zinc-800 p-10 text-center text-xs text-zinc-500"
    >
      {{ t('skills.emptySkills') }}
    </div>

    <!-- Shared Skills Grid -->
    <div v-else class="grid md:grid-cols-2 lg:grid-cols-3 gap-3.5">
      <div
        v-for="s in filteredSkills"
        :key="s.id"
        role="button"
        tabindex="0"
        class="rounded-lg border border-zinc-800 bg-zinc-900/45 hover:border-amber-500/40 hover:bg-zinc-900/80 p-4 space-y-2.5 flex flex-col justify-between transition-colors"
        @click="openDetail(s)"
      >
        <div class="space-y-2">
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <BookOpen class="w-4 h-4 text-amber-400 shrink-0" />
              <span class="font-semibold text-sm text-zinc-100 truncate">{{ s.name }}</span>
            </div>
            <div class="flex items-center gap-1 shrink-0 flex-wrap justify-end">
              <span
                v-for="sc in s.scopes"
                :key="sc"
                class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-amber-400"
              >
                {{ sc }}
              </span>
            </div>
          </div>

          <div class="flex items-center justify-between gap-2 text-[11px] font-mono text-zinc-500">
            <span class="truncate">{{ s.slug }}</span>
            <span class="text-zinc-600 shrink-0">{{ s.device_name }}</span>
          </div>

          <p v-if="s.description" class="text-xs text-zinc-400 line-clamp-3 leading-relaxed">
            {{ s.description }}
          </p>
        </div>

        <div class="pt-2 border-t border-zinc-800/70 flex items-center justify-between text-[11px] font-mono text-zinc-500">
          <span class="truncate">{{ s.location_scope === 'workspace' ? t('skills.workspaceSkill') : t('skills.globalSkill') }}</span>
          <span v-if="s.files?.length" class="inline-flex items-center gap-1 text-zinc-400 shrink-0">
            <FileCode2 class="w-3 h-3" />
            {{ t('skills.extraFilesCount', { count: s.files.length }) }}
          </span>
        </div>
      </div>
    </div>

    <!-- SKILL.md Full Detail Dialog -->
    <Dialog v-model:open="detailOpen">
      <DialogContent
        :show-close-button="false"
        class="sm:max-w-2xl w-[calc(100vw-28px)] max-h-[85vh] p-0 gap-0 rounded-[5px] overflow-hidden bg-[#0b0b0d] border border-zinc-800/85 shadow-[0_24px_64px_rgba(0,0,0,0.86)] focus:outline-none focus-visible:outline-none focus-visible:ring-0 flex flex-col text-xs"
        @open-auto-focus.prevent
      >
        <div class="h-px w-full bg-gradient-to-r from-amber-400/75 via-amber-500/20 to-transparent shrink-0" />

        <div class="h-[46px] px-4 border-b border-zinc-800/80 bg-[#0e0e11] flex items-center justify-between gap-3 shrink-0">
          <div class="flex items-center gap-2 min-w-0">
            <BookOpen class="w-4 h-4 text-amber-400 shrink-0" />
            <DialogTitle class="text-sm leading-none font-semibold text-zinc-100 truncate">
              {{ activeSkill?.name }}
            </DialogTitle>
            <span
              v-if="activeSkill?.slug"
              class="px-1.5 py-0.5 rounded-[3px] border border-zinc-800 bg-zinc-900 font-mono text-[10.5px] leading-none text-zinc-400 shrink-0"
            >
              {{ activeSkill.slug }}
            </span>
          </div>

          <div class="flex items-center gap-1.5 shrink-0">
            <Button variant="secondary" size="sm" class="h-7 text-xs gap-1 shrink-0" @click="copySkillMd">
              <Check v-if="copiedMd" class="w-3 h-3 text-emerald-400" />
              <Copy v-else class="w-3 h-3" />
              {{ copiedMd ? t('common.copied') : t('skills.copySkillMd') }}
            </Button>
            <button
              type="button"
              :aria-label="t('common.close')"
              class="h-7 w-7 rounded-[4px] text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/70 inline-flex items-center justify-center transition-colors cursor-pointer focus:outline-none"
              @click="detailOpen = false"
            >
              <X class="w-4 h-4" />
            </button>
          </div>
        </div>

        <div v-if="activeSkill" class="flex-1 min-h-0 overflow-y-auto space-y-3 p-4 text-xs">
          <div class="flex flex-wrap items-center gap-2 text-[11px] font-mono text-zinc-400">
            <span
              v-for="sc in activeSkill.scopes"
              :key="sc"
              class="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/30 text-amber-300"
            >
              {{ sc }}
            </span>
            <span class="px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
              {{ activeSkill.device_name }}
            </span>
            <span v-if="activeSkill.skill_dir" class="inline-flex items-center gap-1 text-zinc-500 truncate">
              <FolderOpen class="w-3 h-3 shrink-0" />
              {{ activeSkill.skill_dir }}
            </span>
          </div>

          <div v-if="activeSkill.files?.length" class="flex flex-wrap gap-1.5">
            <span
              v-for="f in activeSkill.files"
              :key="f"
              class="text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
            >
              {{ f }}
            </span>
          </div>

          <pre class="p-3.5 rounded-md bg-zinc-950 border border-zinc-800 text-xs font-mono whitespace-pre-wrap break-words text-zinc-200 leading-relaxed">{{ activeSkill.content_md }}</pre>
        </div>
      </DialogContent>
    </Dialog>
  </div>
</template>
