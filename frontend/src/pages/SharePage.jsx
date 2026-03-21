import { useState, useEffect } from 'react'
import { motion, AnimatePresence } from 'framer-motion'

const API = 'http://172.25.20.210:8002'

const STATUS_COLOR = {
  AUTO_HANDLED:  'text-green border-green/30 bg-green/5',
  PENDING_HUMAN: 'text-amber border-amber/30 bg-amber/5',
  TRIAGING:      'text-cyan border-cyan/30 bg-cyan/5',
  DRAFTING:      'text-purple border-purple/30 bg-purple/5',
}

const CATEGORY_COLOR = {
  billing:     'text-cyan',
  support:     'text-teal',
  complaint:   'text-red',
  sales:       'text-green',
  document:    'text-purple',
  unknown:     'text-muted',
}

function StatCard({ label, value, color }) {
  return (
    <div className="rounded-xl border border-b1 bg-s1/80 p-4 text-center">
      <p className="font-mono text-[8px] tracking-widest text-muted mb-1">{label}</p>
      <p className={`font-mono text-2xl font-semibold ${color}`}>{value}</p>
    </div>
  )
}

export default function SharePage({ token }) {
  const [data, setData]       = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError]     = useState(null)

  useEffect(() => {
    const load = async () => {
      try {
        const r = await fetch(`${API}/api/share/view/${token}`)
        if (!r.ok) {
          const err = await r.json()
          throw new Error(err.detail || 'Link unavailable')
        }
        setData(await r.json())
        setLoading(false)
      } catch (e) {
        setError(e.message)
        setLoading(false)
      }
    }
    load()
    const id = setInterval(load, 10000)  // refresh every 10s
    return () => clearInterval(id)
  }, [token])

  if (loading) return (
    <div className="min-h-screen flex items-center justify-center">
      <div className="text-center">
        <div className="flex justify-center gap-1 mb-4">
          {[0,1,2].map(i => (
            <motion.div key={i} animate={{ scaleY: [1,2,1] }}
              transition={{ repeat: Infinity, duration: 0.8, delay: i*0.15 }}
              className="w-1 h-4 bg-cyan/40 rounded-full origin-bottom" />
          ))}
        </div>
        <p className="font-mono text-[9px] tracking-widest text-muted">LOADING DASHBOARD</p>
      </div>
    </div>
  )

  if (error) return (
    <div className="min-h-screen flex items-center justify-center">
      <div className="text-center">
        <h1 className="font-serif text-3xl font-semibold mb-3">
          NEX<span className="text-cyan">US</span>
        </h1>
        <div className="rounded-xl border border-red/30 bg-red/5 px-6 py-4 max-w-sm">
          <p className="font-mono text-[9px] text-red tracking-widest mb-1">LINK UNAVAILABLE</p>
          <p className="text-sm text-muted">{error}</p>
        </div>
      </div>
    </div>
  )

  const { business_name, token_label, stats, recent_items } = data
  const automationRate = stats.total > 0
    ? Math.round((stats.auto_handled / stats.total) * 100)
    : 0

  return (
    <div className="min-h-screen">
      {/* Header */}
      <header className="border-b border-b1 bg-bg/80 backdrop-blur-md sticky top-0 z-50">
        <div className="max-w-5xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-4">
            <div>
              <div className="flex items-center gap-2 mb-0.5">
                <div className="w-1.5 h-1.5 rounded-full bg-green animate-pulse" />
                <span className="font-mono text-[9px] tracking-[0.2em] text-muted">LIVE · READ ONLY</span>
              </div>
              <h1 className="font-serif text-2xl font-semibold tracking-tight">
                NEX<span className="text-cyan">US</span>
              </h1>
            </div>
            <div className="h-8 w-px bg-b2" />
            <div>
              <p className="font-mono text-[10px] text-text">{business_name}</p>
              <p className="font-mono text-[8px] text-muted">{token_label}</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-1.5 h-1.5 rounded-full bg-green animate-pulse" />
            <span className="font-mono text-[8px] text-muted">10s refresh</span>
          </div>
        </div>
      </header>

      <div className="max-w-5xl mx-auto px-6 py-8 space-y-6">
        {/* KPI row */}
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          className="grid grid-cols-4 gap-4"
        >
          <StatCard label="TOTAL PROCESSED" value={stats.total} color="text-cyan" />
          <StatCard label="AUTO-HANDLED" value={stats.auto_handled} color="text-green" />
          <StatCard label="AUTOMATION RATE" value={`${automationRate}%`} color="text-teal" />
          <StatCard label="AVG QUALITY" value={`${Math.round((stats.avg_quality || 0) * 100)}%`} color="text-purple" />
        </motion.div>

        {/* Recent items */}
        <div>
          <p className="font-mono text-[9px] tracking-widest text-muted mb-4 uppercase">
            Recent Items — Last 10
          </p>
          <div className="space-y-3">
            <AnimatePresence>
              {recent_items.map((item, i) => (
                <motion.div
                  key={item.id}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: i * 0.05 }}
                  className="rounded-xl border border-b1 bg-s1/80 overflow-hidden"
                >
                  {/* Item header */}
                  <div className="px-5 py-3 border-b border-b1 flex items-center justify-between gap-4">
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="font-mono text-[8px] text-muted shrink-0">
                        {item.id.slice(0, 8)}...
                      </span>
                      <p className="text-sm text-text truncate">{item.preview}</p>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      {item.category && (
                        <span className={`font-mono text-[8px] tracking-widest uppercase ${CATEGORY_COLOR[item.category] || 'text-muted'}`}>
                          {item.category}
                        </span>
                      )}
                      {item.quality_score && (
                        <span className="font-mono text-[8px] text-muted">
                          Q: {Math.round(item.quality_score * 100)}%
                        </span>
                      )}
                      <span className={`font-mono text-[8px] px-2 py-0.5 rounded border ${STATUS_COLOR[item.status] || 'text-muted border-b1'}`}>
                        {item.status === 'AUTO_HANDLED' ? 'AUTO' : item.status === 'PENDING_HUMAN' ? 'REVIEW' : item.status}
                      </span>
                    </div>
                  </div>

                  {/* Draft response */}
                  {item.draft_response && (
                    <div className="px-5 py-3">
                      <p className="font-mono text-[8px] tracking-widest text-muted mb-2">DRAFT RESPONSE</p>
                      <p className="text-xs text-muted2 leading-relaxed">{item.draft_response}</p>
                    </div>
                  )}
                </motion.div>
              ))}
            </AnimatePresence>
          </div>
        </div>

        {/* Footer */}
        <div className="text-center pt-4 pb-8">
          <p className="font-mono text-[8px] text-muted">
            Powered by NEXUS — Autonomous Inbound Processing
          </p>
          <p className="font-mono text-[7px] text-muted/40 mt-1">
            Read-only view · Updates every 10 seconds
          </p>
        </div>
      </div>
    </div>
  )
}
