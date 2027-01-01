import { useState, useCallback, useRef, useEffect } from 'react'
import { apiFetch, readEvents } from './api'

const API = ''

export function useStream(businessId) {
  const [items, setItems] = useState([])
  const polledIds = useRef(new Set())

  // Poll DB every 5s for webhook-delivered items
  useEffect(() => {
    
    const poll = async () => {
      try {
        const r = await apiFetch(`${API}/api/items?business_id=${businessId}&limit=20`)
        if (!r.ok) return
        const data = await r.json()
        const dbItems = Array.isArray(data) ? data : (data.items || [])
        setItems(prev => {
          const existingIds = new Set(prev.map(i => i.id))
          const newItems = dbItems
            .filter(i => !existingIds.has(i.id) && !polledIds.current.has(i.id))
            .map(i => ({
              id:            i.id,
              status:        i.status,
              agents:        ['triage','context','research','draft','quality','router'],
              original_text: i.original_text,
              category:      i.category,
              urgency:       i.urgency,
              quality_score: i.quality_score,
              route:         i.route,
              would_have_been_automatic: i.would_have_been_automatic,
              draft_response: i.draft_response,
              created_at:    i.created_at,
              source:        'webhook',
            }))
          newItems.forEach(i => polledIds.current.add(i.id))
          return newItems.length > 0 ? [...newItems, ...prev] : prev
        })
      } catch {}
    }
    poll()
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [])

  const submit = useCallback((businessId, text, itemType = 'email') => {
    const tempId = 'temp-' + Math.random().toString(36).slice(2) + '-' + Date.now()

    // Add pending card immediately
    setItems(prev => [{
      id: tempId,
      status: 'streaming',
      agents: [],
      original_text: text,
      category: null,
      urgency: null,
      quality_score: null,
      route: null,
      draft_response: null,
      created_at: new Date().toISOString(),
    }, ...prev])

    // The server's id, once an event has told us what it is
    let itemId = null
    let finished = false
    const markFailed = () => setItems(prev => prev.map(item =>
      item.id === tempId || item.id === itemId ? { ...item, status: 'error' } : item
    ))

    const onEvent = (event, data) => {
      itemId = data.item_id ?? itemId
      if (event === 'agent_complete') {
        setItems(prev => prev.map(item =>
          item.id === tempId
            ? {
                ...item,
                id: data.item_id,   // replace temp id with real one after first event
                agents: [...item.agents, data.agent],
                category: data.category ?? item.category,
                urgency: data.urgency ?? item.urgency,
                quality_score: data.quality_score ?? item.quality_score,
                route: data.route ?? item.route,
              }
            : item.id === data.item_id
            ? {
                ...item,
                agents: [...(item.agents || []), data.agent],
                category: data.category ?? item.category,
                urgency: data.urgency ?? item.urgency,
                quality_score: data.quality_score ?? item.quality_score,
                route: data.route ?? item.route,
              }
            : item
        ))
      } else if (event === 'complete') {
        finished = true
        setItems(prev => prev.map(item =>
          item.id === tempId || item.id === data.item_id
            ? {
                ...item,
                id: data.item_id,
                status: data.status,
                route: data.route_reason,
                would_have_been_automatic: data.would_have_been_automatic,
                category: data.category,
                urgency: data.urgency,
                quality_score: data.quality_score,
                draft_response: data.draft_response,
                agents: ['triage', 'context', 'research', 'draft', 'quality', 'router'],
              }
            : item
        ))
      } else if (event === 'error') {
        finished = true
        markFailed()
      }
    }

    apiFetch(`${API}/api/stream/process`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ business_id: businessId, original_text: text, item_type: itemType }),
    })
      .then(res => {
        if (!res.ok) throw new Error(`${res.status}`)
        return readEvents(res, onEvent)
      })
      .then(() => { if (!finished) markFailed() })
      .catch(markFailed)
  }, [])

  // Throws an Error whose message is shown to the reviewer when the save fails.
  const approve = useCallback(async (itemId, action = 'approve', editedResponse = null) => {
    const body = { action, ...(editedResponse ? { edited_response: editedResponse } : {}) }
    let res
    try {
      res = await apiFetch(`${API}/api/items/${itemId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
    } catch {
      throw new Error('Could not reach the server. Your text is still here, try again.')
    }
    if (!res.ok) {
      let detail = null
      try { detail = (await res.json()).detail } catch { /* no JSON body */ }
      throw new Error(typeof detail === 'string' && detail ? detail : `Could not save (HTTP ${res.status}). Your text is still here.`)
    }
    const updated = await res.json()
    setItems(prev => prev.map(item =>
      item.id === itemId ? { ...item, status: updated.status, draft_response: updated.draft_response } : item
    ))
    return updated
  }, [])

  return { items, submit, approve }
}
