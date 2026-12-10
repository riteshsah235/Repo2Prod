<script setup>
import { computed } from 'vue'

const props = defineProps({ card: Object })
const fmt = (v, suffix = '') => (v === null || v === undefined ? '—' : `${v}${suffix}`)
const rows = computed(() => {
  const c = props.card || {}
  return [
    { label: 'Test coverage', before: fmt(c.coverage_before, '%'), after: fmt(c.coverage_after, '%'), better: (c.coverage_after ?? 0) > (c.coverage_before ?? 0) },
    { label: 'Behaviour preserved', before: '—', after: c.golden_tests_recorded ? `${c.golden_tests_passed} / ${c.golden_tests_recorded}` : '—', better: c.golden_tests_recorded && c.golden_tests_passed === c.golden_tests_recorded },
    { label: 'Tests passing', before: '—', after: c.tests_generated ? `${c.tests_passed} / ${c.tests_generated}` : '—', better: c.tests_generated && c.tests_passed === c.tests_generated },
    { label: 'Secrets in code', before: fmt(c.secrets_found), after: c.secrets_found ? '0' : '—', better: c.secrets_found > 0 },
    { label: 'Hardcoded paths fixed', before: '—', after: fmt(c.hardcoded_paths_fixed), better: c.hardcoded_paths_fixed > 0 },
    { label: 'Lint issues', before: fmt(c.lint_errors_before), after: fmt(c.lint_errors_after), better: (c.lint_errors_after ?? 99) < (c.lint_errors_before ?? 0) },
    { label: 'Avg. complexity', before: fmt(c.complexity_before), after: fmt(c.complexity_after), better: (c.complexity_after ?? 99) <= (c.complexity_before ?? 0) },
    { label: 'API endpoints', before: '—', after: fmt(c.endpoints_generated), better: c.endpoints_generated > 0 },
  ]
})
</script>

<template>
  <div class="card overflow-hidden" data-testid="scorecard">
    <div class="grid grid-cols-[1fr_4.5rem_4.5rem] gap-x-3 border-b border-rule px-4 py-2 mono text-xs uppercase tracking-wider text-ink-2">
      <span>Metric</span><span class="text-right">Before</span><span class="text-right">After</span>
    </div>
    <div v-for="r in rows" :key="r.label" class="grid grid-cols-[1fr_4.5rem_4.5rem] gap-x-3 border-b border-rule/50 px-4 py-2.5 last:border-0">
      <span class="text-[0.95rem]">{{ r.label }}</span>
      <span class="mono text-right text-ink-2">{{ r.before }}</span>
      <span class="mono text-right" :class="r.better ? 'text-green' : ''">{{ r.after }}</span>
    </div>
  </div>
</template>
