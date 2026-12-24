<script setup>
import { onMounted, ref } from 'vue'
import UrlForm from '../components/UrlForm.vue'
import PipelineVisual from '../components/PipelineVisual.vue'
import SectionHead from '../components/SectionHead.vue'
import { STAGES } from '../lib/format.js'
import { api } from '../lib/api.js'

const languages = ref([
  { name: 'Python + Jupyter', status: 'stable', detail: 'FastAPI service, pytest' },
  { name: 'JavaScript / TypeScript', status: 'stable', detail: 'node:http service, node:test' },
  { name: 'Go', status: 'stable', detail: 'net/http service, go test' },
  { name: 'Java', status: 'stable', detail: 'JDK HttpServer, JUnit 5, Maven' },
  { name: 'Rust', status: 'stable', detail: 'std-only HTTP service, cargo test' },
  { name: 'Ruby', status: 'stable', detail: 'stdlib HTTP service, minitest' },
  { name: 'PHP', status: 'stable', detail: 'built-in router, FrankenPHP image' },
  { name: 'Mixed repos', status: 'stable', detail: 'one adapter per folder, docker compose' },
  { name: 'Kotlin, Elixir, Dart, C/C++', status: 'stable', detail: 'build, test, boot, Dockerfile and CI' },
  { name: 'C#, Swift, Scala', status: 'build', detail: 'build, test, boot, Dockerfile and CI' },
  { name: 'Static sites, any Dockerfile, every other language', status: 'any', detail: 'nginx image, CI, or a starter Dockerfile and report' },
])
const STATUS_TONE = { stable: 'text-green', beta: 'text-blue', build: 'text-mustard', any: 'text-ink-2', report: 'text-ink-2' }
onMounted(async () => {
  try { languages.value = (await api.meta()).languages } catch { /* keep defaults */ }
})

const stats = [
  { value: '9', label: 'pipeline stages, all visible live as they run' },
  { value: '0', label: 'prompts or YAML files for you to write' },
  { value: '≤ 15 min', label: 'hard time budget per run, with a 3-try heal cap' },
  { value: '$0', label: 'to host the service it gives you, on Render’s free plan' },
]
const scorecard = [
  ['Test coverage', '0%', '96%'],
  ['Behaviour preserved', '—', '13 / 13'],
  ['Secrets in code', '1', '0'],
  ['Hardcoded paths', '1', '0'],
  ['Lint errors', '3', '1'],
  ['Avg. complexity', '1.3', '1.2'],
]
const safety = [
  { title: 'Sandboxed execution', body: 'Your code runs as an unprivileged user in its own namespaces, with no network during tests and boot checks. Installs reach only an allowlist of package registries, and time, memory, disk and process limits stop runaway jobs.' },
  { title: 'Secrets never leave', body: 'Keys are masked before any log or AI prompt, moved to environment variables, and listed in the PR so you can rotate them.' },
  { title: 'Tests are frozen', body: 'Once tests are generated, the repair loop may only edit source files. Skipped tests and assert-free tests fail a gate.' },
  { title: 'You always merge', body: 'Repo2Prod opens a branch and a pull request. It never pushes to your default branch.' },
]
const faqs = [
  { q: 'What does “production-ready” mean here?', a: 'Your logic lives in importable modules, configuration comes from environment variables, there is an HTTP API with a health check, a pinned dependency list, a Dockerfile, a CI workflow, tests with coverage and a README. Every one of those is checked by a gate before the PR is marked ready.' },
  { q: 'How do you know the refactor did not break anything?', a: 'Before changing a line, Repo2Prod runs your original functions on sample inputs and records the outputs. Those become golden tests. If the new code returns anything different, the behaviour gate fails and you get a draft PR instead.' },
  { q: 'Does it need an AI key?', a: 'No. Analysis, extraction, packaging, testing and the gates are deterministic. When an Anthropic key is configured, a coding agent also attempts to repair failing gates, inside the same budget.' },
  { q: 'Which languages work?', a: 'Every repo gets a result. Python and Jupyter, JavaScript and TypeScript, Go, Java, Rust, Ruby and PHP get the full treatment: golden tests recorded from your code, an HTTP service built on the standard library, a Dockerfile and CI. C#, Kotlin, Scala, Swift, Elixir, Dart and C/C++ are built, tested and booted with their own toolchain and shipped with a Dockerfile and CI. Static sites are served by nginx, a repo with its own Dockerfile keeps it, and any other language gets a starter Dockerfile, CI and a readiness report. A repo with several languages gets one adapter per folder and a docker-compose file.' },
  { q: 'Can my coding agent use it?', a: 'Yes. Repo2Prod is an MCP server. Open My runs, copy the one-line command and paste it into Claude Code (or any MCP client). Your agent can then start runs, wait for the result, read what went wrong and fetch the patch.' },
  { q: 'How do I run it again after fixing something?', a: 'Press Run again on the run page, or comment /repo2prod rerun on the pull request Repo2Prod opened. Only the repository’s owners, members and collaborators can trigger a re-run from a comment.' },
  { q: 'Where does my code go?', a: 'It is cloned into a temporary workspace, processed in a sandbox and deleted when the run ends. Only the diff, logs and scorecard are kept, for 30 days.' },
  { q: 'Something is broken, or I want to change it. Where do I go?', a: 'The source, the student guide, the issue forms and CONTRIBUTING.md are linked in the footer. Open an issue, or reach Ritesh on GitHub, and a run ID plus the request ID from an error page is enough for most reports. A fix as a pull request is just as welcome.' },
]
</script>

