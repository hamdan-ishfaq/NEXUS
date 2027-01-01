import { describe, it, expect, vi, afterEach } from 'vitest'
import { renderHook, act, waitFor } from '@testing-library/react'
import { apiFetch, readEvents, LOGOUT_EVENT } from './api'
import { AuthProvider, useAuth } from './AuthContext'

const USER = { email: 'a@example.test', business_id: 'biz' }

function response(status, body = {}) {
  return { ok: status >= 200 && status < 300, status, json: async () => body }
}

function signIn() {
  localStorage.setItem('nexus_token', 'tok')
  localStorage.setItem('nexus_user', JSON.stringify(USER))
}

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('apiFetch', () => {
  it('sends the token and keeps the other options', async () => {
    signIn()
    const fetchMock = vi.fn(async () => response(200))
    vi.stubGlobal('fetch', fetchMock)

    await apiFetch('/api/items', { method: 'POST', headers: { 'Content-Type': 'application/json' } })

    expect(fetchMock).toHaveBeenCalledWith('/api/items', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer tok' },
    })
  })

  it('clears the session and announces it on 401 only', async () => {
    const onLogout = vi.fn()
    window.addEventListener(LOGOUT_EVENT, onLogout)
    signIn()
    vi.stubGlobal('fetch', vi.fn(async () => response(404)))
    await apiFetch('/api/items')
    expect(localStorage.getItem('nexus_token')).toBe('tok')

    vi.stubGlobal('fetch', vi.fn(async () => response(401)))
    await apiFetch('/api/items')
    expect(localStorage.getItem('nexus_token')).toBeNull()
    expect(localStorage.getItem('nexus_user')).toBeNull()
    expect(onLogout).toHaveBeenCalledTimes(1)
    window.removeEventListener(LOGOUT_EVENT, onLogout)
  })
})

describe('readEvents', () => {
  it('reads events that arrive split across chunks', async () => {
    const chunks = ['event: start\ndata: {"a":', '1}\n\nevent: complete\ndata: {"b":2}\n\n']
    const body = new ReadableStream({
      start(controller) {
        chunks.forEach(c => controller.enqueue(new TextEncoder().encode(c)))
        controller.close()
      },
    })
    const seen = []

    await readEvents({ body }, (event, data) => seen.push([event, data]))

    expect(seen).toEqual([['start', { a: 1 }], ['complete', { b: 2 }]])
  })
})

describe('login', () => {
  const renderAuth = () => renderHook(() => useAuth(), { wrapper: AuthProvider })

  it('stores the token and signs the user in', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response(200, { ...USER, access_token: 'new' })))
    const { result } = renderAuth()

    await act(() => result.current.login(USER.email, 'pw'))

    expect(localStorage.getItem('nexus_token')).toBe('new')
    expect(result.current.user.email).toBe(USER.email)
  })

  it('shows the server message when login is refused', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response(401, { detail: 'Invalid email or password' })))
    const { result } = renderAuth()

    await expect(result.current.login(USER.email, 'bad')).rejects.toThrow('Invalid email or password')
    expect(result.current.user).toBeNull()
  })

  it('returns to the signed-out state when any call gets 401', async () => {
    signIn()
    vi.stubGlobal('fetch', vi.fn(async () => response(401)))
    const { result } = renderAuth()
    await waitFor(() => expect(result.current.user).not.toBeNull())

    await act(() => apiFetch('/api/items'))

    expect(result.current.user).toBeNull()
  })
})
