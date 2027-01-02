// The routing rules of backend/src/agents/routing.py, for the example on the start page.
// Both are checked against backend/tests/fixtures/routing_cases.json: change them together.
export const AUTO_CATEGORIES = ['support', 'billing', 'sales']
export const AUTO_SCORE_THRESHOLD = 0.75
export const WOULD_AUTO_PREFIX = 'Would have been automatic'

export function decideRoute(state) {
  if (state.research_mode === 'document' || state.category === 'document' || state.item_type === 'document') {
    return ['human', 'Document extraction — human review required for accuracy']
  }
  if (state.tool_calls?.some(call => call.status === 'insufficient_evidence' || call.status === 'unavailable')) {
    return ['human', 'A document search found no usable evidence — queued for human review']
  }
  const score = state.quality_score
  if (typeof score !== 'number' || Number.isNaN(score)) {
    return ['human', 'Quality score missing — queued for human review']
  }
  if (typeof state.category !== 'string' || !state.category.trim()) {
    return ['human', 'Category missing — queued for human review']
  }
  const category = state.category.trim().toLowerCase()
  if (score < AUTO_SCORE_THRESHOLD) {
    return ['human', `Quality score ${score.toFixed(2)} below ${AUTO_SCORE_THRESHOLD.toFixed(2)} — queued for human review`]
  }
  if (state.claims_approval) return ['human', 'The message claims an approval that nobody confirmed — queued for human review']
  if (state.proposed_actions?.length) return ['human', 'An action needs approval — queued for human review']
  if ((state.verdict && state.verdict !== 'ready') || state.answers_everything === false) {
    return ['human', 'The documents and tools do not settle this — queued for human review']
  }
  if (!AUTO_CATEGORIES.includes(category)) {
    return ['human', `Category '${category}' is not auto-handled — queued for human review`]
  }
  return ['auto', `Quality score ${score.toFixed(2)} in category '${category}' — auto-handled`]
}

// The router node: with automatic sending off (the default), "auto" still goes to a person.
export function routeItem(state, autoSendEnabled) {
  const [route, reason] = decideRoute(state)
  if (route === 'auto' && !autoSendEnabled) return ['human', `${WOULD_AUTO_PREFIX}: ${reason}`]
  return [route, reason]
}
