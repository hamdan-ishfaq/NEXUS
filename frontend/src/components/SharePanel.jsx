import { useState, useEffect } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { useAuth } from '../lib/AuthContext'

const API = 'http://172.25.20.210:8002'

export default function SharePanel({ businessId }) {
  const { user } = useAuth()
  const [tokens, setTokens]   = useState([])
  const [loading, setLoading] = useState(false)
  const [creating, setCreating] = useState(false)
  const [label, setLabel]     = useState('Client Demo Link')
  const [copied, setCopied]   = useState(null)

  const token = localStorage.getItem('nexus_token')

  const loadTokens = async () => {
    try {
      const r = await fetch(`${API}/api/share/${businessId}/list`, {
        headers: { Authorization: `Bearer ${token}` }
      })
      if (r.ok) setTokens(await r.json())
    } catch {}
  }

  useEffect(() => { loadTokens() }, [businessId])

  const createToken = async () => {
    setCreating(true)
    try {
      const r = await fetch(`${API}/api/share/${businessId}`, {
        method:  'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization:  `Bearer ${token}`,
        },
        body: JSON.stringify({ label, expires_in_days: 30 }),
      })
      if (r.ok) {
        await loadTokens()
        setLabel('Client Demo Link')
      }
    } catch {}
    setCreating(false)
  }

  const revokeToken = async (t) => {
    await fetch(`${API}/api/share/revoke/${t}`, {
      method:  'DELETE',
      headers: { Authorization: `Bearer ${token}` },
    })
    await loadTokens()
  }

  const copyLink = (shareToken) => {
    const url = `${window.location.origin}/share/${shareToken}`
    navigator.clipboard.writeText(url).then(() => {
      setCopied(shareToken)
      setTimeout(() => setCopied(null), 2000)
    })
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="font-mono text-[9px] tracking-widest text-muted uppercase">Share Links</p>
        <span className="font-mono text-[8px] text-muted">{tokens.length} active</span>
      </div>

      {/* Create new */}
      <div className="rounded-xl border border-b1 bg-s1/80 p-4 space-y-3">
        <p className="font-mono text-[8px] tracking-widest text-muted">CREATE SHARE LINK</p>
        <input
          value={label}
          onChange={e => setLabel(e.target.value)}
          placeholder="Label (e.g. Client Demo)"
          className="w-full bg-s2 border border-b1 rounded-lg px-3 py-2 text-sm text-text placeholder-muted focus:outline-none focus:border-cyan/40 font-mono text-xs"
        />
        <button
          onClick={createToken}
          disabled={creating || !label.trim()}
          className="w-full py-2.5 rounded-lg border border-cyan/30 bg-cyan/5 text-cyan font-mono text-[9px] tracking-widest hover:bg-cyan/10 disabled:opacity-30 disabled:cursor-not-allowed transition-all"
        >
          {creating ? 'GENERATING...' : 'GENERATE LINK →'}
        </button>
      </div>

      {/* Existing tokens */}
      <AnimatePresence>
        {tokens.map((t, i) => (
          <motion.div
            key={t.token}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ delay: i * 0.05 }}
            className={`rounded-xl border p-4 space-y-3 ${t.is_active ? 'border-b1 bg-s1/80' : 'border-b1/50 bg-s1/40 opacity-50'}`}
          >
            <div className="flex items-center justify-between">
              <p className="font-mono text-[9px] text-text">{t.label}</p>
              {t.is_active
                ? <span className="font-mono text-[8px] text-green">ACTIVE</span>
                : <span className="font-mono text-[8px] text-muted">REVOKED</span>
              }
            </div>

            <div className="rounded-lg bg-s2 border border-b1 px-3 py-2">
              <p className="font-mono text-[8px] text-muted truncate">
                {window.location.origin}/share/{t.token}
              </p>
            </div>

            <div className="flex gap-2">
              <button
                onClick={() => copyLink(t.token)}
                className="flex-1 py-2 rounded-lg border border-b2 font-mono text-[8px] tracking-widest text-muted hover:text-cyan hover:border-cyan/30 transition-all"
              >
                {copied === t.token ? '✓ COPIED' : 'COPY LINK'}
              </button>
              <button
                onClick={() => window.open(`/share/${t.token}`, '_blank')}
                className="flex-1 py-2 rounded-lg border border-b2 font-mono text-[8px] tracking-widest text-muted hover:text-teal hover:border-teal/30 transition-all"
              >
                PREVIEW ↗
              </button>
              {t.is_active && (
                <button
                  onClick={() => revokeToken(t.token)}
                  className="px-3 py-2 rounded-lg border border-b2 font-mono text-[8px] text-muted hover:text-red hover:border-red/30 transition-all"
                >
                  ✕
                </button>
              )}
            </div>

            {t.expires_at && (
              <p className="font-mono text-[7px] text-muted/50">
                Expires: {new Date(t.expires_at).toLocaleDateString()}
              </p>
            )}
          </motion.div>
        ))}
      </AnimatePresence>

      {tokens.length === 0 && (
        <div className="text-center py-8">
          <p className="font-mono text-[9px] text-muted">No share links yet</p>
          <p className="font-mono text-[8px] text-muted/50 mt-1">Generate one above to share with clients</p>
        </div>
      )}
    </div>
  )
}
