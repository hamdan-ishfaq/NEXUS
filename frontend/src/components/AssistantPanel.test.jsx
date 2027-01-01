import { afterEach, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import AssistantPanel from './AssistantPanel'

const answer = (body, status = 200) => new Response(status === 204 ? null : JSON.stringify(body), { status })
const key = { id: 'k1', name: 'My assistant', created_at: '2027-01-01T00:00:00Z', last_used_at: null }

afterEach(() => vi.unstubAllGlobals())

it('shows a new key once, with settings to paste, and deletes it', async () => {
  let keys = []
  vi.stubGlobal('fetch', vi.fn(async (_, { method } = {}) => {
    if (method === 'POST') { keys = [key]; return answer({ ...key, key: 'nxk_secret' }, 201) }
    if (method === 'DELETE') { keys = []; return answer(null, 204) }
    return answer(keys)
  }))
  render(<AssistantPanel businessId="b1" />)
  await screen.findByText('No keys yet. No assistant has access.')

  fireEvent.click(screen.getByRole('button', { name: 'Create key' }))
  expect((await screen.findByText(/nxk_secret/)).textContent).toContain('/mcp/')

  fireEvent.click(screen.getByRole('button', { name: 'Delete key My assistant' }))
  await screen.findByText('Key deleted. It no longer works.')
  expect(screen.queryByText(/nxk_secret/)).toBeNull()
})

it('says why a key could not be created', async () => {
  vi.stubGlobal('fetch', vi.fn(async (_, { method } = {}) => (
    method === 'POST' ? answer({ detail: 'At most 10 keys. Delete one first.' }, 409) : answer([]))))
  render(<AssistantPanel businessId="b1" />)
  fireEvent.click(await screen.findByRole('button', { name: 'Create key' }))
  expect((await screen.findByRole('alert')).textContent).toContain('At most 10 keys')
})
