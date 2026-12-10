<script setup>
import { computed } from 'vue'
import { statusMeta } from '../lib/format.js'

const props = defineProps({ status: String, outcome: String })
const meta = computed(() => {
  if (props.status === 'NEEDS_REVIEW' && props.outcome === 'REPORT') return { label: 'Report', tone: 'mustard' }
  return statusMeta(props.status)
})
const toneClass = { green: 'text-green', mustard: 'text-mustard', red: 'text-red', blue: 'text-blue', 'ink-2': 'text-ink-2' }
</script>

<template>
  <span class="pill" :class="toneClass[meta.tone]" data-testid="status-pill">
    <span v-if="meta.tone === 'blue'" class="size-1.5 rounded-full bg-current animate-pulse" />
    {{ meta.label }}
  </span>
</template>
