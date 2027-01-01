<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { RefreshCw } from 'lucide-vue-next'
import ProviderGlyph from '@/components/ProviderGlyph.vue'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api } from '@/services/api'

interface UsageSummary {
  days: number
  totals: {
    turns: number
    prompt_tokens: number
    completion_tokens: number
    cached_tokens: number
    avg_latency_ms: number
  }
  by_provider: Array<{
    provider_id: string
    turns: number
    prompt_tokens: number
    completion_tokens: number
    cached_tokens?: number
  }>
  by_workspace: Array<{
    workspace_id: string
    workspace_name: string
    turns: number
    total_tokens: number
    cached_tokens?: number
  }>
  recent: Array<{
    id: string
    workspace_name: string
    provider_id: string
    driver_id: string
    model: string
    prompt_tokens: number
    completion_tokens: number
    cached_tokens?: number
    latency_ms: number
    status: string
    created_at: string
  }>
}

const { t } = useI18n()
const loading = ref(true)
const summary = ref<UsageSummary | null>(null)

async function loadUsage() {
  loading.value = true
  try {
    const { data } = await api.get('/usage/summary', { params: { days: 30 } })
    summary.value = data
  } finally {
    loading.value = false
  }
}

onMounted(loadUsage)
</script>

<template>
  <div class="max-w-5xl mx-auto w-full p-6 space-y-5">
    <div class="flex items-center justify-between gap-3">
      <div class="flex items-center gap-2.5">
        <h1 class="text-lg font-semibold tracking-tight text-zinc-100">{{ t('nav.usage') }}</h1>
        <span class="text-xs font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
          {{ t('usage.window30d') }}
        </span>
      </div>

      <Button variant="outline" size="sm" :disabled="loading" class="h-8 text-xs gap-1.5" @click="loadUsage">
        <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loading }" />
        {{ t('common.refresh') }}
      </Button>
    </div>

    <!-- Usage Dashboard Skeleton (Exact 107px KPI Cards + Matching Breakdown & Logs) -->
    <template v-if="loading && !summary">
      <div aria-busy="true" class="grid sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
        <div
          v-for="k in 4"
          :key="`kpi-skel-${k}`"
          class="h-[107px] rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-1"
        >
          <Skeleton class="h-4 w-20" />
          <Skeleton class="h-8 w-28" />
          <Skeleton v-if="k === 2" class="h-[16.5px] w-40" />
        </div>
      </div>

      <div aria-busy="true" class="grid md:grid-cols-2 gap-3.5">
        <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
          <div class="text-xs font-medium text-zinc-400">{{ t('usage.byProvider') }}</div>
          <div
            v-for="r in 3"
            :key="`brow-prov-${r}`"
            class="h-[29px] flex items-center justify-between border-b border-zinc-800/70 pb-2 last:border-0 last:pb-0"
          >
            <div class="flex items-center gap-1.5">
              <Skeleton class="w-3.5 h-3.5" />
              <Skeleton class="h-4 w-20" />
            </div>
            <Skeleton class="h-4 w-28" />
          </div>
        </div>

        <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
          <div class="text-xs font-medium text-zinc-400">{{ t('usage.byWorkspace') }}</div>
          <div
            v-for="r in 7"
            :key="`brow-ws-${r}`"
            class="h-[29px] flex items-center justify-between border-b border-zinc-800/70 pb-2"
          >
            <Skeleton class="h-4 w-32" />
            <Skeleton class="h-4 w-28" />
          </div>
        </div>
      </div>

      <div aria-busy="true" class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
        <div class="text-xs font-medium text-zinc-400">{{ t('usage.recentLogs') }}</div>
        <div
          v-for="lg in 10"
          :key="`log-skel-${lg}`"
          class="h-[30px] flex items-center justify-between border-b border-zinc-800/70 pb-2 last:border-0 last:pb-0 gap-2"
        >
          <div class="flex items-center gap-2 min-w-0">
            <Skeleton class="h-[22px] w-16" />
            <Skeleton class="h-4 w-32" />
            <Skeleton class="h-4 w-24" />
          </div>
          <Skeleton class="h-4 w-44 shrink-0" />
        </div>
      </div>
    </template>

    <div v-if="summary" class="grid sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-1">
        <div class="text-xs text-zinc-500">{{ t('usage.turns') }}</div>
        <div class="text-2xl font-mono font-semibold text-zinc-100">{{ summary.totals.turns }}</div>
      </div>

      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-1">
        <div class="text-xs text-zinc-500">{{ t('usage.totalTokens') }}</div>
        <div class="text-2xl font-mono font-semibold text-amber-400">
          {{ (summary.totals.prompt_tokens + summary.totals.completion_tokens).toLocaleString() }}
        </div>
        <div class="text-[11px] font-mono text-zinc-500">
          {{
            t('usage.tokenBreakdown', {
              prompt: summary.totals.prompt_tokens.toLocaleString(),
              completion: summary.totals.completion_tokens.toLocaleString(),
            })
          }}
        </div>
      </div>

      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-1">
        <div class="text-xs text-zinc-500">{{ t('usage.cachedTokens') }}</div>
        <div class="text-2xl font-mono font-semibold text-emerald-400">
          {{ summary.totals.cached_tokens.toLocaleString() }}
        </div>
      </div>

      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-1">
        <div class="text-xs text-zinc-500">{{ t('usage.avgLatency') }}</div>
        <div class="text-2xl font-mono font-semibold text-zinc-100">{{ summary.totals.avg_latency_ms }} ms</div>
      </div>
    </div>

    <div v-if="summary" class="grid md:grid-cols-2 gap-3.5">
      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
        <div class="text-xs font-medium text-zinc-400">{{ t('usage.byProvider') }}</div>
        <div v-if="summary.by_provider.length === 0" class="text-xs text-zinc-500">{{ t('usage.noRecords') }}</div>
        <div
          v-for="p in summary.by_provider"
          :key="p.provider_id"
          class="flex items-center justify-between border-b border-zinc-800/70 pb-2 last:border-0 last:pb-0 text-xs"
        >
          <span class="inline-flex items-center gap-1.5 font-mono text-zinc-200">
            <ProviderGlyph :provider-id="p.provider_id" class="w-3.5 h-3.5" />
            {{ p.provider_id }}
          </span>
          <span class="font-mono text-zinc-400">
            {{
              t('usage.turnsAndTokens', {
                turns: p.turns,
                tokens: (p.prompt_tokens + p.completion_tokens).toLocaleString(),
              })
            }}
          </span>
        </div>
      </div>

      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
        <div class="text-xs font-medium text-zinc-400">{{ t('usage.byWorkspace') }}</div>
        <div v-if="summary.by_workspace.length === 0" class="text-xs text-zinc-500">{{ t('usage.noRecords') }}</div>
        <div
          v-for="w in summary.by_workspace"
          :key="w.workspace_id"
          class="flex items-center justify-between border-b border-zinc-800/70 pb-2 last:border-0 last:pb-0 text-xs"
        >
          <span class="text-zinc-200 truncate">{{ w.workspace_name }}</span>
          <span class="font-mono text-zinc-400 shrink-0">
            {{
              t('usage.turnsAndTokens', {
                turns: w.turns,
                tokens: w.total_tokens.toLocaleString(),
              })
            }}
          </span>
        </div>
      </div>
    </div>

    <div v-if="summary" class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
      <div class="text-xs font-medium text-zinc-400">{{ t('usage.recentLogs') }}</div>
      <div v-if="summary.recent.length === 0" class="text-xs text-zinc-500">{{ t('usage.noRecords') }}</div>
      <div
        v-for="r in summary.recent"
        :key="r.id"
        class="flex items-center justify-between border-b border-zinc-800/70 pb-2 last:border-0 last:pb-0 gap-2 text-xs"
      >
        <div class="flex items-center gap-2 min-w-0">
          <span class="inline-flex items-center gap-1 font-mono text-[11px] px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-amber-400">
            <ProviderGlyph :provider-id="r.provider_id" class="w-3 h-3" />
            {{ r.provider_id }}
          </span>
          <span class="text-zinc-200 truncate">{{ r.workspace_name }}</span>
          <span v-if="r.model" class="font-mono text-zinc-500">{{ r.model }}</span>
        </div>
        <div class="font-mono text-zinc-400 shrink-0">
          {{ (r.prompt_tokens + r.completion_tokens).toLocaleString() }} tokens / {{ r.latency_ms }} ms / {{ r.status }}
        </div>
      </div>
    </div>
  </div>
</template>
