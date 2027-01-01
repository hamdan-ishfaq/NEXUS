import { useState, useCallback, useRef, useEffect } from 'react'
import { apiFetch, readEvents } from './api'

const API = ''

// Statuses in which a worker still has something to do.
export const PROCESSING = ['streaming', 'pending', 'triaging']

// A server item as the card shows it. Steps seen on the stream are kept, because
// they can be newer than a list answer.
function fromServer(row, previous) {
  return {
    ...previous,
    ...row,
    // only the answer to an action carries it; later list reads must not erase it
    notice: row.notice || previous?.notice,
    agents: [...new Set([...(previous?.agents || []), ...(row.steps || [])])],
    activeStep: PROCESSING.includes(row.status) ? previous?.activeStep : null,
  }
}

export function useStream(businessId) {
  const [items, setItems] = useState([])
  const [listState, setListState] = useState('loading') // loading | ok | error
  const following = useRef(new Set())   // item ids with an open event stream
  const cursors = useRef(new Map())     // item id -> last event id seen
  const abort = useRef(null)

  const change = useCallback((id, update) => {
    setItems(prev => prev.map(item => (item.id === id ? { ...item, ...update(item) } : item)))
  }, [])

  const replace = useCallback(row => {
    change(row.id, item => fromServer(row, item))
  }, [change])

  const load = useCallback(async () => {
    const signal = abort.current?.signal
    try {
      const r = await apiFetch(`${API}/api/items?business_id=${businessId}&limit=50`, { signal })
      if (!r.ok) throw new Error(`${r.status}`)
      const rows = await r.json()
      setListState('ok')
      setItems(prev => {
        const known = new Map(prev.map(i => [i.id, i]))
        const added = rows.filter(row => !known.has(row.id)).map(row => fromServer(row))
        const updated = prev.map(item => {
          const row = rows.find(x => x.id === item.id)
          return row ? fromServer(row, item) : item
        })
        return [...added, ...updated]
      })
      return rows
    } catch {
      if (signal?.aborted) return [] // the screen went away; nothing failed
      setListState(state => (state === 'ok' ? 'ok' : 'error'))
      return [] // the next poll tries again
    }
  }, [businessId])

  // The stored item has what the events do not carry: sources, critique, delivery.
  const refresh = useCallback(async id => {
    try {
      const r = await apiFetch(`${API}/api/items/${id}`, { signal: abort.current?.signal })
      if (!r.ok) return
      const row = await r.json()
      if (row?.id === id && !PROCESSING.includes(row.status)) replace(row)
    } catch {
      // the next poll brings it
    }
  }, [replace])

  // Applies one stored event of one item.
  const apply = useCallback((id, event, data) => {
    if (event === 'step_started') {
      change(id, () => ({ status: 'triaging', activeStep: data.agent, processing_error: null }))
    } else if (event === 'agent_complete') {
      change(id, item => ({
        agents: [...new Set([...item.agents, data.agent])],
        activeStep: null,
        category: data.category ?? item.category,
        urgency: data.urgency ?? item.urgency,
        quality_score: data.quality_score ?? item.quality_score,
      }))
    } else if (event === 'retrying') {
      change(id, () => ({ status: 'pending', activeStep: null, processing_error: data.error }))
    } else if (event === 'complete') {
      change(id, () => ({
        status: data.status,
        activeStep: null,
        processing_error: null,
        route: data.route_reason,
        would_have_been_automatic: data.would_have_been_automatic,
        category: data.category,
        urgency: data.urgency,
        quality_score: data.quality_score,
        draft_response: data.draft_response,
      }))
      refresh(id)
    } else if (event === 'error') {
      change(id, () => ({ status: 'failed', activeStep: null, processing_error: data.error }))
    }
  }, [change, refresh])

  const readItem = useCallback((res, id) => readEvents(res, (event, data, eventId) => {
    if (eventId) cursors.current.set(id, eventId)
    apply(id, event, data)
  }), [apply])

  // Watch an item from where we left off. A dropped stream is opened again by
  // the next poll.
  const follow = useCallback(async id => {
    if (following.current.has(id)) return
    following.current.add(id)
    try {
      const after = cursors.current.get(id) || 0
      const res = await apiFetch(`${API}/api/stream/${id}?after=${after}`, { signal: abort.current?.signal })
      if (res.ok) await readItem(res, id)
    } catch {
      // reconnects on the next poll
    } finally {
      following.current.delete(id)
    }
  }, [readItem])

  useEffect(() => {
    abort.current = new AbortController()
    const poll = async () => {
      const rows = await load()
      rows.filter(r => PROCESSING.includes(r.status)).forEach(r => follow(r.id))
    }
    poll()
    const timer = setInterval(poll, 5000)
    return () => {
      clearInterval(timer)
      abort.current.abort()
    }
  }, [load, follow])

  const submit = useCallback(async (business, text, itemType = 'email', onStart) => {
    const tempId = 'temp-' + Math.random().toString(36).slice(2) + '-' + Date.now()

    onStart?.(tempId)
    // Add pending card immediately
    setItems(prev => [{
      id: tempId,
      status: 'streaming',
      agents: [],
      original_text: text,
      created_at: new Date().toISOString(),
    }, ...prev])

    // The server's id: the first event carries it, and by then the item is saved.
    let id = null
    try {
      const res = await apiFetch(`${API}/api/stream/process`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ business_id: business, original_text: text, item_type: itemType }),
        signal: abort.current?.signal,
      })
      if (!res.ok) throw new Error(`${res.status}`)
      await readEvents(res, (event, data, eventId) => {
        if (!id) {
          id = data.item_id
          following.current.add(id)
          setItems(prev => prev
            .filter(item => item.id !== id)
            .map(item => (item.id === tempId ? { ...item, id, status: 'pending' } : item)))
          onStart?.(id)
        }
        if (eventId) cursors.current.set(id, eventId)
        apply(id, event, data)
      })
    } catch {
      // Once saved, a broken stream is not a failure: the poll picks it up again.
      if (!id) change(tempId, () => ({ status: 'error' }))
    } finally {
      if (id) following.current.delete(id)
      else change(tempId, item => (item.status === 'streaming' ? { status: 'error' } : {}))
    }
  }, [apply, change])

  // Throws an Error whose message is shown to the person when the save fails.
  const send = useCallback(async (path, options) => {
    let res
    try {
      res = await apiFetch(`${API}${path}`, options)
    } catch {
      throw new Error('Could not reach the server. Your text is still here, try again.')
    }
    if (!res.ok) {
      let detail = null
      try { detail = (await res.json()).detail } catch { /* no JSON body */ }
      throw new Error(typeof detail === 'string' && detail ? detail : `Could not save (HTTP ${res.status}). Your text is still here.`)
    }
    const updated = await res.json()
    replace(updated)
    return updated
  }, [replace])

  const post = useCallback((path, method, body) => send(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    ...(body ? { body: JSON.stringify(body) } : {}),
  }), [send])

  const approve = useCallback((itemId, action = 'approve', editedResponse = null, actions = []) => (
    post(`/api/items/${itemId}`, 'PATCH', {
      action, approved_actions: actions, ...(editedResponse ? { edited_response: editedResponse } : {}),
    })
  ), [post])

  const retry = useCallback(async itemId => {
    await post(`/api/items/${itemId}/retry`, 'POST')
    follow(itemId)
  }, [post, follow])

  const deliver = useCallback((itemId, action) => (
    post(`/api/items/${itemId}/delivery`, 'POST', { action })
  ), [post])

  const resolveAction = useCallback((itemId, actionId, action) => (
    post(`/api/items/${itemId}/actions/${actionId}`, 'POST', { action })
  ), [post])

  return { items, listState, reload: load, submit, approve, retry, deliver, resolveAction }
}
