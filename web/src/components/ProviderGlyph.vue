<script setup lang="ts">
import { computed } from 'vue'
import { Cpu } from 'lucide-vue-next'

const props = defineProps<{
  providerId: string
  class?: string
}>()

const kind = computed(() => (props.providerId || '').toLowerCase())
</script>

<template>
  <!-- Claude: clean geometric 8-ray spark -->
  <svg
    v-if="kind === 'claude'"
    viewBox="0 0 16 16"
    fill="none"
    stroke="currentColor"
    stroke-width="1.5"
    stroke-linecap="round"
    :class="props.class || 'w-3.5 h-3.5'"
  >
    <path d="M8 2v12M2 8h12M3.76 3.76l8.48 8.48M12.24 3.76l-8.48 8.48" />
  </svg>

  <!-- Codex: clean terminal prompt chevron + underscore -->
  <svg
    v-else-if="kind === 'codex'"
    viewBox="0 0 16 16"
    fill="none"
    stroke="currentColor"
    stroke-width="1.5"
    stroke-linecap="round"
    stroke-linejoin="round"
    :class="props.class || 'w-3.5 h-3.5'"
  >
    <rect x="2" y="2.5" width="12" height="11" rx="2" />
    <path d="M5 6.25L7.5 8 5 9.75M8.75 10h2.5" />
  </svg>

  <!-- Antigravity: precision hexagon with inner core -->
  <svg
    v-else-if="kind === 'antigravity'"
    viewBox="0 0 16 16"
    fill="none"
    stroke="currentColor"
    stroke-width="1.45"
    stroke-linejoin="round"
    :class="props.class || 'w-3.5 h-3.5'"
  >
    <polygon points="8,1.8 13.4,4.9 13.4,11.1 8,14.2 2.6,11.1 2.6,4.9" />
    <circle cx="8" cy="8" r="1.7" fill="currentColor" stroke="none" />
  </svg>

  <!-- Generic / Custom Agent -->
  <Cpu v-else :class="props.class || 'w-3.5 h-3.5'" />
</template>
