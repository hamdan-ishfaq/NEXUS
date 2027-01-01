import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from '../lib/api'
import { ErrorState, Loading } from './ui'

const JSON_HEADERS = { 'Content-Type': 'application/json' }

export default function GmailPanel({ businessId }) {
  const [status, setStatus] = useState(null)
  const [problem, setProblem] = useState('') // '' | 'none' | 'error'
  const [busy, setBusy] = useState(false)
  const [testEmail, setTestEmail] = useState('')
  const [message, setMessage] = useState(null)

  const load = useCallback(async () => {
    try {
      // Asked first: the other Gmail routes answer 404 for every other business.
      const link = await apiFetch(`/api/gmail/linked/${businessId}`)
      if (!link.ok) throw new Error()
      if (!(await link.json()).linked) {
        setProblem('none')
        return
      }
      const res = await apiFetch('/api/gmail/status')
      if (!res.ok) throw new Error()
      setStatus(await res.json())
      setProblem('')
    } catch {
      setProblem('error')
    }
  }, [businessId])

  useEffect(() => {
    load()
    const id = setInterval(load, 10000)
    return () => clearInterval(id)
  }, [load])

  const act = async (path, options, done) => {
    setBusy(true)
    setMessage(null)
    try {
      const res = await apiFetch(path, { headers: JSON_HEADERS, ...options })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'That did not work.')
      setMessage({ ok: true, text: done(data) })
    } catch (e) {
      setMessage({ ok: false, text: e.message })
    }
    await load()
    setBusy(false)
  }

  const connect = () => act('/api/gmail/connect', { method: 'POST' }, data => `Connected to ${data.gmail_user}`)
  const poll = () => act('/api/gmail/poll', {
    method: 'POST', body: JSON.stringify({ business_id: businessId, auto_reply: status?.auto_reply ?? true }),
  }, data => data.message || 'Checking the inbox now. New messages appear under History.')
  const toggle = () => act('/api/gmail/settings', { method: 'PUT', body: JSON.stringify({ auto_reply: !status.auto_reply }) },
    data => `Replies to Gmail without a person: ${data.auto_reply ? 'on' : 'off'}.`)
  const sendTest = event => {
    event.preventDefault()
    const to = testEmail
    act('/api/gmail/test-send', { method: 'POST', body: JSON.stringify({ to_email: to }) }, () => `Test email sent to ${to}`)
      .then(() => setTestEmail(''))
  }

  return (
    <section className="panel space-y-4" aria-labelledby="gmail-title">
      <div>
        <h2 id="gmail-title">Gmail inbox</h2>
        <p className="soft">New mail from allowed senders is read every 5 minutes and goes through the same steps.</p>
      </div>
      {problem === 'none' ? (
        <p>No inbox is linked to this workspace. An administrator sets it up on the server, see "Gmail Setup" in the README.</p>
      ) : problem ? (
        <ErrorState onRetry={load}>Could not read the inbox status.</ErrorState>
      ) : !status ? <Loading what="inbox status" /> : (
        <>
          <p>
            <strong>{status.gmail_user || 'Not set up'}</strong>{' '}
            <span className="pill">{status.connected ? 'Connected' : 'Not connected'}</span>
          </p>
          {!status.configured && <p className="good">The server has no Gmail address and app password yet. An administrator adds them.</p>}
          {status.error && <p className="problem">{status.error}. Press "Test connection" to try again.</p>}
          {status.last_poll && (
            <p className="small soft">Last checked {new Date(status.last_poll).toLocaleString()}, {status.last_count} new messages</p>
          )}
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn btn-primary" onClick={poll} disabled={busy || !status.configured}>Check inbox now</button>
            <button type="button" className="btn btn-secondary" onClick={connect} disabled={busy}>Test connection</button>
          </div>
          <div className="flex items-center gap-3">
            <button type="button" role="switch" aria-checked={status.auto_reply} aria-labelledby="auto-reply" className="switch" onClick={toggle} disabled={busy} />
            <div>
              <p id="auto-reply" className="font-semibold">Reply to Gmail without a person</p>
              <p className="small soft">Only when automatic sending is also on for the server and the check scores 85 or more.</p>
            </div>
          </div>
          <form onSubmit={sendTest} className="space-y-1">
            <label className="label" htmlFor="test-to">Send a test email to</label>
            <div className="flex flex-wrap gap-2">
              <input id="test-to" type="email" className="field flex-1 min-w-48" style={{ width: 'auto' }} value={testEmail} onChange={e => setTestEmail(e.target.value)} />
              <button type="submit" className="btn btn-secondary" disabled={busy || !testEmail}>Send test</button>
            </div>
          </form>
        </>
      )}
      {message && <p role={message.ok ? 'status' : 'alert'} className={message.ok ? 'good' : 'problem'}>{message.text}</p>}
    </section>
  )
}
