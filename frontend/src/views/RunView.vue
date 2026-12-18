<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import StageStepper from '../components/StageStepper.vue'
import LogConsole from '../components/LogConsole.vue'
import GateList from '../components/GateList.vue'
import ScorecardTable from '../components/ScorecardTable.vue'
import DiffViewer from '../components/DiffViewer.vue'
import StatusPill from '../components/StatusPill.vue'
import DiagnosisPanel from '../components/DiagnosisPanel.vue'
import { api, apiUrl, download, getToken } from '../lib/api.js'
import { streamEvents } from '../lib/sse.js'
import { MODE_LABELS, TERMINAL, duration } from '../lib/format.js'

const props = defineProps({ id: String })
const router = useRouter()
const job = ref(null)
const events = ref([])
const gatesLive = ref([])
const diff = ref(null)
const error = ref('')
const tab = ref('overview')
const busy = ref('')
const copied = ref(false)
let stop = null

const status = computed(() => job.value?.status)
const finished = computed(() => TERMINAL.includes(status.value))
const reached = computed(() => [...new Set(events.value.filter((e) => e.kind === 'stage').map((e) => e.stage))])
const gates = computed(() => (finished.value && job.value?.gates?.length ? job.value.gates : latestGates()))
const parts = computed(() => job.value?.report?.parts || [])
const endpoints = computed(() => job.value?.report?.endpoints || [])
const showAllEndpoints = ref(false)
const visibleEndpoints = computed(() => (showAllEndpoints.value ? endpoints.value : endpoints.value.slice(0, 8)))
const modeLabel = computed(() => {
  if (parts.value.length) return `${parts.value.length} parts, one adapter each`
  return MODE_LABELS[job.value?.report?.mode] || ''
})
// A GitHub repository gets a badge that always shows its latest run; local demos get this run's.
const badgeUrl = computed(() => {
  const full = job.value?.repo_full_name
  const path = job.value?.repo_url?.startsWith('https://github.com/') && full ? `/badge/repo/${full}.svg` : `/badge/${props.id}.svg`
  return `${location.origin}${apiUrl(path)}`
})

function latestGates() {
  const byName = new Map()
  for (const g of gatesLive.value) byName.set(g.name, g)
  return [...byName.values()]
}

async function load() {
  try {
    job.value = await api.getJob(props.id)
    const hasDiff = !['FAILED', 'CANCELLED'].includes(job.value.status)
    if (TERMINAL.includes(job.value.status) && hasDiff && !diff.value) {
      api.getDiff(props.id).then((d) => { diff.value = d }).catch(() => {})
    }
  } catch (err) {
    error.value = err.status === 404 ? 'This run does not exist, or it belongs to another browser.' : err.message
  }
}

function connect() {
  stop?.()
  events.value = []
  stop = streamEvents(apiUrl(`/jobs/${props.id}/events`), {
    getToken,
    onEvent(e) {
      events.value.push(e)
      if (e.kind === 'gate' && e.data) gatesLive.value.push(e.data)
      if (e.kind === 'stage' && job.value) job.value.status = e.stage
      if (e.kind === 'done') load()
    },
    onEnd: () => load(),
  })
}

onMounted(async () => {
  await load()
  if (job.value) connect()
})
onBeforeUnmount(() => stop?.())

async function act(kind) {
  busy.value = kind
  try {
    if (kind === 'cancel') { job.value = await api.cancel(props.id) }
    if (kind === 'rerun') {
      const next = await api.rerun(props.id)
      router.push({ name: 'run', params: { id: next.id } })
    }
    if (kind === 'zip' || kind === 'patch') await download(props.id, kind)
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = ''
  }
}
async function copyBadge() {
  const md = `[![Repo2Prod](${badgeUrl.value})](${location.origin}/runs/${props.id})`
  try { await navigator.clipboard.writeText(md); copied.value = true; setTimeout(() => { copied.value = false }, 1600) } catch { /* ignore */ }
}
const headline = computed(() => {
  const j = job.value
  if (!j) return ''
  if (j.status === 'COMPLETED') return 'Every gate passed. Your service is ready.'
  if (j.status === 'NEEDS_REVIEW' && j.outcome === 'REPORT') return 'Readiness report ready.'
  if (j.status === 'NEEDS_REVIEW') return 'Almost there. Some gates need a look.'
  if (j.status === 'FAILED') return 'This run stopped.'
  if (j.status === 'CANCELLED') return 'Cancelled.'
  if (j.status === 'QUEUED') return 'Waiting for a worker…'
  return 'Working on it…'
})
</script>

