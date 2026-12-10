<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { api, newIdempotencyKey } from '../lib/api.js'
import { isGithubUrl } from '../lib/format.js'

const props = defineProps({ compact: Boolean })
const router = useRouter()
const url = ref('')
const error = ref('')
const busy = ref(false)
let key = newIdempotencyKey()
const allowLocal = ref(false)
onMounted(async () => {
  try { allowLocal.value = !!(await api.meta()).features?.local_repos } catch { /* offline */ }
})
const accepts = (value) => isGithubUrl(value) || (allowLocal.value && value.trim().startsWith('/'))
const valid = computed(() => accepts(url.value))

async function submit() {
  error.value = ''
  const value = url.value.trim()
  if (!accepts(value)) {
    error.value = 'Paste a public GitHub repository URL, like https://github.com/owner/repo'
    return
  }
  busy.value = true
  try {
    const job = await api.createJob(value, key)
    key = newIdempotencyKey()
    router.push({ name: 'run', params: { id: job.id } })
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form class="w-full" novalidate @submit.prevent="submit">
    <label for="repo-url" class="sr-only">GitHub repository URL</label>
    <div class="flex flex-col gap-2 sm:flex-row sm:items-stretch sm:gap-0 sm:rounded-full sm:border-[1.6px] sm:border-ink sm:bg-paper-2 sm:p-1 transition-shadow focus-within:shadow-[0_0_0_4px_color-mix(in_srgb,var(--red)_25%,transparent)]">
      <input
        id="repo-url"
        v-model="url"
        type="url"
        inputmode="url"
        autocomplete="off"
        autocapitalize="off"
        spellcheck="false"
        placeholder="https://github.com/you/hackathon-project"
        class="min-h-[52px] w-full min-w-0 rounded-full border-[1.6px] border-ink bg-paper-2 px-5 text-base outline-none placeholder:text-ink-2/70 sm:border-0 sm:bg-transparent"
        :aria-invalid="!!error"
        aria-describedby="repo-url-help"
        data-testid="repo-url"
        @input="error = ''"
      />
      <button type="submit" class="btn btn-solid min-h-[52px] px-6 text-base" :disabled="busy" data-testid="submit-repo">
        <span v-if="busy" class="size-4 rounded-full border-2 border-current border-t-transparent animate-spin" aria-hidden="true" />
        {{ busy ? 'Starting…' : 'Harden it' }}
      </button>
    </div>
    <p id="repo-url-help" class="mt-3 text-sm min-h-5" :class="error ? 'text-red' : 'text-ink-2'" role="status" aria-live="polite">
      <template v-if="error">{{ error }}</template>
      <template v-else-if="!props.compact">Public GitHub repos · up to 50 MB · Python 3.11+ and Jupyter · free</template>
      <template v-else-if="url && valid">Looks good. Press Enter.</template>
    </p>
  </form>
</template>
