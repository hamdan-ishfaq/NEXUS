import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from '../lib/api'
import { ErrorState, Loading } from './ui'

const config = key => JSON.stringify({
  mcpServers: { nexus: { type: 'http', url: `${window.location.origin}/mcp/`, headers: { Authorization: `Bearer ${key}` } } },
}, null, 2)

// Keys for AI assistants that use this inbox over the Model Context Protocol (MCP).
export default function AssistantPanel({ businessId }) {
  const [keys, setKeys] = useState(null)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('My assistant')
  const [created, setCreated] = useState(null)
  const [message, setMessage] = useState(null)
  const url = `/api/businesses/${businessId}/keys`

  const load = useCallback(async () => {
    try {
      const res = await apiFetch(`/api/businesses/${businessId}/keys`)
      if (!res.ok) throw new Error()
      setKeys(await res.json())
      setFailed(false)
    } catch {
      setFailed(true)
    }
  }, [businessId])
  useEffect(() => { load() }, [load])

  const act = async (work, done) => {
    setBusy(true)
    setMessage(null)
    try {
      await work()
      setMessage({ ok: true, text: done })
    } catch (err) {
      setMessage({ ok: false, text: err.message || 'That did not work. Try again.' })
    } finally {
      setBusy(false)
    }
  }

  const create = event => {
    event.preventDefault()
    act(async () => {
      const res = await apiFetch(url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: name.trim() }),
      })
      const body = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : '')
      setCreated(body)
      await load()
    }, 'Key created. Copy it now, it is shown only once.')
  }

  const remove = id => act(async () => {
    const res = await apiFetch(`${url}/${id}`, { method: 'DELETE' })
    if (!res.ok) throw new Error()
    if (created?.id === id) setCreated(null)
    await load()
  }, 'Key deleted. It no longer works.')

  return (
    <section className="panel space-y-4" aria-labelledby="assistant-title">
      <div>
        <h2 id="assistant-title">AI assistants (MCP)</h2>
        <p className="soft">An assistant such as Claude Desktop or Cursor can search your documents, hand in messages and read drafts. It can never approve anything: that stays with you.</p>
      </div>
      <form onSubmit={create} className="space-y-2">
        <label className="label" htmlFor="key-name">Which assistant is it for?</label>
        <input id="key-name" className="field" maxLength={100} value={name} onChange={e => setName(e.target.value)} />
        <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>Create key</button>
      </form>
      {message && <p role={message.ok ? 'status' : 'alert'} className={message.ok ? 'good' : 'problem'}>{message.text}</p>}
      {created?.key && (
        <div className="space-y-2">
          <p className="label" id="key-config">Paste this into the assistant&apos;s MCP settings:</p>
          <pre className="mono small source" style={{ background: 'var(--chip)', overflowX: 'auto' }} tabIndex={0} aria-labelledby="key-config">{config(created.key)}</pre>
          <button type="button" className="btn btn-secondary" disabled={busy}
            onClick={() => act(() => navigator.clipboard.writeText(config(created.key)), 'Settings copied.')}>Copy settings</button>
        </div>
      )}
      {failed ? <ErrorState onRetry={load}>Could not load the keys.</ErrorState>
        : !keys ? <Loading what="keys" />
          : keys.length === 0 ? <p>No keys yet. No assistant has access.</p>
            : (
              <ul className="rows">
                {keys.map(key => (
                  <li key={key.id} className="py-3 flex flex-wrap justify-between gap-3">
                    <span>
                      <strong className="block">{key.name}</strong>
                      <span className="small soft">{key.last_used_at ? `Last used ${new Date(key.last_used_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}` : 'Not used yet'}</span>
                    </span>
                    <button type="button" className="text-link btn-danger" disabled={busy} onClick={() => remove(key.id)} aria-label={`Delete key ${key.name}`}>Delete</button>
                  </li>
                ))}
              </ul>
            )}
    </section>
  )
}
