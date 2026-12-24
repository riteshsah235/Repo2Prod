<script setup>
import TopNav from './components/TopNav.vue'
</script>

<template>
  <a href="#main" class="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 btn btn-solid">Skip to content</a>
  <TopNav />
  <main id="main">
    <RouterView v-slot="{ Component, route }">
      <Transition name="fade" mode="out-in">
        <component :is="Component" :key="route.name === 'run' ? route.params.id : route.name" />
      </Transition>
    </RouterView>
  </main>
  <footer class="border-t border-rule mt-24">
    <div class="wrap py-10 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between text-ink-2 text-sm">
      <p class="mono">REPO2PROD · prototype to production, proven by execution</p>
      <p class="mono">&copy; 2026 Repo2Prod. All rights reserved.</p>
    </div>
    <nav class="wrap -mt-4 pb-10 flex flex-wrap gap-x-5 gap-y-2 mono text-[0.72rem] uppercase tracking-wider text-ink-2" aria-label="Project">
      <a href="https://github.com/riteshsah235/Repo2Prod" target="_blank" rel="noreferrer" class="hover:text-ink transition-colors">Source</a>
      <a href="https://github.com/riteshsah235/Repo2Prod#start-here-if-you-are-a-student" target="_blank" rel="noreferrer" class="hover:text-ink transition-colors">Student guide</a>
      <a href="https://github.com/riteshsah235" target="_blank" rel="noreferrer" class="hover:text-ink transition-colors">Ask on GitHub</a>
      <a href="https://github.com/riteshsah235/Repo2Prod/issues/new/choose" target="_blank" rel="noreferrer" class="hover:text-ink transition-colors">Report a bug</a>
      <a href="https://github.com/riteshsah235/Repo2Prod/blob/main/CONTRIBUTING.md" target="_blank" rel="noreferrer" class="hover:text-ink transition-colors">Contributing</a>
    </nav>
  </footer>
</template>
