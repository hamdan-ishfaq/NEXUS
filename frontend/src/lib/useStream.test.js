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
    expect(JSON.parse(patch[1].body)).toEqual({ action: 'edit', edited_response: SAVED })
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
