import { describe, it, expect } from 'vitest'
import fixtures from '../../../backend/tests/fixtures/routing_cases.json'
import { AUTO_CATEGORIES, AUTO_SCORE_THRESHOLD, WOULD_AUTO_PREFIX, decideRoute, routeItem } from './routing'
import { SAMPLES } from './sampleData'

describe('routing rules, same cases as the backend', () => {
  it('uses the same constants', () => {
    expect([...AUTO_CATEGORIES].sort()).toEqual(fixtures.auto_categories)
    expect(AUTO_SCORE_THRESHOLD).toBe(fixtures.auto_score_threshold)
    expect(WOULD_AUTO_PREFIX).toBe(fixtures.would_auto_prefix)
  })

  it.each(fixtures.cases)('$name', ({ state, route, reason }) => {
    expect(decideRoute(state)).toEqual([route, reason])
  })

  it('keeps an automatic item for a person while automatic sending is off', () => {
    const state = { category: 'support', quality_score: 0.9 }
    expect(routeItem(state, false)[0]).toBe('human')
    expect(routeItem(state, false)[1]).toMatch(/^Would have been automatic: /)
    expect(routeItem(state, true)[0]).toBe('auto')
  })

  it('sends the sample that no document answers to a person even with automatic sending on', () => {
    const lost = SAMPLES.find(sample => sample.id === 'unknown')
    expect(lost.sentences.every(sentence => sentence.source === null)).toBe(true)
    expect(routeItem(lost, true)[0]).toBe('human')
  })
})
