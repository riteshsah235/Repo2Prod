<script setup>
defineProps({ num: String, kicker: String, title: String })
</script>

<template>
  <div class="mb-8 max-w-3xl">
    <p class="kicker mb-3">{{ num }} · {{ kicker }}</p>
    <h2 class="display text-[clamp(2rem,5.2vw,3rem)]">{{ title }}</h2>
    <p v-if="$slots.default" class="mt-4 text-lg text-ink-2 leading-relaxed"><slot /></p>
  </div>
</template>
