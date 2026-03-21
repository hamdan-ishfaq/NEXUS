import { useState, useEffect } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { useAuth } from '../lib/AuthContext'

const API = 'http://172.25.20.210:8002'

export default function GmailPanel({ businessId }) {
  const { user } = useAuth()
  const [status, setStatus]     = useState(null)
  const [loading, setLoading]   = useState(true)
  const [polling, setPolling]   = useState(false)
  const [testEmail, setTestEmail] = useState('')
  const [message, setMessage]   = useState(null)

  const token = localStorage.getItem('nexus_token')

  // Re-read token on each request (handles expiry)
  const getToken = () => localStorage.getItem('nexus_token')

  const getHeaders = () => ({
    'Content-Type': 'application/json',
    Authorization: `Bearer ${localStorage.getItem('nexus_token')}`,
  })

  const loadStatus = async () => {
    try {
      const r = await fetch(`${API}/api/gmail/status`, { headers: getHeaders() })
      if (r.ok) setStatus(await r.json())
    } catch {}
    setLoading(false)
  }

  useEffect(() => {
    loadStatus()
    const id = setInterval(loadStatus, 10000)
    return () => clearInterval(id)
  }, [])

  const connect = async () => {
    setLoading(true)
    try {
      const r = await fetch(`${API}/api/gmail/connect`, { method: 'POST', headers })
      const data = await r.json()
      if (r.ok) {
        setMessage({ type: 'success', text: `Connected to ${data.gmail_user}` })
      } else {
        setMessage({ type: 'error', text: data.detail })
      }
    } catch (e) {
      setMessage({ type: 'error', text: e.message })
    }
    await loadStatus()
    setLoading(false)
  }

  const triggerPoll = async () => {
    setPolling(true)
    setMessage(null)
    try {
      const r = await fetch(`${API}/api/gmail/poll`, {
        method:  'POST',
        headers,
        body:    JSON.stringify({ business_id: businessId, auto_reply: status?.auto_reply ?? true }),
      })
      const data = await r.json()
      setMessage({ type: 'success', text: data.message || 'Polling started' })
    } catch (e) {
      setMessage({ type: 'error', text: e.message })
    }
    setTimeout(() => { loadStatus(); setPolling(false) }, 3000)
  }

  const toggleAutoReply = async () => {
    const newVal = !status?.auto_reply
    await fetch(`${API}/api/gmail/settings`, {
      method:  'PUT',
      headers,
      body:    JSON.stringify({ auto_reply: newVal }),
    })
    await loadStatus()
  }

  const sendTest = async () => {
    if (!testEmail) return
    try {
      const r = await fetch(`${API}/api/gmail/test-send`, {
        method:  'POST',
        headers,
        body:    JSON.stringify({ to_email: testEmail }),
      })
      const data = await r.json()
      if (r.ok) setMessage({ type: 'success', text: `Test email sent to ${testEmail}` })
      else setMessage({ type: 'error', text: data.detail })
    } catch (e) {
      setMessage({ type: 'error', text: e.message })
    }
    setTestEmail('')
  }

  if (loading && !status) return (
    <div className="flex items-center justify-center py-12">
      <div className="flex gap-1">
        {[0,1,2].map(i => (
          <motion.div key={i} animate={{ scaleY: [1,2,1] }}
            transition={{ repeat: Infinity, duration: 0.8, delay: i*0.15 }}
            className="w-1 h-3 bg-cyan/40 rounded-full origin-bottom" />
        ))}
      </div>
    </div>
  )

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="font-mono text-[9px] tracking-widest text-muted uppercase">Gmail Integration</p>
        <div className="flex items-center gap-1.5">
          <div className={`w-1.5 h-1.5 rounded-full ${status?.connected ? 'bg-green animate-pulse' : 'bg-muted'}`} />
          <span className="font-mono text-[8px] text-muted">
            {status?.connected ? 'CONNECTED' : 'DISCONNECTED'}
          </span>
        </div>
      </div>

      {/* Connection card */}
      <div className="rounded-xl border border-b1 bg-s1/80 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div>
            <p className="font-mono text-[9px] text-text">{status?.gmail_user || 'Not configured'}</p>
            <p className="font-mono text-[8px] text-muted mt-0.5">
              {status?.configured ? 'App password configured' : 'Missing credentials in .env'}
            </p>
          </div>
          <button onClick={connect}
            className="px-3 py-1.5 rounded-lg border border-cyan/30 bg-cyan/5 text-cyan font-mono text-[8px] tracking-widest hover:bg-cyan/10 transition-all">
            TEST CONNECTION
          </button>
        </div>

        {status?.last_poll && (
          <div className="rounded-lg bg-s2 border border-b1 px-3 py-2 flex justify-between">
            <span className="font-mono text-[8px] text-muted">Last poll</span>
            <span className="font-mono text-[8px] text-text">
              {new Date(status.last_poll).toLocaleTimeString()} · {status.last_count} emails
            </span>
          </div>
        )}
      </div>

      {/* Auto-reply toggle */}
      <div className="rounded-xl border border-b1 bg-s1/80 p-4">
        <div className="flex items-center justify-between">
          <div>
            <p className="font-mono text-[9px] text-text">Auto-Reply</p>
            <p className="font-mono text-[8px] text-muted mt-0.5">
              Send draft when quality ≥ 85% and route = auto
            </p>
          </div>
          <button onClick={toggleAutoReply}
            className={`w-10 h-5 rounded-full transition-all duration-200 relative ${status?.auto_reply ? 'bg-green/40' : 'bg-b2'}`}>
            <div className={`w-4 h-4 rounded-full bg-white absolute top-0.5 transition-all duration-200 ${status?.auto_reply ? 'left-5' : 'left-0.5'}`} />
          </button>
        </div>
      </div>

      {/* Manual poll */}
      <button onClick={triggerPoll} disabled={polling || !status?.configured}
        className="w-full py-3 rounded-xl border border-teal/30 bg-teal/5 text-teal font-mono text-[9px] tracking-widest hover:bg-teal/10 disabled:opacity-30 disabled:cursor-not-allowed transition-all">
        {polling ? 'POLLING INBOX...' : 'POLL INBOX NOW ↓'}
      </button>

      {/* Test send */}
      <div className="rounded-xl border border-b1 bg-s1/80 p-4 space-y-3">
        <p className="font-mono text-[8px] tracking-widest text-muted">TEST SEND EMAIL</p>
        <div className="flex gap-2">
          <input value={testEmail} onChange={e => setTestEmail(e.target.value)}
            placeholder="recipient@email.com"
            className="flex-1 bg-s2 border border-b1 rounded-lg px-3 py-2 text-xs text-text placeholder-muted focus:outline-none focus:border-cyan/40 font-mono" />
          <button onClick={sendTest} disabled={!testEmail}
            className="px-3 py-2 rounded-lg border border-b2 font-mono text-[8px] text-muted hover:text-cyan hover:border-cyan/30 disabled:opacity-30 transition-all">
            SEND
          </button>
        </div>
      </div>

      {/* Message */}
      <AnimatePresence>
        {message && (
          <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
            className={`rounded-lg border px-4 py-3 ${message.type === 'success' ? 'border-green/30 bg-green/5' : 'border-red/30 bg-red/5'}`}>
            <p className={`font-mono text-[9px] tracking-wide ${message.type === 'success' ? 'text-green' : 'text-red'}`}>
              {message.type === 'success' ? '✓' : '✗'} {message.text}
            </p>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
