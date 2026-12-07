<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { api } from '@/services/api'

interface UsageSummary {
  days: number
  totals: {
    turns: number
    prompt_tokens: number
    completion_tokens: number
    cached_tokens: number
    avg_latency_ms: number
    estimated_cost_usd: number
  }
  by_provider: Array<{ provider_id: string; turns: number; prompt_tokens: number; completion_tokens: number; cost_usd: number }>
  by_workspace: Array<{ workspace_id: string; workspace_name: string; turns: number; total_tokens: number; cost_usd: number }>
  recent: Array<{
    id: string
    workspace_name: string
    provider_id: string
    driver_id: string
    model: string
    prompt_tokens: number
    completion_tokens: number
    latency_ms: number
    status: string
    created_at: string
  }>
}

const { t } = useI18n()
const summary = ref<UsageSummary | null>(null)

async function loadUsage() {
  const { data } = await api.get('/usage/summary', { params: { days: 30 } })
  summary.value = data
}

onMounted(loadUsage)
</script>

<template>
  <div class="max-w-5xl mx-auto w-full p-6 space-y-5">
    <div class="flex items-center gap-2.5">
      <h1 class="text-lg font-semibold tracking-tight text-zinc-100">{{ t('nav.usage') }}</h1>
      <span class="text-xs font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400">
        30d
      </span>
    </div>

    <div v-if="summary" class="grid sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-1">
        <div class="text-xs text-zinc-500">轮次</div>
        <div class="text-2xl font-mono font-semibold text-zinc-100">{{ summary.totals.turns }}</div>
      </div>

      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-1">
        <div class="text-xs text-zinc-500">总 Token</div>
        <div class="text-2xl font-mono font-semibold text-zinc-100">
          {{ summary.totals.prompt_tokens + summary.totals.completion_tokens }}
        </div>
      </div>

      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-1">
        <div class="text-xs text-zinc-500">平均耗时</div>
        <div class="text-2xl font-mono font-semibold text-zinc-100">{{ summary.totals.avg_latency_ms }} ms</div>
      </div>

      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-1">
        <div class="text-xs text-zinc-500">参考成本</div>
        <div class="text-2xl font-mono font-semibold text-amber-400">
          ${{ summary.totals.estimated_cost_usd.toFixed(4) }}
        </div>
      </div>
    </div>

    <div v-if="summary" class="grid md:grid-cols-2 gap-3.5">
      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
        <div class="text-xs font-medium text-zinc-400">按产品</div>
        <div v-if="summary.by_provider.length === 0" class="text-xs text-zinc-500">暂无记录</div>
        <div
          v-for="p in summary.by_provider"
          :key="p.provider_id"
          class="flex items-center justify-between border-b border-zinc-800/70 pb-2 last:border-0 last:pb-0 text-xs"
        >
          <span class="font-mono text-zinc-200">{{ p.provider_id }}</span>
          <span class="font-mono text-zinc-400">
            {{ p.turns }} 轮 / {{ p.prompt_tokens + p.completion_tokens }} tokens
          </span>
        </div>
      </div>

      <div class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
        <div class="text-xs font-medium text-zinc-400">按工作区</div>
        <div v-if="summary.by_workspace.length === 0" class="text-xs text-zinc-500">暂无记录</div>
        <div
          v-for="w in summary.by_workspace"
          :key="w.workspace_id"
          class="flex items-center justify-between border-b border-zinc-800/70 pb-2 last:border-0 last:pb-0 text-xs"
        >
          <span class="text-zinc-200 truncate">{{ w.workspace_name }}</span>
          <span class="font-mono text-zinc-400 shrink-0">{{ w.turns }} 轮 / {{ w.total_tokens }} tokens</span>
        </div>
      </div>
    </div>

    <div v-if="summary" class="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
      <div class="text-xs font-medium text-zinc-400">最近记录</div>
      <div v-if="summary.recent.length === 0" class="text-xs text-zinc-500">暂无记录</div>
      <div
        v-for="r in summary.recent"
        :key="r.id"
        class="flex items-center justify-between border-b border-zinc-800/70 pb-2 last:border-0 last:pb-0 gap-2 text-xs"
      >
        <div class="flex items-center gap-2 min-w-0">
          <span class="font-mono text-[11px] px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-amber-400">
            {{ r.provider_id }}
          </span>
          <span class="text-zinc-200 truncate">{{ r.workspace_name }}</span>
          <span class="font-mono text-zinc-500">{{ r.driver_id }}</span>
        </div>
        <div class="font-mono text-zinc-400 shrink-0">
          {{ r.prompt_tokens + r.completion_tokens }} tokens / {{ r.latency_ms }} ms / {{ r.status }}
        </div>
      </div>
    </div>
  </div>
</template>
