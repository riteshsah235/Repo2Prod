<script setup>
import { ref } from 'vue'

const current = ref(document.documentElement.dataset.theme || '')
function toggle() {
  const dark = current.value ? current.value === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches
  current.value = dark ? 'light' : 'dark'
  document.documentElement.dataset.theme = current.value
  try { localStorage.setItem('r2p-theme', current.value) } catch { /* private mode */ }
}
</script>

<template>
  <button type="button" class="grid size-9 shrink-0 place-items-center rounded-full border border-rule text-sm hover:bg-paper-2 transition-colors" aria-label="Toggle light and dark theme" @click="toggle">◐</button>
</template>
