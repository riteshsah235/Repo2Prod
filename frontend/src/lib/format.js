export const STAGES = [
  { key: 'CLONING', label: 'Clone', blurb: 'Shallow clone, size caps, secret scan' },
  { key: 'ANALYZING', label: 'Analyze', blurb: 'Imports, entry points, paths, complexity' },
  { key: 'CHARACTERIZING', label: 'Record', blurb: 'Record what the original code returns' },
  { key: 'REFACTORING', label: 'Refactor', blurb: 'Extract logic, move secrets and paths to config' },
  { key: 'PACKAGING', label: 'Package', blurb: 'HTTP service, Dockerfile, CI, deploy file' },
  { key: 'TESTING', label: 'Verify', blurb: 'Lint, tests, golden tests, boot check, secrets' },
  { key: 'HEALING', label: 'Heal', blurb: 'Bounded repair loop, tests frozen' },
  { key: 'DOCUMENTING', label: 'Document', blurb: 'README with diagram, quickstart, curl' },
  { key: 'PUBLISHING', label: 'Publish', blurb: 'Ready or Draft PR, patch and zip' },
]

export const TERMINAL = ['COMPLETED', 'NEEDS_REVIEW', 'FAILED', 'CANCELLED']

export const STATUS_META = {
  QUEUED: { label: 'Queued', tone: 'ink-2' },
  COMPLETED: { label: 'Ready', tone: 'green' },
  NEEDS_REVIEW: { label: 'Needs review', tone: 'mustard' },
  FAILED: { label: 'Failed', tone: 'red' },
  CANCELLED: { label: 'Cancelled', tone: 'ink-2' },
}

export function statusMeta(status) {
  return STATUS_META[status] || { label: 'Running', tone: 'blue' }
}

export function stageIndex(status) {
  return STAGES.findIndex((s) => s.key === status)
}

export function timeAgo(iso) {
  if (!iso) return ''
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (seconds < 60) return 'just now'
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`
  return new Date(iso).toLocaleDateString()
}

export function duration(start, end) {
  if (!start) return ''
  const ms = (end ? new Date(end) : new Date()) - new Date(start)
  const s = Math.max(0, Math.round(ms / 1000))
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}

export function isGithubUrl(value) {
  return /^https:\/\/github\.com\/[A-Za-z0-9-]{1,39}\/[A-Za-z0-9._-]{1,100}\/?$/.test(value.trim().replace(/\.git$/, ''))
}

export const MODE_LABELS = {
  library: 'Functions wrapped in a new HTTP service',
  service: 'Existing server, hardened in place',
  app: 'Built, tested and containerised as it is',
  static: 'Static site, served by nginx',
  container: 'Your Dockerfile, with CI and checks',
  report: 'Readiness report and starter files',
}

/** Mixed repos prefix gates with their folder ("api/tests", "api · Tests pass"). */
export function groupGates(gates) {
  const groups = []
  for (const g of gates || []) {
    const part = g.name.includes('/') ? g.name.split('/')[0] : ''
    let group = groups.find((x) => x.part === part)
    if (!group) groups.push((group = { part, gates: [] }))
    const label = part && g.label.startsWith(`${part} · `) ? g.label.slice(part.length + 3) : g.label
    group.gates.push({ ...g, label })
  }
  return groups
}
