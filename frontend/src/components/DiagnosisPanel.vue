<script setup>
// "What went wrong and what to do now": the first thing a failed or draft run shows.
import { computed, ref } from 'vue'

const props = defineProps({ job: { type: Object, required: true } })
const copied = ref(false)
const d = computed(() => props.job.diagnosis)
const failed = computed(() => props.job.status === 'FAILED')

const details = computed(() => {
  const j = props.job
  const lines = [
    `Repo2Prod run ${j.id}`,
    `Repository: ${j.repo_full_name}${j.commit_sha ? ` @ ${j.commit_sha.slice(0, 7)}` : ''}`,
    `Status: ${j.status}${j.outcome ? ` (${j.outcome})` : ''}${j.language ? ` · ${j.language}` : ''}`,
  ]
  if (j.error_summary) lines.push(`Error: ${j.error_summary}`)
  for (const c of d.value?.checks || []) {
    lines.push(`Check failed: ${c.label} — ${c.summary}${c.error ? `\n  ${c.error}` : ''}`)
  }
  return lines.join('\n')
})

async function copy() {
  try {
    await navigator.clipboard.writeText(details.value)
    copied.value = true
    setTimeout(() => { copied.value = false }, 1600)
  } catch { /* clipboard blocked: nothing to do */ }
}
</script>

<template>
  <section
    v-if="d && (d.failure || d.checks?.length)"
    class="mt-4 rounded-xl border px-4 py-4 sm:px-5"
    :class="failed ? 'border-red/50' : 'border-rule'"
    role="alert"
    data-testid="diagnosis"
  >
    <template v-if="d.failure">
      <p class="kicker" :class="failed ? 'text-red' : ''">What went wrong</p>
      <p class="mt-1 font-semibold" data-testid="diagnosis-title">{{ d.failure.title }}</p>
      <p v-if="job.error_summary" class="mt-1 text-sm text-ink-2 break-words">{{ job.error_summary }}</p>
      <ol class="mt-3 list-decimal space-y-1 pl-5 text-sm">
        <li v-for="step in d.failure.steps" :key="step">{{ step }}</li>
      </ol>
    </template>
    <template v-if="d.checks?.length">
      <p class="kicker" :class="d.failure ? 'mt-4' : ''">Fix these first</p>
      <ol class="mt-2 space-y-3 text-sm" data-testid="diagnosis-checks">
        <li v-for="c in d.checks" :key="c.gate" class="break-words">
          <p><span class="font-semibold">{{ c.label }}</span><span class="text-ink-2"> · {{ c.summary }}</span></p>
          <pre v-if="c.error" class="mono mt-1 overflow-x-auto whitespace-pre-wrap rounded-lg bg-paper-2 px-3 py-2 text-xs">{{ c.error }}</pre>
          <p class="mt-1 text-ink-2">{{ c.fix }}</p>
        </li>
      </ol>
    </template>
    <button class="btn btn-ghost mt-4 text-sm" data-testid="copy-details" @click="copy">
      {{ copied ? 'Copied' : 'Copy error details' }}
    </button>
  </section>
</template>
