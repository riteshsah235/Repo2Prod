<script setup>
import { computed } from 'vue'
import { groupGates } from '../lib/format.js'

const props = defineProps({ gates: { type: Array, default: () => [] } })
const groups = computed(() => groupGates(props.gates))
</script>

<template>
  <div class="card divide-y divide-rule/60" data-testid="gates">
    <section v-for="group in groups" :key="group.part || 'all'">
      <p v-if="group.part" class="mono px-4 pt-3 pb-1 text-xs uppercase tracking-wider text-ink-2">{{ group.part }}/</p>
      <ul class="divide-y divide-rule/60">
        <li v-for="g in group.gates" :key="g.name">
          <details class="group">
            <summary class="flex cursor-pointer list-none items-center gap-3 px-4 py-3 [&::-webkit-details-marker]:hidden">
              <span class="grid size-6 shrink-0 place-items-center rounded-full mono text-[0.7rem]"
                :class="g.skipped ? 'border border-rule text-ink-2' : g.passed ? 'bg-green text-paper' : 'bg-red text-paper'">
                {{ g.skipped ? '–' : g.passed ? '✓' : '✕' }}
              </span>
              <span class="min-w-0 flex-1">
                <span class="block font-semibold">{{ g.label }}</span>
                <span class="block text-sm text-ink-2 truncate">{{ g.summary }}</span>
              </span>
              <span v-if="g.output" class="mono text-xs text-ink-2 transition-transform group-open:rotate-90" aria-hidden="true">›</span>
            </summary>
            <pre v-if="g.output" class="mono mx-4 mb-4 max-h-72 overflow-auto rounded-lg bg-paper p-3 text-[0.72rem] leading-relaxed whitespace-pre-wrap break-words">{{ g.output }}</pre>
          </details>
        </li>
      </ul>
    </section>
  </div>
</template>