<template>
  <div class="wrap pt-8 pb-10 sm:pt-12">
    <div v-if="error && !job" class="card p-8 text-center">
      <p class="display text-2xl">{{ error }}</p>
      <RouterLink to="/" class="btn btn-solid mt-6">Start a new run</RouterLink>
    </div>

    <div v-else-if="!job" class="space-y-4" aria-busy="true">
      <div class="skeleton h-6 w-40" /><div class="skeleton h-14 w-3/4" /><div class="skeleton h-24 w-full" />
    </div>

    <template v-else>
      <header class="mb-8">
        <div class="flex flex-wrap items-center gap-3">
          <p class="kicker">Run · {{ job.id.slice(0, 8) }}</p>
          <StatusPill :status="job.status" :outcome="job.outcome" />
          <span class="mono text-xs text-ink-2">{{ duration(job.started_at || job.created_at, job.finished_at) }}</span>
        </div>
        <h1 class="display mt-3 text-[clamp(2rem,6vw,3.6rem)] break-words" data-testid="run-headline">{{ headline }}</h1>
        <p class="mono mt-3 text-sm text-ink-2 break-words">
          <a :href="job.repo_url.replace(/\.git$/, '')" target="_blank" rel="noopener noreferrer" class="break-all hover:text-ink underline decoration-rule underline-offset-4">{{ job.repo_full_name }}</a>
          <span v-if="job.commit_sha"> @ {{ job.commit_sha.slice(0, 7) }}</span>
          <span v-if="job.language"> · {{ job.language }}</span>
        </p>
        <p v-if="finished && modeLabel" class="mt-1 text-sm text-ink-2" data-testid="run-mode">{{ modeLabel }}</p>
        <DiagnosisPanel v-if="finished && job.diagnosis" :job="job" />
        <p v-else-if="job.error_summary && job.status === 'FAILED'" class="mt-4 rounded-xl border border-red/50 px-4 py-3 text-red" role="alert">{{ job.error_summary }}</p>
        <p v-if="error" class="mt-4 text-red" role="alert">{{ error }}</p>

        <div class="mt-6 flex flex-wrap gap-2">
          <a v-if="job.pr_url" :href="job.pr_url" target="_blank" rel="noopener noreferrer" class="btn btn-solid">Open pull request ↗</a>
          <template v-if="finished && job.status !== 'FAILED' && job.status !== 'CANCELLED'">
            <button class="btn" :class="job.pr_url ? 'btn-ghost' : 'btn-solid'" :disabled="busy === 'zip'" data-testid="download-zip" @click="act('zip')">Download repo (.zip)</button>
            <button class="btn btn-ghost" :disabled="busy === 'patch'" @click="act('patch')">Download patch</button>
          </template>
          <button v-if="!finished" class="btn btn-ghost" :disabled="busy === 'cancel'" data-testid="cancel" @click="act('cancel')">Cancel run</button>
          <button v-if="finished" class="btn btn-ghost" :disabled="busy === 'rerun'" @click="act('rerun')">Run again</button>
        </div>
      </header>

      <StageStepper :status="job.status" :reached="reached" class="mb-8" />

      <div v-if="finished && job.status !== 'FAILED' && job.status !== 'CANCELLED'" class="mb-6 flex gap-1 overflow-x-auto no-scrollbar border-b border-rule" role="tablist">
        <button v-for="t in [['overview', 'Overview'], ['changes', `Changes${diff ? ` (${diff.files.length})` : ''}`], ['pr', 'PR text']]" :key="t[0]"
          role="tab" :aria-selected="tab === t[0]" class="-mb-px whitespace-nowrap border-b-2 px-4 py-3 font-semibold transition-colors"
          :class="tab === t[0] ? 'border-red text-ink' : 'border-transparent text-ink-2 hover:text-ink'" @click="tab = t[0]">{{ t[1] }}</button>
      </div>

      <Transition name="fade" mode="out-in">
        <div v-if="tab === 'overview' || !finished" key="overview" class="grid gap-6 lg:grid-cols-[1.35fr_1fr]">
          <div class="min-w-0 space-y-6">
            <div v-if="parts.length" class="card overflow-hidden" data-testid="parts">
              <p class="kicker px-5 pt-5 pb-3">Parts</p>
              <ul class="divide-y divide-rule/60 border-t border-rule/60">
                <li v-for="p in parts" :key="p.part" class="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3">
                  <span class="mono font-semibold">{{ p.part }}/</span>
                  <span class="min-w-0 flex-1 text-ink-2">{{ p.language }}</span>
                  <span class="mono text-sm">
                    <span class="text-green">{{ p.gates_passed }} ✓</span>
                    <span v-if="p.gates_failed" class="ml-2 text-red">{{ p.gates_failed }} ✕</span>
                    <span v-if="p.endpoints" class="ml-2 text-ink-2">· {{ p.endpoints }} endpoints</span>
                  </span>
                </li>
              </ul>
            </div>
            <LogConsole :events="events" :live="!finished" />
            <div v-if="finished && endpoints.length" class="card p-5" data-testid="endpoints">
              <p class="kicker mb-3">Endpoints</p>
              <ul class="space-y-2">
                <li v-for="e in visibleEndpoints" :key="(e.part || '') + e.route" class="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                  <span class="mono text-xs text-blue">POST</span>
                  <span class="mono min-w-0 break-all text-sm"><span v-if="e.part" class="text-ink-2">{{ e.part }}</span>{{ e.route }}</span>
                  <span v-if="e.golden" class="ml-auto mono text-xs text-green">{{ e.golden }} golden</span>
                </li>
              </ul>
              <button v-if="endpoints.length > 8" class="btn btn-ghost mt-4 w-full" @click="showAllEndpoints = !showAllEndpoints">
                {{ showAllEndpoints ? 'Show fewer' : `Show all ${endpoints.length}` }}
              </button>
            </div>
            <div v-if="job.report?.excluded?.length" class="card p-5">
              <p class="kicker mb-3">Left for a human</p>
              <ul class="space-y-2 text-sm">
                <li v-for="x in job.report.excluded" :key="x.name"><span class="mono break-all">{{ x.name }}</span> <span class="text-ink-2">· {{ x.reason }}</span></li>
              </ul>
            </div>
          </div>
          <div class="min-w-0 space-y-6">
            <div v-if="gates.length">
              <p class="kicker mb-3">Gates</p>
              <GateList :gates="gates" />
            </div>
            <div v-if="job.scorecard">
              <p class="kicker mb-3">Scorecard</p>
              <ScorecardTable :card="job.scorecard" />
            </div>
            <div v-if="job.report?.secrets?.length" class="card border-red/50 p-5">
              <p class="kicker mb-2">Rotate these keys</p>
              <p class="mb-3 text-sm text-ink-2">They were committed to git and are still in its history.</p>
              <ul class="space-y-1.5"><li v-for="s in job.report.secrets" :key="s.env_name + s.line" class="mono text-sm break-all">{{ s.env_name }} <span class="text-ink-2">· {{ s.file }}:{{ s.line }} · {{ s.masked }}</span></li></ul>
            </div>
            <div v-if="job.status === 'COMPLETED'" class="card p-5">
              <p class="kicker mb-3">Share the badge</p>
              <p class="mb-3 text-sm text-ink-2">Add it to your README. It always shows the latest run of this repository.</p>
              <img :src="badgeUrl" alt="Repo2Prod badge" class="h-5" />
              <button class="btn btn-ghost mt-4 w-full" @click="copyBadge">{{ copied ? 'Copied ✓' : 'Copy Markdown' }}</button>
            </div>
          </div>
        </div>
        <div v-else-if="tab === 'changes'" key="changes">
          <DiffViewer v-if="diff" :files="diff.files" :patch="diff.patch" :truncated="diff.truncated" />
          <div v-else class="skeleton h-40" />
        </div>
        <div v-else key="pr" class="card p-5 sm:p-6">
          <pre class="mono whitespace-pre-wrap break-words text-[0.8rem] leading-relaxed">{{ job.report?.pr_body || 'No PR description.' }}</pre>
        </div>
      </Transition>
    </template>
  </div>
</template>
