import { describe, expect, it } from 'vitest'
import {
  lintSkeletonComponent,
  lintHtmlSkeletons,
  lintScriptSkeletons,
  lintCssSkeletons,
} from '../../../scripts/skeleton-policy.mjs'

describe('skeleton-policy static gate', () => {
  it('enforces aria-hidden on shared Skeleton component', () => {
    expect(
      lintSkeletonComponent('<template><div class="bee-skeleton" /></template>', 'Skeleton.vue').map(
        (i: { rule: string }) => i.rule
      )
    ).toEqual(['skeleton-a11y-hidden'])

    expect(
      lintSkeletonComponent(
        `<template><div data-slot="skeleton" aria-hidden="true" :class="cn('bee-skeleton relative overflow-hidden rounded-[4px]', props.class)" /></template>`,
        'Skeleton.vue'
      )
    ).toEqual([])
  })

  it('catches raw loading text, lone block spinners, missing aria-busy, and unconstrained scroll grids while allowing inline button actions', () => {
    const badVue = `<template>
  <div v-if="loading">加载中...</div>
  <div v-if="loading" class="py-10 flex justify-center">
    <Loader2 class="w-5 h-5 animate-spin text-amber-400" />
  </div>
  <div v-if="loadingList" class="space-y-2">
    <Skeleton class="h-[73px] w-full" />
  </div>
  <div class="grid gap-3 py-1 overflow-y-auto pr-1">
    <span>row</span>
  </div>
</template>`
    expect(lintHtmlSkeletons(badVue, 'BadView.vue').map((i: { rule: string }) => i.rule)).toEqual([
      'no-raw-loading-text',
      'no-block-spinner-placeholder',
      'skeleton-a11y-busy',
      'skeleton-scroll-grid-overflow',
    ])

    const goodVue = `<template>
  <div class="flex items-center justify-between">
    <Skeleton v-if="loading" class="h-[22px] w-[76px]" />
    <Button :disabled="loading">
      <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loading }" />
      {{ saving ? '保存中...' : '刷新' }}
    </Button>
  </div>
  <div v-if="loading && items.length === 0" aria-busy="true" class="grid md:grid-cols-3 gap-3.5">
    <Skeleton v-for="n in 9" :key="n" class="h-[182px] w-full" />
  </div>
  <div class="grid grid-cols-[minmax(0,1fr)] gap-3 overflow-y-auto overflow-x-hidden">
    <span>locked width scroll grid</span>
  </div>
</template>`
    expect(lintHtmlSkeletons(goodVue, 'GoodView.vue')).toEqual([])
  })

  it('catches DOM loading text writes and TSX violations while allowing locale dictionaries', () => {
    expect(
      lintScriptSkeletons(`statusEl.textContent = "Loading..."`, 'panel.ts').map(
        (i: { rule: string }) => i.rule
      )
    ).toEqual(['no-raw-loading-text'])

    expect(
      lintScriptSkeletons(`export default { loading: '加载中...' }`, 'src/i18n/locales/zh-CN.ts')
    ).toEqual([])
  })

  it('catches unlayered CSS position: relative on skeleton base selectors while allowing @layer components and ::after', () => {
    const badCss = `.bee-skeleton { position: relative; overflow: hidden; }\n.bee-skeleton::after { position: absolute; }`
    expect(lintCssSkeletons(badCss, 'style.css').map((i: { rule: string }) => i.rule)).toEqual([
      'skeleton-css-unlayered-position',
    ])

    const goodCss = `.bee-skeleton { background-color: rgba(39, 39, 42, 0.65); }\n.bee-skeleton::after { position: absolute; inset: 0; }`
    expect(lintCssSkeletons(goodCss, 'style.css')).toEqual([])
  })
})
