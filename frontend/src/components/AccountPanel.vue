<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, getToken, mcpCommand } from '../lib/api.js'

const route = useRoute()
const router = useRouter()
const me = ref(null)
const token = ref('')
const reveal = ref(false)
const copied = ref(false)
const busy = ref(false)
const error = ref('')

const SIGNIN_NOTES = {
  ok: { tone: 'ok', text: 'Signed in with GitHub. Your runs now follow your account.' },
  failed: { tone: 'bad', text: 'GitHub did not complete the sign-in. Try again.' },
  expired: { tone: 'bad', text: 'That sign-in link expired. Try again.' },
  unavailable: { tone: 'bad', text: 'GitHub sign-in is not set up on this server.' },
}
const note = ref(SIGNIN_NOTES[route.query.signin] || null)

const command = computed(() => mcpCommand(location.origin, reveal.value ? token.value : 'r2p_••••••••'))

onMounted(async () => {
  if (route.query.signin) router.replace({ query: {} })
  try {
    token.value = await getToken()
    me.value = await api.me()
  } catch (err) {
    error.value = err.message
  }
})

async function signIn() {
  busy.value = true
  try {
    const { url } = await api.githubSignIn()
    location.assign(url)
  } catch (err) {
    error.value = err.message
    busy.value = false
  }
}

async function copyCommand() {
  try {
    await navigator.clipboard.writeText(mcpCommand(location.origin, token.value))
    copied.value = true
    setTimeout(() => { copied.value = false }, 1600)
  } catch { /* clipboard blocked: the command is still selectable */ }
}
</script>

<template>
  <section class="mt-8 grid gap-4 md:grid-cols-2" aria-label="Account and coding agents">
    <p v-if="note" class="md:col-span-2 card px-4 py-3 text-sm" :class="note.tone === 'ok' ? 'border-green/50' : 'border-red/50 text-red'" role="status" data-testid="signin-note">{{ note.text }}</p>
    <div class="card p-5" data-testid="account">
      <p class="kicker mb-2">Account</p>
      <template v-if="me">
        <p v-if="me.github_login" class="text-ink">Signed in as <span class="mono">@{{ me.github_login }}</span>.</p>
        <p v-else class="text-ink-2">Guest session. Runs are tied to this browser.</p>
        <p class="mt-2 mono text-xs text-ink-2">{{ me.runs_today }} of {{ me.daily_limit }} runs used today</p>
        <button v-if="!me.github_login && me.github_signin" class="btn btn-solid mt-4 w-full sm:w-auto" :disabled="busy" @click="signIn">Sign in with GitHub</button>
        <p v-if="!me.github_login && me.github_signin" class="mt-2 text-xs text-ink-2">Keeps your runs across devices and raises your daily limit. Repo2Prod only reads your public profile.</p>
      </template>
      <div v-else-if="!error" class="skeleton h-12" />
      <p v-if="error" class="text-sm text-red" role="alert">{{ error }}</p>
    </div>
    <div class="card min-w-0 p-5" data-testid="agent-setup">
      <p class="kicker mb-2">Use it from your coding agent</p>
      <p class="text-sm text-ink-2">Repo2Prod is an MCP server. Add it to Claude Code, then ask: <em>“harden github.com/you/project with Repo2Prod”</em>.</p>
      <pre class="mono mt-3 overflow-x-auto rounded border border-rule bg-paper-3/60 p-3 text-[0.72rem] leading-relaxed" data-testid="mcp-command">{{ command }}</pre>
      <div class="mt-3 flex flex-wrap gap-2">
        <button class="btn btn-ghost" @click="copyCommand">{{ copied ? 'Copied ✓' : 'Copy command' }}</button>
        <button class="btn btn-ghost" :aria-pressed="reveal" @click="reveal = !reveal">{{ reveal ? 'Hide token' : 'Show token' }}</button>
      </div>
      <p class="mt-2 text-xs text-ink-2">The token is this browser's key. Anyone with it can start runs as you.</p>
    </div>
  </section>
</template>
