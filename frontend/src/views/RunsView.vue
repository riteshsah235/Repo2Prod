<script setup>
import { onMounted, ref } from 'vue'
import AccountPanel from '../components/AccountPanel.vue'
import StatusPill from '../components/StatusPill.vue'
import { api } from '../lib/api.js'
import { timeAgo } from '../lib/format.js'

const jobs = ref(null)
const error = ref('')
onMounted(async () => {
  try { jobs.value = await api.listJobs() } catch (err) { error.value = err.message; jobs.value = [] }
})
</script>

<template>
  <div class="wrap pt-10 pb-10 sm:pt-14">
    <p class="kicker mb-3">My runs</p>
    <h1 class="display text-[clamp(2.2rem,6vw,3.6rem)]">Every repo you have hardened.</h1>
    <p class="mt-3 text-ink-2">Runs are tied to this browser, or to your GitHub account once you sign in. Results are kept for 30 days.</p>
    <AccountPanel />
    <p v-if="error" class="mt-6 text-red" role="alert">{{ error }}</p>
    <div v-if="jobs === null" class="mt-8 space-y-3"><div v-for="i in 3" :key="i" class="skeleton h-16" /></div>
    <div v-else-if="!jobs.length" class="card mt-8 p-8 text-center">
      <p class="display text-2xl">No runs yet.</p>
      <RouterLink to="/#try" class="btn btn-solid mt-5">Harden your first repo</RouterLink>
    </div>
    <ul v-else class="mt-8 card divide-y divide-rule/60 overflow-hidden" data-testid="runs">
      <li v-for="j in jobs" :key="j.id">
        <RouterLink :to="`/runs/${j.id}`" class="flex flex-col gap-1.5 px-4 py-4 transition-colors hover:bg-paper-3/60 sm:flex-row sm:items-center sm:gap-4">
          <span class="mono min-w-0 flex-1 truncate">{{ j.repo_full_name }}</span>
          <span class="flex items-center gap-3">
            <StatusPill :status="j.status" :outcome="j.outcome" />
            <span class="mono text-xs text-ink-2 whitespace-nowrap">{{ timeAgo(j.created_at) }}</span>
          </span>
        </RouterLink>
      </li>
    </ul>
  </div>
</template>
