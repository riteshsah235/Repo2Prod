<script setup>
import { computed } from 'vue'
import { STAGES, TERMINAL } from '../lib/format.js'

const props = defineProps({ status: String, reached: { type: Array, default: () => [] } })

const states = computed(() => {
  const terminal = TERMINAL.includes(props.status)
  const current = STAGES.findIndex((s) => s.key === props.status)
  return STAGES.map((s, i) => {
    const seen = props.reached.includes(s.key)
    if (!terminal && i === current) return 'active'
    if (props.status === 'FAILED' && seen && i === lastSeenIndex()) return 'failed'
    if (seen) return 'done'
    return terminal ? 'skipped' : 'todo'
  })
})
function lastSeenIndex() {
  let last = -1
  STAGES.forEach((s, i) => { if (props.reached.includes(s.key)) last = i })
  return last
}
</script>

<template>
  <ol class="grid grid-cols-3 gap-1.5 sm:gap-2 lg:grid-cols-9 lg:gap-1.5" aria-label="Pipeline progress" data-testid="stepper">
    <li
      v-for="(s, i) in STAGES" :key="s.key"
      class="flex min-w-0 flex-col items-start gap-1.5 rounded-xl border px-2.5 py-2 transition-colors sm:flex-row sm:items-center sm:gap-3 sm:px-3 sm:py-2.5 lg:flex-col lg:items-start lg:gap-1.5 lg:px-2.5"
      :class="{
        'border-ink bg-paper-2': states[i] === 'active',
        'border-rule bg-paper-2': states[i] === 'done',
        'border-red/60': states[i] === 'failed',
        'border-rule/50 opacity-55': states[i] === 'todo' || states[i] === 'skipped',
      }"
      :aria-current="states[i] === 'active' ? 'step' : undefined"
    >
      <span class="grid size-6 shrink-0 place-items-center rounded-full mono text-[0.7rem]"
        :class="{
          'bg-ink text-paper': states[i] === 'active',
          'bg-green text-paper': states[i] === 'done',
          'bg-red text-paper': states[i] === 'failed',
          'border border-rule text-ink-2': states[i] === 'todo' || states[i] === 'skipped',
        }">
        <span v-if="states[i] === 'done'">✓</span>
        <span v-else-if="states[i] === 'failed'">!</span>
        <span v-else-if="states[i] === 'active'" class="size-2 rounded-full bg-paper animate-pulse" />
        <span v-else>{{ i + 1 }}</span>
      </span>
      <span class="min-w-0 max-w-full">
        <span class="block truncate text-sm font-semibold leading-tight sm:text-base">{{ s.label }}</span>
        <span class="hidden text-xs text-ink-2 leading-snug sm:block lg:hidden">{{ s.blurb }}</span>
      </span>
    </li>
  </ol>
</template>
