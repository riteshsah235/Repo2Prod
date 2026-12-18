import { describe, expect, it } from 'vitest'
import { parseSSE } from '../../src/lib/sse.js'
import { duration, groupGates, isGithubUrl, MODE_LABELS, stageIndex, statusMeta, STAGES } from '../../src/lib/format.js'

describe('parseSSE', () => {
  it('parses complete events and keeps the partial tail', () => {
    const { events, rest } = parseSSE('id: 1\nevent: log\ndata: {"a":1}\n\nid: 2\ndata: {"b"')
    expect(events).toEqual([{ id: '1', event: 'log', data: '{"a":1}' }])
    expect(rest).toBe('id: 2\ndata: {"b"')
  })

  it('joins multi-line data and ignores comments and keep-alives', () => {
    const { events } = parseSSE(': keep-alive\n\ndata: one\ndata: two\n\n')
    expect(events).toHaveLength(1)
    expect(events[0].data).toBe('one\ntwo')
    expect(events[0].event).toBe('message')
  })

  it('handles CRLF line endings', () => {
    const { events } = parseSSE('id: 7\r\nevent: end\r\ndata: {}\r\n\r\n')
    expect(events[0]).toMatchObject({ id: '7', event: 'end', data: '{}' })
  })
})

describe('format helpers', () => {
  it('accepts only plain GitHub repository URLs', () => {
    expect(isGithubUrl('https://github.com/owner/repo')).toBe(true)
    expect(isGithubUrl('https://github.com/owner/repo.git')).toBe(true)
    expect(isGithubUrl('  https://github.com/owner/my.repo_1/ ')).toBe(true)
    expect(isGithubUrl('http://github.com/owner/repo')).toBe(false)
    expect(isGithubUrl('https://gitlab.com/owner/repo')).toBe(false)
    expect(isGithubUrl('https://github.com/owner/repo/tree/main')).toBe(false)
    expect(isGithubUrl('https://github.com/owner')).toBe(false)
  })

  it('maps statuses to labels and stages to positions', () => {
    expect(statusMeta('COMPLETED').label).toBe('Ready')
    expect(statusMeta('TESTING').label).toBe('Running')
    expect(stageIndex('CLONING')).toBe(0)
    expect(stageIndex('PUBLISHING')).toBe(STAGES.length - 1)
    expect(stageIndex('QUEUED')).toBe(-1)
  })

  it('formats durations', () => {
    const start = '2026-01-01T00:00:00Z'
    expect(duration(start, '2026-01-01T00:00:42Z')).toBe('42s')
    expect(duration(start, '2026-01-01T00:02:05Z')).toBe('2m 5s')
    expect(duration(null)).toBe('')
  })
})

describe('groupGates', () => {
  it('keeps single-language gates in one unnamed group', () => {
    const groups = groupGates([{ name: 'tests', label: 'Tests pass' }, { name: 'boot', label: 'Service boots' }])
    expect(groups).toHaveLength(1)
    expect(groups[0].part).toBe('')
    expect(groups[0].gates.map((g) => g.label)).toEqual(['Tests pass', 'Service boots'])
  })

  it('splits mixed-repo gates by folder and strips the folder from labels', () => {
    const groups = groupGates([
      { name: 'api/pytest', label: 'api · Tests pass' },
      { name: 'web/tests', label: 'web · Tests pass' },
      { name: 'api/boot', label: 'api · Service boots' },
    ])
    expect(groups.map((g) => g.part)).toEqual(['api', 'web'])
    expect(groups[0].gates.map((g) => g.label)).toEqual(['Tests pass', 'Service boots'])
  })
})

describe('run modes', () => {
  it('labels every mode the backend reports', () => {
    for (const mode of ['library', 'service', 'app', 'static', 'container', 'report']) {
      expect(MODE_LABELS[mode]).toBeTruthy()
    }
  })
})

describe('mcpCommand', () => {
  it('builds the Claude Code command for this site', async () => {
    const { mcpCommand } = await import('../../src/lib/api.js')
    expect(mcpCommand('https://r2p.example', 'r2p_abc')).toBe(
      'claude mcp add --transport http repo2prod https://r2p.example/api/v1/mcp --header "Authorization: Bearer r2p_abc"',
    )
  })
})
