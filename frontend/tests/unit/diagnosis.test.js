import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import DiagnosisPanel from '../../src/components/DiagnosisPanel.vue'

const base = { id: 'abc', repo_full_name: 'o/r', commit_sha: '1234567890', language: 'Go' }

describe('DiagnosisPanel', () => {
  it('explains a failed run with steps to fix it', () => {
    const job = {
      ...base,
      status: 'FAILED',
      error_summary: 'Cloning stalled',
      diagnosis: { failure: { title: 'The clone was too slow', steps: ['Run it again.'] }, checks: [] },
    }
    const w = mount(DiagnosisPanel, { props: { job } })
    expect(w.get('[data-testid=diagnosis-title]').text()).toBe('The clone was too slow')
    expect(w.text()).toContain('Run it again.')
    expect(w.text()).toContain('Cloning stalled')
  })

  it('lists the failing checks to fix first', () => {
    const job = {
      ...base,
      status: 'NEEDS_REVIEW',
      diagnosis: {
        failure: null,
        checks: [{ gate: 'build', label: 'Builds', summary: 'failed', error: 'error: E0425', fix: 'Fix the first compiler error.' }],
      },
    }
    const w = mount(DiagnosisPanel, { props: { job } })
    expect(w.get('[data-testid=diagnosis-checks]').text()).toContain('error: E0425')
    expect(w.text()).toContain('Fix the first compiler error.')
  })

  it('renders nothing when there is nothing to fix', () => {
    const w = mount(DiagnosisPanel, { props: { job: { ...base, status: 'COMPLETED', diagnosis: null } } })
    expect(w.find('[data-testid=diagnosis]').exists()).toBe(false)
  })
})
