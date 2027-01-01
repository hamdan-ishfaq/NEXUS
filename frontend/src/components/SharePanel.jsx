import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from '../lib/api'
import { ErrorState, Loading } from './ui'

export default function SharePanel({ businessId }) {
  const [tokens, setTokens] = useState(null)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [label, setLabel] = useState('Client Demo Link')
  const [message, setMessage] = useState(null)

  const load = useCallback(async () => {
    try {
      const res = await apiFetch(`/api/share/${businessId}/list`)
      if (!res.ok) throw new Error()
      setTokens(await res.json())
      setFailed(false)
    } catch {
      setFailed(true)
    }
  }, [businessId])

  useEffect(() => { load() }, [load])

  const act = async (request, done, problem) => {
    setBusy(true)
    setMessage(null)
    try {
      const res = await request()
      if (res && !res.ok) throw new Error()
      setMessage({ ok: true, text: done })
      await load()
    } catch {
      setMessage({ ok: false, text: problem })
    } finally {
      setBusy(false)
    }
  }

  const create = event => {
    event.preventDefault()
    act(() => apiFetch(`/api/share/${businessId}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label: label.trim(), expires_in_days: 30 }),
    }), 'Link created. It works for 30 days.', 'Could not create the link. Try again.')
  }

  const revoke = token => act(() => apiFetch(`/api/share/revoke/${token}`, { method: 'DELETE' }),
    'Link revoked.', 'Could not revoke the link. Try again.')

  const copy = token => act(() => navigator.clipboard.writeText(`${window.location.origin}/share/${token}`).then(() => null),
    'Link copied.', 'Could not copy. Select the address and copy it yourself.')

  return (
    <section className="panel space-y-4" aria-labelledby="share-title">
      <div>
        <h2 id="share-title">Read-only links</h2>
        <p className="soft">Anyone with a link sees your counts and recent messages and drafts, without signing in.</p>
      </div>
      <form onSubmit={create} className="space-y-2">
        <label className="label" htmlFor="share-label">Who is it for?</label>
        <input id="share-label" className="field" value={label} onChange={e => setLabel(e.target.value)} />
        <button type="submit" className="btn btn-primary" disabled={busy || !label.trim()}>Create link</button>
      </form>
      {message && <p role={message.ok ? 'status' : 'alert'} className={message.ok ? 'good' : 'problem'}>{message.text}</p>}
      {failed ? <ErrorState onRetry={load}>Could not load the links.</ErrorState>
        : !tokens ? <Loading what="links" />
          : tokens.length === 0 ? <p>No links yet. Create one to show a client what is going on.</p>
            : (
              <ul className="rows">
                {tokens.map(t => (
                  <li key={t.token} className="py-3 space-y-1">
                    <p className="flex justify-between gap-3">
                      <strong>{t.label}</strong>
                      <span className={`pill ${t.is_active ? 'pill-strong' : ''}`}>{t.is_active ? 'Active' : 'Revoked'}</span>
                    </p>
                    <p className="mono soft">{window.location.origin}/share/{t.token}</p>
                    {t.expires_at && <p className="small soft">Expires {new Date(t.expires_at).toLocaleDateString()}</p>}
                    {t.is_active && (
                      <div className="flex flex-wrap gap-4">
                        <button type="button" className="text-link" onClick={() => copy(t.token)}>Copy link</button>
                        <a className="text-link" href={`/share/${t.token}`} target="_blank" rel="noreferrer">Preview</a>
                        <button type="button" className="text-link btn-danger" disabled={busy} onClick={() => revoke(t.token)}>Revoke</button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
    </section>
  )
}
