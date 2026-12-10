<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ files: { type: Array, default: () => [] }, patch: { type: String, default: '' }, truncated: Boolean })
const wrap = ref(false)
const open = ref(new Set())

// Split the unified patch into per-file chunks keyed by path.
const chunks = computed(() => {
  const map = {}
  let current = null
  for (const line of props.patch.split('\n')) {
    if (line.startsWith('diff --git ')) {
      const m = / b\/(.+)$/.exec(line)
      current = m ? m[1] : line
      map[current] = []
      continue
    }
    if (current && !/^(index |--- |\+\+\+ |new file mode|deleted file mode|similarity|rename )/.test(line)) {
      map[current].push(line)
    }
  }
  return map
})
function toggle(path) {
  const next = new Set(open.value)
  next.has(path) ? next.delete(path) : next.add(path)
  open.value = next
}
function lineClass(line) {
  if (line.startsWith('+')) return 'bg-green/10 text-green'
  if (line.startsWith('-')) return 'bg-red/10 text-red'
  if (line.startsWith('@@')) return 'text-blue'
  return 'text-ink-2'
}
const badge = { added: 'text-green', modified: 'text-blue', deleted: 'text-red', changed: 'text-ink-2' }
</script>

<template>
  <div data-testid="diff">
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
      <p class="text-sm text-ink-2">{{ files.length }} files changed<span v-if="truncated"> · patch truncated, download it for the rest</span></p>
      <label class="flex items-center gap-2 mono text-xs text-ink-2 cursor-pointer min-h-8"><input v-model="wrap" type="checkbox" class="accent-[var(--red)]" /> wrap lines</label>
    </div>
    <ul class="card divide-y divide-rule/60 overflow-hidden">
      <li v-for="f in files" :key="f.path">
        <button type="button" class="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-paper-3/60 transition-colors" :aria-expanded="open.has(f.path)" @click="toggle(f.path)">
          <span class="pill shrink-0" :class="badge[f.status]">{{ f.status }}</span>
          <span class="mono min-w-0 flex-1 truncate text-[0.82rem]">{{ f.path }}</span>
          <span class="mono shrink-0 text-xs"><span class="text-green">+{{ f.additions }}</span> <span class="text-red">−{{ f.deletions }}</span></span>
        </button>
        <div v-if="open.has(f.path)" class="overflow-x-auto border-t border-rule/60 bg-paper">
          <pre class="mono min-w-max py-2 text-[0.74rem] leading-[1.55]" :class="wrap ? '!min-w-0 whitespace-pre-wrap break-all' : ''"><code><span v-for="(line, i) in (chunks[f.path] || ['(binary or empty file)'])" :key="i" class="block px-4" :class="lineClass(line)">{{ line || ' ' }}</span></code></pre>
        </div>
      </li>
    </ul>
  </div>
</template>