<template>
  <div>
    <!-- Hero -->
    <section id="try" class="wrap pt-10 pb-16 sm:pt-16 lg:pt-20">
      <div class="grid grid-cols-[minmax(0,1fr)] items-center gap-12 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <div>
          <p class="kicker mb-5">Open beta · every language, every repo</p>
          <h1 class="display text-[clamp(2.7rem,8.2vw,5.6rem)]">
            Messy prototype in.<br />
            <span class="text-red">Tested service</span> out.
          </h1>
          <p class="mt-6 max-w-xl text-[clamp(1.1rem,2.2vw,1.35rem)] leading-relaxed text-ink-2">
            Paste a GitHub URL. Repo2Prod extracts your logic, moves secrets out of the code,
            wraps it in an API and a container, and opens a pull request only when its tests
            prove the code still does what it did before.
          </p>
          <div class="mt-8 max-w-2xl"><UrlForm /></div>
        </div>
        <PipelineVisual />
      </div>
      <div class="mt-14 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div v-for="s in stats" :key="s.label" class="card p-4 sm:p-5">
          <p class="display text-[clamp(1.6rem,4vw,2.2rem)]">{{ s.value }}</p>
          <p class="mt-2 text-sm text-ink-2 leading-snug">{{ s.label }}</p>
        </div>
      </div>
    </section>

    <!-- How it works -->
    <section id="how" class="wrap py-16">
      <SectionHead num="01" kicker="How it works" title="Deterministic tools first. AI only where judgement is needed.">
        A bounded state machine with nine stages. Each one streams its log to your screen, and
        hard gates, not a model, decide whether the result is ready.
      </SectionHead>
      <ol class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <li v-for="(s, i) in STAGES" :key="s.key" class="card p-5 transition-transform hover:-translate-y-0.5">
          <p class="mono text-xs text-red">{{ String(i + 1).padStart(2, '0') }}</p>
          <p class="display mt-2 text-2xl">{{ s.label }}</p>
          <p class="mt-1 text-ink-2">{{ s.blurb }}</p>
        </li>
      </ol>
    </section>

    <!-- Proof -->
    <section id="proof" class="wrap py-16">
      <SectionHead num="02" kicker="The proof" title="Passing tests mean your code still behaves the same.">
        Tests written against new code only prove the new code agrees with itself. Repo2Prod
        records what your original code returns first, then holds the refactor to it.
      </SectionHead>
      <div class="grid gap-4 lg:grid-cols-2">
        <div class="card overflow-hidden">
          <p class="mono border-b border-rule px-4 py-2 text-xs uppercase tracking-wider text-ink-2">1 · run the original</p>
          <pre class="mono overflow-x-auto p-4 text-[0.8rem] leading-relaxed"><code><span class="text-ink-2"># app.py, as you wrote it</span>
def score(values, weight=2.0):
    total = sum(v * weight for v in values)
    return round(math.sqrt(abs(total)), 4)

