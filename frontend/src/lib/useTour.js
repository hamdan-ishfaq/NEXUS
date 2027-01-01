import { useCallback, useEffect, useState } from 'react'

// The first-run path. A step is done when the person does the real thing.
export const TOUR = [
  { id: 'doc', page: 'documents', target: 'add-doc', title: 'Add a document.', text: 'Press "Fill in a sample", then "Add to knowledge base".' },
  { id: 'message', page: 'new', target: 'send', title: 'Send in a message.', text: 'Press "Use a sample message", then "Process message".' },
  { id: 'watch', page: 'review', target: 'progress', title: 'Watch it.', text: 'Each step lights up as the worker finishes it.' },
  { id: 'decide', page: 'review', target: 'decide', title: 'Decide.', text: 'Read the draft against the sources. Tick a proposed action if it is right, then approve, edit or reject.' },
  { id: 'history', page: 'history', target: 'history-row', title: 'See its history.', text: 'Open the message to see who decided and whether it was sent.' },
]

const KEY = 'nexus_tour'

function stored() {
  try {
    return JSON.parse(localStorage.getItem(KEY))
  } catch {
    return null
  }
}

// The demo opens with these steps done for the visitor.
export function skipTourSteps(userId, done) {
  localStorage.setItem(KEY, JSON.stringify({ user: userId, on: true, done }))
}

export function useTour(userId) {
  // null: never seen. Then it starts by itself.
  const [state, setState] = useState(() => {
    const saved = stored()
    return saved?.user === userId ? saved : { user: userId, on: true, done: [] }
  })
  useEffect(() => { localStorage.setItem(KEY, JSON.stringify(state)) }, [state])

  const complete = useCallback(id => {
    setState(s => (!s.on || s.done.includes(id) ? s : { ...s, done: [...s.done, id] }))
  }, [])
  const end = useCallback(() => setState(s => ({ ...s, on: false })), [])
  const restart = useCallback(() => setState(s => ({ ...s, on: true, done: [] })), [])

  const index = TOUR.findIndex(step => !state.done.includes(step.id))
  return { on: state.on, step: state.on && index >= 0 ? TOUR[index] : null, index, finished: state.on && index < 0, complete, end, restart }
}
