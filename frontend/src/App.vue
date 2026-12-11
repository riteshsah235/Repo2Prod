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
      <p class="mono">Python · JS/TS · Go · Java · Rust · Ruby · PHP · C# · and the rest</p>
    </div>
  </footer>
</template>
