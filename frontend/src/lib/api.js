// Small API client: guest token management, JSON errors, idempotent job creation.
const BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '') + '/api/v1'
const TOKEN_KEY = 'r2p-token'

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

export function apiUrl(path) {
  return BASE + path
}

let tokenPromise = null

export async function getToken() {
  const saved = localStorage.getItem(TOKEN_KEY)
  if (saved) return saved
  if (!tokenPromise) {
    tokenPromise = fetch(apiUrl('/auth/guest'), { method: 'POST' })
      .then(async (r) => {
        if (!r.ok) throw new ApiError(r.status, await errorText(r))
        const { token } = await r.json()
        localStorage.setItem(TOKEN_KEY, token)
        return token
      })
      .finally(() => { tokenPromise = null })
  }
  return tokenPromise
}

async function errorText(response) {
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') return body.detail
    if (Array.isArray(body.detail)) return body.detail.map((d) => d.msg).join('; ')
  } catch { /* not JSON */ }
  return `Request failed (${response.status})`
}

export async function request(path, { method = 'GET', body, headers = {}, retry = true } = {}) {
  const token = await getToken()
  const response = await fetch(apiUrl(path), {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...headers,
    },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (response.status === 401 && retry) {
    localStorage.removeItem(TOKEN_KEY) // stale token (e.g. a reset database): get a new one
    return request(path, { method, body, headers, retry: false })
  }
  if (!response.ok) throw new ApiError(response.status, await errorText(response))
  return response.json()
}

export function newIdempotencyKey() {
  return (crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`)
}

export const api = {
  meta: () => fetch(apiUrl('/meta')).then((r) => r.json()),
  createJob: (repoUrl, key) =>
    request('/jobs', { method: 'POST', body: { repo_url: repoUrl }, headers: { 'Idempotency-Key': key } }),
  listJobs: () => request('/jobs?limit=50'),
  getJob: (id) => request(`/jobs/${id}`),
  getDiff: (id) => request(`/jobs/${id}/diff`),
  cancel: (id) => request(`/jobs/${id}/cancel`, { method: 'POST' }),
  rerun: (id) => request(`/jobs/${id}/rerun`, { method: 'POST' }),
  me: () => request('/auth/me'),
  githubSignIn: () => request('/auth/github/start', { method: 'POST' }),
}

// The command that connects a coding agent (Claude Code) to this site's MCP server.
export function mcpCommand(origin, token) {
  return `claude mcp add --transport http repo2prod ${origin}/api/v1/mcp --header "Authorization: Bearer ${token}"`
}

export async function download(id, kind) {
  const token = await getToken()
  const response = await fetch(apiUrl(`/jobs/${id}/artifacts/${kind}`), {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!response.ok) throw new ApiError(response.status, await errorText(response))
  const blob = await response.blob()
  const disposition = response.headers.get('content-disposition') || ''
  const name = /filename="?([^";]+)"?/.exec(disposition)?.[1] || `repo2prod.${kind}`
  const url = URL.createObjectURL(blob)
  const a = Object.assign(document.createElement('a'), { href: url, download: name })
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
