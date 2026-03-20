import { useState, useCallback, useRef } from 'react'

const API = 'http://172.25.20.210:8002'

export function useStream() {
  const [items, setItems] = useState([])
  const esRef = useRef(null)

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

    const url = `${API}/api/stream/process?business_id=${encodeURIComponent(businessId)}&original_text=${encodeURIComponent(text)}&item_type=${itemType}`
    const es = new EventSource(url)
    esRef.current = es

    es.addEventListener('agent_complete', (e) => {
      const data = JSON.parse(e.data)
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
    })

    es.addEventListener('complete', (e) => {
      const data = JSON.parse(e.data)
      setItems(prev => prev.map(item =>
        item.id === tempId || item.id === data.item_id
          ? {
              ...item,
              id: data.item_id,
              status: data.status,
              route: data.route,
              category: data.category,
              urgency: data.urgency,
              quality_score: data.quality_score,
              draft_response: data.draft_response,
              agents: ['triage', 'context', 'research', 'draft', 'quality', 'router'],
            }
          : item
      ))
      es.close()
    })

    es.addEventListener('error', (e) => {
      setItems(prev => prev.map(item =>
        item.id === tempId ? { ...item, status: 'error' } : item
      ))
      es.close()
    })
  }, [])

  const approve = useCallback(async (itemId, action = 'approve', editedResponse = null) => {
    const body = { action, ...(editedResponse ? { edited_response: editedResponse } : {}) }
    const res = await fetch(`${API}/api/items/${itemId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    if (res.ok) {
      const updated = await res.json()
      setItems(prev => prev.map(item =>
        item.id === itemId ? { ...item, status: updated.status } : item
      ))
    }
  }, [])

  return { items, submit, approve }
}
