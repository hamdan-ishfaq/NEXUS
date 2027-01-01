import { describe, it, expect } from 'vitest'
import fixtures from '../../../backend/tests/fixtures/routing_cases.json'
import { explainReason } from './explain'

describe('explainReason', () => {
  it.each(fixtures.cases)('puts "$name" in plain words', ({ reason }) => {
    const text = explainReason(reason)
    expect(text).not.toMatch(/—|queued|auto-handled|0\.\d/)
  })

  it('says when no document matched', () => {
    expect(explainReason('Quality score 0.30 below 0.75 — queued for human review', { sources: 0 }))
      .toContain('Nothing in your documents matched')
  })
})
