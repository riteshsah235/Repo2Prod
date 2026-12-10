// Server-sent events over fetch (EventSource cannot send an Authorization header).
// Reconnects with Last-Event-ID so no event is lost or duplicated.

export function parseSSE(buffer) {
  const events = []
  const blocks = buffer.split(/\r?\n\r?\n/)
  const rest = blocks.pop() ?? ''
  for (const block of blocks) {
    const event = { id: null, event: 'message', data: '' }
    let hasData = false
    for (const line of block.split(/\r?\n/)) {
      if (!line || line.startsWith(':')) continue
      const idx = line.indexOf(':')
      const field = idx === -1 ? line : line.slice(0, idx)
      const value = idx === -1 ? '' : line.slice(idx + 1).replace(/^ /, '')
      if (field === 'id') event.id = value
      else if (field === 'event') event.event = value
      else if (field === 'data') { event.data += (hasData ? '\n' : '') + value; hasData = true }
    }
    if (hasData) events.push(event)
  }
  return { events, rest }
}

export function streamEvents(url, { getToken, onEvent, onEnd, onError, lastId = 0 }) {
  let cursor = lastId
  let stopped = false
  let controller = null
  let attempt = 0

  async function connect() {
    while (!stopped) {
      controller = new AbortController()
      try {
        const token = await getToken()
        const response = await fetch(url, {
          headers: { Authorization: `Bearer ${token}`, 'Last-Event-ID': String(cursor), Accept: 'text/event-stream' },
          signal: controller.signal,
        })
        if (!response.ok || !response.body) throw new Error(`stream failed (${response.status})`)
        attempt = 0
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        for (;;) {
          const { value, done } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const { events, rest } = parseSSE(buffer)
          buffer = rest
          for (const ev of events) {
            if (ev.event === 'end') { stopped = true; onEnd?.(JSON.parse(ev.data || '{}')); return }
            if (ev.id) cursor = Number(ev.id)
            try { onEvent(JSON.parse(ev.data)) } catch { /* ignore malformed */ }
          }
        }
      } catch (err) {
        if (stopped || err.name === 'AbortError') return
        onError?.(err)
      }
      attempt += 1
      await new Promise((r) => setTimeout(r, Math.min(10000, 500 * 2 ** attempt)))
    }
  }

  connect()
  return () => { stopped = true; controller?.abort() }
}
