<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { BarChart3, Clock, Cpu, Sparkles } from 'lucide-vue-next'
import { api } from '@/services/api'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'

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
  <div class="max-w-6xl mx-auto w-full p-6 space-y-6">
    <div>
      <h1 class="text-2xl font-semibold tracking-tight">{{ t('nav.usage') }}</h1>
      <p class="text-sm text-muted-foreground">统计最近 30 天各工作区、设备与个人 Agent 产品的调用次数、Token 与耗时</p>
    </div>

    <div v-if="summary" class="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
      <Card>
        <CardHeader class="pb-2">
          <CardDescription>总对话轮次</CardDescription>
          <CardTitle class="text-2xl flex items-center gap-2">
            <Sparkles class="w-5 h-5 text-primary" />
            {{ summary.totals.turns }}
          </CardTitle>
        </CardHeader>
      </Card>
      <Card>
        <CardHeader class="pb-2">
          <CardDescription>输入 / 输出 Token</CardDescription>
          <CardTitle class="text-2xl flex items-center gap-2">
            <BarChart3 class="w-5 h-5 text-primary" />
            {{ summary.totals.prompt_tokens + summary.totals.completion_tokens }}
          </CardTitle>
        </CardHeader>
        <CardContent class="text-xs text-muted-foreground">
          缓存命中: {{ summary.totals.cached_tokens }}
        </CardContent>
      </Card>
      <Card>
        <CardHeader class="pb-2">
          <CardDescription>平均响应耗时</CardDescription>
          <CardTitle class="text-2xl flex items-center gap-2">
            <Clock class="w-5 h-5 text-primary" />
            {{ summary.totals.avg_latency_ms }} ms
          </CardTitle>
        </CardHeader>
      </Card>
      <Card>
        <CardHeader class="pb-2">
          <CardDescription>等效 API 参考成本</CardDescription>
          <CardTitle class="text-2xl flex items-center gap-2">
            <Cpu class="w-5 h-5 text-primary" />
            ${{ summary.totals.estimated_cost_usd.toFixed(4) }}
          </CardTitle>
        </CardHeader>
        <CardContent class="text-xs text-muted-foreground">
          个人订阅模式无需额外服务器算力费用
        </CardContent>
      </Card>
    </div>

    <div v-if="summary" class="grid md:grid-cols-2 gap-4">
      <Card>
        <CardHeader>
          <CardTitle class="text-base">按个人 Agent 产品统计</CardTitle>
        </CardHeader>
        <CardContent class="space-y-2 text-sm">
          <div v-if="summary.by_provider.length === 0" class="text-muted-foreground">暂无调用记录</div>
          <div v-for="p in summary.by_provider" :key="p.provider_id" class="flex items-center justify-between border-b pb-2">
            <span class="font-medium">{{ p.provider_id }}</span>
            <span class="text-xs text-muted-foreground">
              {{ p.turns }} 轮 / {{ p.prompt_tokens + p.completion_tokens }} tokens
            </span>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle class="text-base">按工作区统计</CardTitle>
        </CardHeader>
        <CardContent class="space-y-2 text-sm">
          <div v-if="summary.by_workspace.length === 0" class="text-muted-foreground">暂无调用记录</div>
          <div v-for="w in summary.by_workspace" :key="w.workspace_id" class="flex items-center justify-between border-b pb-2">
            <span class="font-medium">{{ w.workspace_name }}</span>
            <span class="text-xs text-muted-foreground">{{ w.turns }} 轮 / {{ w.total_tokens }} tokens</span>
          </div>
        </CardContent>
      </Card>
    </div>

    <Card v-if="summary">
      <CardHeader>
        <CardTitle class="text-base">最近执行流水</CardTitle>
      </CardHeader>
      <CardContent class="space-y-2 text-xs">
        <div v-if="summary.recent.length === 0" class="text-muted-foreground">暂无记录</div>
        <div v-for="r in summary.recent" :key="r.id" class="flex items-center justify-between border-b pb-2 gap-2">
          <div class="flex items-center gap-2">
            <Badge variant="outline">{{ r.provider_id }}</Badge>
            <span class="font-medium">{{ r.workspace_name }}</span>
            <span class="text-muted-foreground">{{ r.driver_id }}</span>
          </div>
          <div class="text-muted-foreground">
            {{ r.prompt_tokens + r.completion_tokens }} tokens / {{ r.latency_ms }} ms / {{ r.status }}
          </div>
        </div>
      </CardContent>
    </Card>
  </div>
</template>