<span class="text-ink-2"># recorded inside the sandbox</span>
score([1, 2, 3])  <span class="text-green">→ 3.4641</span></code></pre>
        </div>
        <div class="card overflow-hidden">
          <p class="mono border-b border-rule px-4 py-2 text-xs uppercase tracking-wider text-ink-2">2 · hold the refactor to it</p>
          <pre class="mono overflow-x-auto p-4 text-[0.8rem] leading-relaxed"><code><span class="text-ink-2"># tests/test_golden.py, generated and frozen</span>
def test_matches_original_behaviour(case):
    fn = getattr(src.core, case["func"])
    assert _close(fn(**case["args"]), case["expected"])

<span class="text-ink-2"># and over HTTP</span>
POST /run/score {"values": [1, 2, 3]}  <span class="text-green">→ 3.4641</span></code></pre>
        </div>
      </div>
    </section>

    <!-- Scorecard -->
    <section id="scorecard" class="wrap py-16">
      <SectionHead num="03" kicker="Scorecard" title="Every PR carries a before and after you can check.">
        Measured, not estimated: coverage from each language's own test runner, complexity from
        radon and lizard, secrets from the scanner, behaviour from the golden tests. This one is
        from our Python test repo.
      </SectionHead>
      <div class="card max-w-2xl overflow-hidden">
        <div class="grid grid-cols-[1fr_auto_auto] gap-x-6 border-b border-rule px-5 py-3 mono text-xs uppercase tracking-wider text-ink-2">
          <span>Metric</span><span class="w-16 text-right">Before</span><span class="w-16 text-right">After</span>
        </div>
        <div v-for="row in scorecard" :key="row[0]" class="grid grid-cols-[1fr_auto_auto] gap-x-6 border-b border-rule/60 px-5 py-3 last:border-0">
          <span>{{ row[0] }}</span>
          <span class="mono w-16 text-right text-ink-2">{{ row[1] }}</span>
          <span class="mono w-16 text-right text-green">{{ row[2] }}</span>
        </div>
      </div>
    </section>

    <!-- Safety -->
    <section id="safety" class="wrap py-16">
      <SectionHead num="04" kicker="Safety" title="Built to run code you did not write." />
      <div class="grid gap-3 sm:grid-cols-2">
        <div v-for="s in safety" :key="s.title" class="card p-5">
          <p class="display text-xl">{{ s.title }}</p>
          <p class="mt-2 text-ink-2 leading-relaxed">{{ s.body }}</p>
        </div>
      </div>
    </section>

    <!-- Languages -->
    <section id="languages" class="wrap py-16">
      <SectionHead num="05" kicker="Languages" title="One core, one adapter per language.">
        Each adapter knows one language and ships behind its own gates. Repos with several
        languages get one adapter per folder, and a repo in any other language still gets a
        Dockerfile, CI and a readiness report instead of an error.
      </SectionHead>
      <ul class="card max-w-2xl divide-y divide-rule/60">
        <li v-for="l in languages" :key="l.name" class="flex items-center justify-between gap-4 px-5 py-3.5">
          <span class="min-w-0">
            <span class="block">{{ l.name }}</span>
            <span v-if="l.detail" class="mono block text-xs text-ink-2">{{ l.detail }}</span>
          </span>
          <span class="pill shrink-0" :class="STATUS_TONE[l.status] || 'text-ink-2'">{{ l.status }}</span>
        </li>
      </ul>
    </section>

    <!-- FAQ -->
    <section id="faq" class="wrap py-16">
      <SectionHead num="06" kicker="FAQ" title="Questions people ask first." />
      <div class="max-w-3xl divide-y divide-rule border-y border-rule">
        <details v-for="f in faqs" :key="f.q" class="group py-1">
          <summary class="flex cursor-pointer list-none items-center justify-between gap-4 py-4 text-lg font-semibold [&::-webkit-details-marker]:hidden">
            {{ f.q }}
            <span class="mono text-red transition-transform group-open:rotate-45" aria-hidden="true">+</span>
          </summary>
          <p class="pb-5 text-ink-2 leading-relaxed">{{ f.a }}</p>
        </details>
      </div>
    </section>

    <section class="wrap py-16">
      <div class="card p-6 sm:p-10">
        <p class="kicker mb-3">Try it now</p>
        <h2 class="display text-[clamp(1.9rem,5vw,3rem)] max-w-2xl">Your hackathon project deserves a second life.</h2>
        <div class="mt-6 max-w-2xl"><UrlForm compact /></div>
      </div>
    </section>
  </div>
</template>
