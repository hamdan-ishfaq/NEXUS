// All calls to the protected API go through apiFetch, which adds the login
// token and signs the user out when the server answers 401.
export const LOGOUT_EVENT = 'nexus:logout'

export function clearSession() {
  localStorage.removeItem('nexus_token')
  localStorage.removeItem('nexus_user')
}

export async function apiFetch(path, options = {}) {
  const headers = {
    ...options.headers,
    Authorization: `Bearer ${localStorage.getItem('nexus_token')}`,
  }
  const res = await fetch(path, { ...options, headers })
  if (res.status === 401) {
    clearSession()
    window.dispatchEvent(new Event(LOGOUT_EVENT))
  }
  return res
}

// Server-sent events read from a fetch response. EventSource cannot send the
// Authorization header, and a token must not go into the URL.
export async function readEvents(res, onEvent) {
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop()
    for (const block of blocks) {
      const event = block.match(/^event: (.*)$/m)?.[1]
      const data = block.match(/^data: (.*)$/m)?.[1]
      const id = Number(block.match(/^id: (.*)$/m)?.[1]) || null
      if (event && data) onEvent(event, JSON.parse(data), id)
    }
  }
}
