<script setup>
import { computed, nextTick, ref, watch } from 'vue'

const props = defineProps({ events: { type: Array, default: () => [] }, live: Boolean })
const box = ref(null)
const follow = ref(true)
const onlyIssues = ref(false)
const shown = computed(() => props.events.filter((e) => !onlyIssues.value || e.level !== 'info'))

watch(() => props.events.length, async () => {
  if (!follow.value) return
  await nextTick()
  box.value?.scrollTo({ top: box.value.scrollHeight, behavior: 'smooth' })
})
function onScroll() {
  const el = box.value
  if (el) follow.value = el.scrollHeight - el.scrollTop - el.clientHeight < 40
}
const tone = { warning: 'text-mustard', error: 'text-red' }
</script>

<template>
  <div class="card overflow-hidden">
    <div class="flex flex-wrap items-center justify-between gap-2 border-b border-rule px-4 py-2">
      <p class="mono text-xs uppercase tracking-wider text-ink-2">
        Live log <span v-if="live" class="ml-1 inline-block size-1.5 rounded-full bg-green align-middle animate-pulse" />
      </p>
      <label class="flex items-center gap-2 mono text-xs text-ink-2 cursor-pointer select-none min-h-8">
        <input v-model="onlyIssues" type="checkbox" class="accent-[var(--red)]" /> warnings only
      </label>
    </div>
    <div ref="box" class="mono h-[min(52vh,420px)] overflow-y-auto overscroll-contain px-4 py-3 text-[0.78rem] leading-relaxed" role="log" aria-live="polite" data-testid="log" @scroll="onScroll">
      <p v-if="!shown.length" class="text-ink-2">Waiting for the worker…</p>
      <div v-for="e in shown" :key="e.seq" class="flex gap-3" :class="e.kind === 'stage' ? 'mt-2 font-medium' : ''">
        <span class="hidden w-24 shrink-0 text-ink-2 sm:block">{{ e.stage.toLowerCase() }}</span>
        <span class="min-w-0 whitespace-pre-wrap break-words" :class="tone[e.level] || (e.kind === 'stage' ? 'text-ink' : 'text-ink-2')">{{ e.message }}</span>
      </div>
    </div>
  </div>
</template>
