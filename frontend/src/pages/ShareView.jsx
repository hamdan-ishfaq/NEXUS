import { useEffect, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'

const API = 'http://172.25.20.210:8002'

const STATUS_CONFIG = {
  AUTO_HANDLED:  { label: 'AUTO',    color: 'text-green  border-green/30  bg-green/5'  },
  PENDING_HUMAN: { label: 'REVIEW',  color: 'text-amber  border-amber/30  bg-amber/5'  },
  APPROVED:      { label: 'APPROVED',color: 'text-cyan   border-cyan/30   bg-cyan/5'   },
  REJECTED:      { label: 'REJECTED',color: 'text-red    border-red/30    bg-red/5'    },
  DOCUMENT:      { label: 'DOC',     color: 'text-purple border-purple/30 bg-purple/5' },
}

const CATEGORY_COLORS = {
  BILLING:     'text-amber',
  SUPPORT:     'text-cyan',
  SALES:       'text-green',
  COMPLAINT:   'text-red',
  DOCUMENT:    'text-purple',
  UNKNOWN:     'text-muted2',
}

export default function ShareView() {
  const [data, setData]     = useState(null)
  const [error, setError]   = useState(null)
  const [loading, setLoading] = useState(true)

  // Extract token from URL path: /share/:token
  const token = window.location.pathname.split('/share/')[1]

  useEffect(() => {
    if (!token) {
      setError('Invalid share link')
      setLoading(false)
      return
    }

    fetch(`${API}/api/share/view/${token}`)
      .then(res => {
        if (!res.ok) throw new Error(res.status === 404 ? 'Share link not found' : 'Link expired or revoked')
        return res.json()
      })
      .then(d => { setData(d); setLoading(false) })
      .catch(e => { setError(e.message); setLoading(false) })
  }, [token])

  if (loading) return (
    <div className="min-h-screen flex items-center justify-center">
      <div className="text-center">
        <div className="flex justify-center gap-1 mb-4">
          {[0,1,2].map(i => (
            <motion.div key={i} animate={{ scaleY: [1,2,1] }}
              transition={{ repeat: Infinity, duration: 0.8, delay: i*0.15 }}
              className="w-1 h-4 bg-cyan rounded-full origin-bottom" />
          ))}
        </div>
        <p className="font-mono text-[10px] tracking-widest text-muted">LOADING DASHBOARD</p>
      </div>
    </div>
  )

  if (error) return (
    <div className="min-h-screen flex items-center justify-center">
      <div className="text-center">
        <p className="font-mono text-[10px] tracking-widest text-red mb-2">✗ {error}</p>
        <p className="text-xs text-muted">This link may have expired or been revoked.</p>
      </div>
    </div>
  )

  const { business_name, token_label, stats, recent_items } = data

  const autoRate = stats.total > 0
    ? Math.round((stats.auto_handled / stats.total) * 100)
    : 0

  return (
    <div className="min-h-screen">
      {/* Header */}
      <header className="border-b border-b1 bg-bg/90 backdrop-blur-md sticky top-0 z-50">
        <div className="max-w-5xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-4">
            <h1 className="font-serif text-xl font-semibold text-text tracking-tight">
              NEX<span className="text-cyan">US</span>
            </h1>
            <div className="h-6 w-px bg-b2" />
            <div>
              <p className="font-mono text-[9px] tracking-widest text-muted">{token_label.toUpperCase()}</p>
              <p className="text-sm text-text font-medium">{business_name}</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-1.5 h-1.5 rounded-full bg-green animate-pulse" />
            <span className="font-mono text-[9px] tracking-widest text-muted">READ ONLY</span>
          </div>
        </div>
      </header>

      <div className="max-w-5xl mx-auto px-6 py-8">

        {/* Stats row */}
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5 }}
          className="grid grid-cols-4 gap-4 mb-8"
        >
          {[
            { label: 'TOTAL PROCESSED', value: stats.total,        color: 'text-text',  sub: 'items'   },
            { label: 'AUTO-HANDLED',    value: stats.auto_handled,  color: 'text-green', sub: `${autoRate}% automation` },
            { label: 'NEEDS REVIEW',    value: stats.pending_human, color: 'text-amber', sub: 'in queue' },
            { label: 'AVG QUALITY',     value: `${Math.round((stats.avg_quality || 0) * 100)}%`, color: 'text-cyan', sub: 'confidence score' },
          ].map((stat, i) => (
            <motion.div
              key={stat.label}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.4, delay: i * 0.08 }}
              className="rounded-xl border border-b1 bg-s1/80 p-5"
            >
              <p className={`font-mono text-3xl font-semibold ${stat.color} mb-1`}>{stat.value}</p>
              <p className="font-mono text-[8px] tracking-widest text-muted mb-0.5">{stat.label}</p>
              <p className="font-mono text-[9px] text-muted2">{stat.sub}</p>
            </motion.div>
          ))}
        </motion.div>

        {/* Automation bar */}
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.3 }}
          className="rounded-xl border border-b1 bg-s1/80 p-5 mb-8"
        >
          <div className="flex items-center justify-between mb-3">
            <p className="font-mono text-[9px] tracking-widest text-muted">AUTOMATION RATE</p>
            <p className="font-mono text-sm font-semibold text-green">{autoRate}%</p>
          </div>
          <div className="h-1.5 bg-b2 rounded-full overflow-hidden">
            <motion.div
              initial={{ width: 0 }}
              animate={{ width: `${autoRate}%` }}
              transition={{ duration: 1, delay: 0.5, ease: [0.16, 1, 0.3, 1] }}
              className="h-full bg-gradient-to-r from-teal to-green rounded-full"
            />
          </div>
          <p className="text-xs text-muted2 mt-2">
            {stats.auto_handled} of {stats.total} items handled automatically — no human intervention required
          </p>
        </motion.div>

        {/* Recent items */}
        <div>
          <p className="font-mono text-[9px] tracking-widest text-muted mb-4">RECENT ITEMS</p>
          <div className="space-y-3">
            {recent_items.map((item, i) => {
              const statusCfg = STATUS_CONFIG[item.status] || STATUS_CONFIG.PENDING_HUMAN
              const catColor  = CATEGORY_COLORS[item.category] || 'text-muted2'

              return (
                <motion.div
                  key={item.id}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.3, delay: i * 0.05 }}
                  className="rounded-xl border border-b1 bg-s1/60 p-4"
                >
                  <div className="flex items-start gap-3">
                    <div className="flex-1 min-w-0">
                      <p className="text-sm text-text leading-snug mb-2 line-clamp-2">
                        {item.preview}
                        {item.preview?.length >= 120 && '...'}
                      </p>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className={`font-mono text-[8px] tracking-widest px-2 py-0.5 rounded border ${statusCfg.color}`}>
                          {statusCfg.label}
                        </span>
                        {item.category && item.category !== 'UNKNOWN' && (
                          <span className={`font-mono text-[9px] ${catColor}`}>
                            {item.category}
                          </span>
                        )}
                        {item.quality_score && (
                          <span className="font-mono text-[9px] text-muted2">
                            Q: <span className="text-green">{Math.round(item.quality_score * 100)}%</span>
                          </span>
                        )}
                        <span className="font-mono text-[8px] text-muted ml-auto">
                          {new Date(item.created_at).toLocaleString()}
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* Draft preview */}
                  {item.draft_response && !item.draft_response.startsWith('{') && (
                    <div className="mt-3 bg-s2 border border-b1 rounded-lg p-3">
                      <p className="font-mono text-[8px] tracking-widest text-muted mb-1">DRAFT RESPONSE</p>
                      <p className="text-xs text-muted2 leading-relaxed line-clamp-2">{item.draft_response}</p>
                    </div>
                  )}
                </motion.div>
              )
            })}
          </div>
        </div>

        {/* Footer */}
        <div className="mt-12 pt-6 border-t border-b1 text-center">
          <p className="font-mono text-[9px] tracking-widest text-muted">
            Powered by <span className="text-cyan">NEXUS</span> — Autonomous Inbound Processing
          </p>
        </div>
      </div>
    </div>
  )
}
