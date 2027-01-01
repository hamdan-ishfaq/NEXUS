import { describe, it, expect, vi, afterEach } from 'vitest'
import { renderHook, act, waitFor } from '@testing-library/react'
import { useStream } from './useStream'

const SAVED = 'Shipped today.'

function jsonResponse(status, body) {
  return { ok: status >= 200 && status < 300, status, json: async () => body }
}

// The hook polls GET /api/items on mount; PATCH answers come from the test.
function mockFetch(patchResponse) {
  const fetchMock = vi.fn(async (url, opts = {}) => {
    if (opts.method === 'PATCH') return patchResponse()
    return jsonResponse(200, [
      { id: 'item-1', status: 'pending_human', original_text: 'Q', draft_response: 'AI draft', created_at: '2027-01-01' },
    ])
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

async function loadedHook() {
  const hook = renderHook(() => useStream('biz'))
  await waitFor(() => expect(hook.result.current.items.length).toBe(1))
  return hook
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('useStream approve', () => {
  it('shows the saved text from the server answer in the list', async () => {
    mockFetch(async () => jsonResponse(200, { id: 'item-1', status: 'approved', draft_response: SAVED }))
    const { result } = await loadedHook()

    await act(async () => {
      await result.current.approve('item-1', 'edit', 'typed by staff')
    })

    const item = result.current.items[0]
    expect(item.status).toBe('approved')
    expect(item.draft_response).toBe(SAVED)
  })

  it('sends the edit action with the edited text', async () => {
    const fetchMock = mockFetch(async () => jsonResponse(200, { id: 'item-1', status: 'approved', draft_response: SAVED }))
    const { result } = await loadedHook()

    await act(async () => {
      await result.current.approve('item-1', 'edit', SAVED)
    })

    const patch = fetchMock.mock.calls.find(([, opts]) => opts?.method === 'PATCH')
    expect(JSON.parse(patch[1].body)).toEqual({ action: 'edit', approved_actions: [], edited_response: SAVED })
  })

  it('throws the server message on 409 and leaves the list unchanged', async () => {
    mockFetch(async () => jsonResponse(409, {
      detail: 'Already approved by another reviewer at 2027-01-01 10:00 UTC. Nothing was changed.',
    }))
    const { result } = await loadedHook()

    let caught
    await act(async () => {
      try {
        await result.current.approve('item-1', 'edit', SAVED)
      } catch (err) {
        caught = err
      }
    })

    expect(caught.message).toContain('Already approved by another reviewer')
    expect(result.current.items[0].status).toBe('pending_human')
    expect(result.current.items[0].draft_response).toBe('AI draft')
  })

  it('throws a readable error when the network fails', async () => {
    mockFetch(async () => { throw new TypeError('Failed to fetch') })
    const { result } = await loadedHook()

    let caught
    await act(async () => {
      try {
        await result.current.approve('item-1', 'edit', SAVED)
      } catch (err) {
        caught = err
      }
    })

    expect(caught.message).toBe('Could not reach the server. Your text is still here, try again.')
  })
})

function streamResponse(text) {
  const chunks = [new TextEncoder().encode(text)]
  return { ok: true, status: 200, body: { getReader: () => ({
    read: async () => (chunks.length ? { done: false, value: chunks.shift() } : { done: true }),
  }) } }
}

describe('useStream progress and delivery', () => {
  it('follows an item that is still processing and shows its stored steps', async () => {
    const fetchMock = vi.fn(async url => (String(url).includes('/api/stream/')
      ? streamResponse('event: start\ndata: {"item_id":"item-2"}\n\n'
        + 'id: 7\nevent: agent_complete\ndata: {"item_id":"item-2","agent":"triage"}\n\n'
        + 'id: 8\nevent: complete\ndata: {"item_id":"item-2","status":"pending_human","draft_response":"Done"}\n\n')
      : jsonResponse(200, [{ id: 'item-2', status: 'triaging', original_text: 'Q', steps: [] }])))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStream('biz'))

    await waitFor(() => expect(result.current.items[0]?.draft_response).toBe('Done'))

    expect(result.current.items[0].agents).toEqual(['triage'])
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/stream/item-2?after=0')).toBe(true)
  })

  it('sends a delivery decision and shows the answer', async () => {
    const fetchMock = vi.fn(async (url, opts = {}) => (opts.method === 'POST'
      ? jsonResponse(200, { id: 'item-1', status: 'approved', delivery: { status: 'sent' } })
      : jsonResponse(200, [{ id: 'item-1', status: 'approved', delivery: { status: 'unclear' } }])))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = await loadedHook()

    await act(async () => { await result.current.deliver('item-1', 'mark_sent') })

    expect(result.current.items[0].delivery.status).toBe('sent')
    const post = fetchMock.mock.calls.find(([, opts]) => opts?.method === 'POST')
    expect(post[0]).toBe('/api/items/item-1/delivery')
    expect(JSON.parse(post[1].body)).toEqual({ action: 'mark_sent' })
  })
})

describe('useStream notice', () => {
  it('keeps the notice when the list is read again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.stubGlobal('fetch', vi.fn(async (url, opts = {}) => (opts.method === 'PATCH'
      ? jsonResponse(200, { id: 'item-1', status: 'approved', notice: 'Not learned.' })
      : jsonResponse(200, [{ id: 'item-1', status: 'pending_human', notice: null }]))))
    const { result } = await loadedHook()

    await act(async () => { await result.current.approve('item-1') })
    await act(async () => { await vi.advanceTimersByTimeAsync(5100) })

    expect(result.current.items[0].notice).toBe('Not learned.')
    vi.useRealTimers()
  })
})
