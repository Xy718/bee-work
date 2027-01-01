<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Check, Copy } from 'lucide-vue-next'
import { parseMarkdownSegments } from '@/lib/markdown'

const props = defineProps<{
  content: string
  interactiveCheckboxes?: boolean
  streaming?: boolean
}>()

const emit = defineEmits<{
  (e: 'toggle-checkbox', index: number): void
}>()

const { t } = useI18n()
const copiedIdx = ref<number | null>(null)

const segments = computed(() =>
  parseMarkdownSegments(props.content, {
    interactiveCheckboxes: Boolean(props.interactiveCheckboxes),
  }),
)

function onProseClick(ev: MouseEvent) {
  if (!props.interactiveCheckboxes) return
  const target = ev.target as HTMLElement | null
  if (!target || target.tagName !== 'INPUT') return
  const rawIdx = target.getAttribute('data-task-idx')
  if (rawIdx === null) return
  const parsed = Number(rawIdx)
  if (Number.isFinite(parsed) && parsed >= 0) {
    ev.preventDefault()
    emit('toggle-checkbox', parsed)
  }
}

async function copyCodeBlock(idx: number, code: string) {
  await navigator.clipboard.writeText(code)
  copiedIdx.value = idx
  setTimeout(() => {
    if (copiedIdx.value === idx) {
      copiedIdx.value = null
    }
  }, 1500)
}

function diffLineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---') || line.startsWith('diff --git')) {
    return 'text-zinc-400 font-semibold'
  }
  if (line.startsWith('@@')) {
    return 'text-amber-300 bg-amber-500/10'
  }
  if (line.startsWith('+')) {
    return 'text-emerald-300 bg-emerald-500/10'
  }
  if (line.startsWith('-')) {
    return 'text-red-300 bg-red-500/10'
  }
  return 'text-zinc-200'
}
</script>

<template>
  <div class="bee-markdown space-y-2 text-[13px] leading-relaxed text-zinc-100 break-words">
    <template v-for="(seg, idx) in segments" :key="idx">
      <div
        v-if="seg.kind === 'html'"
        class="bee-prose space-y-1.5"
        :class="{ 'bee-prose-streaming': streaming && idx === segments.length - 1 }"
        @click="onProseClick"
        v-html="seg.html"
      />

      <div
        v-else
        class="rounded-md border border-zinc-800 bg-zinc-950 overflow-hidden"
      >
        <div class="px-2.5 py-1 border-b border-zinc-800/90 bg-zinc-900/75 flex items-center justify-between gap-2 text-[11px] font-mono">
          <span class="text-amber-400/90 uppercase tracking-wide">{{ seg.lang }}</span>
          <button
            type="button"
            class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800 transition-colors"
            @click="copyCodeBlock(idx, seg.code)"
          >
            <Check v-if="copiedIdx === idx" class="w-3 h-3 text-emerald-400" />
            <Copy v-else class="w-3 h-3" />
            <span>{{ copiedIdx === idx ? t('workspace.codeCopied') : t('workspace.copyCode') }}</span>
          </button>
        </div>

        <div
          v-if="seg.lang === 'diff' || seg.lang === 'patch'"
          class="p-2.5 overflow-x-auto font-mono text-[11.5px] leading-5"
        >
          <div
            v-for="(ln, lIdx) in seg.code.split('\n')"
            :key="lIdx"
            class="px-1 whitespace-pre"
            :class="diffLineClass(ln)"
          >
            {{ ln || ' ' }}
          </div>
        </div>

        <pre
          v-else
          class="p-2.5 overflow-x-auto font-mono text-[11.5px] leading-5 text-zinc-200 whitespace-pre"
        ><code>{{ seg.code }}<span v-if="streaming && idx === segments.length - 1" class="bee-stream-caret" /></code></pre>
      </div>
    </template>
  </div>
</template>

<style scoped>
.bee-prose :deep(p) {
  margin: 0;
}
.bee-prose :deep(p + p) {
  margin-top: 0.45rem;
}
.bee-prose :deep(h1),
.bee-prose :deep(h2),
.bee-prose :deep(h3),
.bee-prose :deep(h4) {
  font-weight: 600;
  color: #f4f4f5;
  margin-top: 0.55rem;
  margin-bottom: 0.25rem;
  line-height: 1.35;
}
.bee-prose :deep(h1) {
  font-size: 0.95rem;
}
.bee-prose :deep(h2) {
  font-size: 0.9rem;
}
.bee-prose :deep(h3),
.bee-prose :deep(h4) {
  font-size: 0.84rem;
}
.bee-prose :deep(ul) {
  list-style-type: disc;
  padding-left: 1.2rem;
  margin: 0.3rem 0;
}
.bee-prose :deep(ol) {
  list-style-type: decimal;
  padding-left: 1.2rem;
  margin: 0.3rem 0;
}
.bee-prose :deep(li + li) {
  margin-top: 0.15rem;
}
.bee-prose :deep(li:has(> input[type='checkbox'])) {
  list-style-type: none;
  margin-left: -1.05rem;
}
.bee-prose :deep(code) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 11.5px;
  padding: 0.1rem 0.35rem;
  border-radius: 0.25rem;
  background-color: #09090b;
  border: 1px solid #27272a;
  color: #fde68a;
}
.bee-prose :deep(blockquote) {
  border-left: 2px solid #f59e0b;
  padding-left: 0.65rem;
  color: #a1a1aa;
  margin: 0.35rem 0;
}
.bee-prose :deep(a) {
  color: #fbbf24;
  text-decoration: underline;
  text-underline-offset: 2px;
}
.bee-prose :deep(a:hover) {
  color: #fde68a;
}
.bee-prose :deep(hr) {
  border-color: #27272a;
  margin: 0.5rem 0;
}
.bee-prose :deep(table) {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  margin: 0.4rem 0;
  border: 1px solid #27272a;
}
.bee-prose :deep(th),
.bee-prose :deep(td) {
  border: 1px solid #27272a;
  padding: 0.3rem 0.5rem;
  text-align: left;
}
.bee-prose :deep(th) {
  background-color: #18181b;
  color: #fbbf24;
  font-weight: 600;
}
.bee-prose :deep(tr:nth-child(even) td) {
  background-color: rgba(24, 24, 27, 0.45);
}
@keyframes beeCaretBlink {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.2;
  }
}
.bee-stream-caret,
.bee-prose-streaming :deep(> :not(ul):not(ol):last-child::after),
.bee-prose-streaming :deep(> ul:last-child > li:last-child::after),
.bee-prose-streaming :deep(> ol:last-child > li:last-child::after) {
  content: '';
  display: inline-block;
  width: 6px;
  height: 13px;
  margin-left: 2px;
  border-radius: 1px;
  background-color: #fbbf24;
  vertical-align: -2px;
  animation: beeCaretBlink 1s ease-in-out infinite;
}
</style>
