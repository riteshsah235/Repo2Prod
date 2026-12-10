<script setup>
const before = [
  { name: 'final_FINAL.ipynb', note: '62 cells, out of order', tone: 'text-ink-2' },
  { name: 'app.py', note: '900 lines, no functions', tone: 'text-ink-2' },
  { name: 'API_KEY = "sk-proj-…"', note: 'committed secret', tone: 'text-red' },
  { name: '"C:/Users/admin/data.csv"', note: 'hardcoded path', tone: 'text-red' },
]
const after = ['src/core.py', 'src/config.py', 'api/main.py', 'tests/test_golden.py', 'Dockerfile', 'render.yaml', '.github/workflows/ci.yml']
const gates = ['Lint', 'Tests', 'Behaviour', 'Boot', 'Secrets']
</script>

<template>
  <div class="relative mx-auto w-full max-w-[440px] select-none" aria-hidden="true">
    <div class="card p-4 rotate-[-1.2deg]">
      <p class="mono text-[0.7rem] uppercase tracking-wider text-ink-2 mb-3">Before</p>
      <ul class="space-y-2">
        <li v-for="f in before" :key="f.name" class="flex items-baseline justify-between gap-3 rounded-lg bg-paper px-3 py-2">
          <span class="mono text-[0.78rem] truncate" :class="f.tone">{{ f.name }}</span>
          <span class="text-[0.72rem] text-ink-2 whitespace-nowrap">{{ f.note }}</span>
        </li>
      </ul>
    </div>
    <div class="my-3 flex items-center justify-center gap-3 mono text-[0.72rem] uppercase tracking-wider text-ink-2">
      <span class="h-px w-10 bg-rule" /> one click <span class="h-px w-10 bg-rule" />
    </div>
    <div class="card p-4 rotate-[0.8deg] border-ink/40">
      <div class="mb-3 flex items-center justify-between">
        <p class="mono text-[0.7rem] uppercase tracking-wider text-ink-2">After · pull request</p>
        <span class="pill text-green">Ready</span>
      </div>
      <ul class="grid grid-cols-2 gap-x-3 gap-y-1.5">
        <li v-for="(f, i) in after" :key="f" class="mono text-[0.74rem] truncate appear" :style="{ animationDelay: `${0.25 + i * 0.12}s` }">
          <span class="text-green">+</span> {{ f }}
        </li>
      </ul>
      <div class="mt-4 flex flex-wrap gap-1.5">
        <span v-for="(g, i) in gates" :key="g" class="pill text-green appear" :style="{ animationDelay: `${1.2 + i * 0.18}s` }">✓ {{ g }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.appear { opacity: 0; animation: appear 0.4s ease forwards; }
@keyframes appear { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
</style>
