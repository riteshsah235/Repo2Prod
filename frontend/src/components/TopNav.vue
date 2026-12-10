<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import ThemeToggle from './ThemeToggle.vue'

const route = useRoute()
const links = [
  { to: '/#try', label: 'Try it' },
  { to: '/#how', label: 'How it works' },
  { to: '/#proof', label: 'The proof' },
  { to: '/#scorecard', label: 'Scorecard' },
  { to: '/#safety', label: 'Safety' },
  { to: '/#languages', label: 'Languages' },
  { to: '/#faq', label: 'FAQ' },
]
const onRuns = computed(() => route.path.startsWith('/runs'))
</script>

<template>
  <header class="sticky top-0 z-40 border-b border-rule bg-paper/85 backdrop-blur supports-[backdrop-filter]:bg-paper/70">
    <nav class="wrap flex h-14 items-center gap-4" aria-label="Main">
      <RouterLink to="/" class="display text-xl shrink-0" aria-label="Repo2Prod home">R2P<span class="text-red">.</span></RouterLink>
      <div class="no-scrollbar flex flex-1 items-center gap-5 overflow-x-auto mono text-[0.78rem] uppercase tracking-wider text-ink-2 [mask-image:linear-gradient(90deg,#000_85%,transparent)] md:[mask-image:none]">
        <RouterLink v-for="l in links" :key="l.to" :to="l.to" class="whitespace-nowrap py-3 hover:text-ink transition-colors">{{ l.label }}</RouterLink>
      </div>
      <RouterLink to="/runs" class="mono text-[0.78rem] uppercase tracking-wider whitespace-nowrap py-3" :class="onRuns ? 'text-red' : 'text-ink-2 hover:text-ink'">My runs</RouterLink>
      <ThemeToggle />
    </nav>
  </header>
</template>
