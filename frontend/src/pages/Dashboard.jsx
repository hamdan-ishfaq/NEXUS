import { useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import PipelineCard from '../components/PipelineCard'
import KBPanel from '../components/KBPanel'
import DocumentIntelligence from '../components/DocumentIntelligence'
import SharePanel from '../components/SharePanel'
import GmailPanel from '../components/GmailPanel'
import Analytics from '../components/Analytics'
import { useStream, PROCESSING } from '../lib/useStream'
import { useAuth } from '../lib/AuthContext'


const SAMPLE_INPUTS = [
  "Hi, I was charged twice for my subscription this month. Order #4521. Please help.",
  "I need to cancel my subscription immediately. This is urgent.",
  "Your product is amazing! I'd love to discuss a partnership opportunity.",
  "The API is returning 500 errors on all requests since this morning.",
  "What are your enterprise pricing tiers for 50+ seats?",
  "I've been waiting 3 weeks for my refund. This is unacceptable.",
]

export default function Dashboard() {
  const { user } = useAuth()
  const BUSINESS_ID = user?.business_id || 'c73b1e56-f846-4938-b318-62c769a193b5'
  const { items, submit, approve, retry, deliver } = useStream(BUSINESS_ID)
  const [text, setText] = useState('')
  const [itemType, setItemType] = useState('email')
  const [submitting, setSubmitting] = useState(false)
  const [filter, setFilter] = useState('all')
  const [tab, setTab] = useState('inbox')
  const [showAnalytics, setShowAnalytics] = useState(false)

  const handleSubmit = async () => {
    if (!text.trim() || submitting) return
    setSubmitting(true)
    submit(BUSINESS_ID, text.trim(), itemType)
    setText('')
    setTimeout(() => setSubmitting(false), 500)
  }

  const handleSample = () => {
    const s = SAMPLE_INPUTS[Math.floor(Math.random() * SAMPLE_INPUTS.length)]
    setText(s)
  }

  const filtered = items.filter(item => {
    if (filter === 'all') return true
    if (filter === 'review') return item.status === 'pending_human'
    if (filter === 'auto') return item.status === 'auto_handled'
    if (filter === 'processing') return PROCESSING.includes(item.status)
    if (filter === 'failed') return item.status === 'failed'
    return true
  })

  const counts = {
    all: items.length,
    processing: items.filter(i => PROCESSING.includes(i.status)).length,
    failed: items.filter(i => i.status === 'failed').length,
    auto: items.filter(i => i.status === 'auto_handled').length,
    review: items.filter(i => i.status === 'pending_human').length,
  }

  return (
    <div className="min-h-screen">
      {/* Header */}
      <header className="border-b border-b1 bg-bg/80 backdrop-blur-md sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-4">
            <div>
              <div className="flex items-center gap-2 mb-0.5">
                <div className="w-1.5 h-1.5 rounded-full bg-green animate-pulse" />
                <span className="font-mono text-[9px] tracking-[0.2em] text-muted uppercase">Live</span>
              </div>
              <h1 className="font-serif text-2xl font-semibold text-text tracking-tight">
                NEX<span className="text-cyan">US</span>
              </h1>
            </div>
            <div className="h-8 w-px bg-b2" />
            <p className="font-mono text-[10px] text-muted tracking-wider">Autonomous Inbound Processing</p>
          </div>
          <div className="flex items-center gap-6">
            {[
              { label: 'TOTAL',      value: counts.all,        color: 'text-text'  },
              { label: 'PROCESSING', value: counts.processing, color: 'text-cyan'  },
              { label: 'AUTO',       value: counts.auto,       color: 'text-green' },
              { label: 'REVIEW',     value: counts.review,     color: 'text-amber' },
            ].map(stat => (
              <div key={stat.label} className="text-right">
                <p className={`font-mono text-lg font-semibold ${stat.color}`}>{stat.value}</p>
                <p className="font-mono text-[8px] tracking-widest text-muted">{stat.label}</p>
              </div>
            ))}
            {/* Analytics toggle */}
            <button
              onClick={() => setShowAnalytics(v => !v)}
              className={`px-3 py-1.5 rounded font-mono text-[9px] tracking-widest border transition-all duration-200 ${
                showAnalytics
                  ? 'border-purple/40 bg-purple/8 text-purple'
                  : 'border-b1 text-muted hover:text-muted2'
              }`}
            >
              ANALYTICS
            </button>
          </div>
        </div>
      </header>

      <div className="max-w-7xl mx-auto px-6 py-8">

        {/* Analytics section — full width, collapsible */}
        <AnimatePresence>
          {showAnalytics && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }}
              className="overflow-hidden mb-8"
            >
              <div className="pb-2">
                <Analytics businessId={BUSINESS_ID} />
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        <div className="grid grid-cols-12 gap-6">

          {/* Left panel */}
          <div className="col-span-4">
            <div className="sticky top-24 space-y-4">

              {/* Tab switcher */}
              <div className="grid grid-cols-3 gap-1">
                {[
                  { key: 'inbox',  label: 'INBOX'    },
                  { key: 'docs',   label: 'DOCUMENTS' },
                  { key: 'kb',     label: 'KNOWLEDGE' },
                  { key: 'share',  label: 'SHARE'    },
                  { key: 'gmail',  label: 'GMAIL'    },
                ].map(t => (
                  <button
                    key={t.key}
                    onClick={() => setTab(t.key)}
                    className={`py-2 rounded font-mono text-[9px] tracking-widest border transition-all duration-200 ${
                      tab === t.key
                        ? 'border-cyan/40 bg-cyan/8 text-cyan'
                        : 'border-b1 text-muted hover:text-muted2'
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>

              {/* INBOX TAB */}
              {tab === 'inbox' && (
                <>
                  <motion.div
                    initial={{ opacity: 0, x: -20 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ duration: 0.4 }}
                    className="rounded-xl border border-b1 bg-s1/80 backdrop-blur-sm overflow-hidden"
                  >
                    <div className="p-5">
                      <div className="flex items-center justify-between mb-4">
                        <p className="font-mono text-[9px] tracking-widest text-muted uppercase">New Item</p>
                        <button onClick={handleSample} className="font-mono text-[9px] tracking-widest text-cyan/60 hover:text-cyan transition-colors">
                          SAMPLE ↗
                        </button>
                      </div>
                      <div className="flex gap-1 mb-3">
                        {['email', 'ticket'].map(t => (
                          <button
                            key={t}
                            onClick={() => setItemType(t)}
                            className={`flex-1 py-1.5 rounded font-mono text-[9px] tracking-widest border transition-all duration-200 ${
                              itemType === t
                                ? 'border-cyan/40 bg-cyan/8 text-cyan'
                                : 'border-b2 text-muted hover:border-b3 hover:text-muted2'
                            }`}
                          >
                            {t.toUpperCase()}
                          </button>
                        ))}
                      </div>
                      <textarea
                        value={text}
                        onChange={e => setText(e.target.value)}
                        onKeyDown={e => e.key === 'Enter' && e.metaKey && handleSubmit()}
                        placeholder="Paste inbound message here..."
                        className="w-full h-32 bg-s2 border border-b1 rounded-lg p-3 text-sm text-text placeholder-muted resize-none focus:outline-none focus:border-cyan/40 transition-colors font-sans leading-relaxed"
                      />
                      <button
                        onClick={handleSubmit}
                        disabled={!text.trim() || submitting}
                        className="w-full mt-3 py-3 rounded-lg border border-cyan/30 bg-cyan/5 text-cyan font-mono text-[10px] tracking-widest hover:bg-cyan/10 hover:border-cyan/50 disabled:opacity-30 disabled:cursor-not-allowed transition-all duration-200 relative overflow-hidden group"
                      >
                        <span className="relative z-10">{submitting ? 'QUEUING...' : 'PROCESS  ↵'}</span>
                        <div className="absolute inset-0 bg-gradient-to-r from-cyan/0 via-cyan/5 to-cyan/0 translate-x-[-100%] group-hover:translate-x-[100%] transition-transform duration-700" />
                      </button>
                      <p className="text-center font-mono text-[8px] text-muted mt-2">⌘ + Enter to submit</p>
                    </div>
                  </motion.div>

                  <motion.div
                    initial={{ opacity: 0, x: -20 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ duration: 0.4, delay: 0.1 }}
                    className="rounded-xl border border-b1 bg-s1/60 p-4"
                  >
                    <p className="font-mono text-[9px] tracking-widest text-muted mb-3 uppercase">Pipeline</p>
                    <div className="space-y-2">
                      {[
                        { name: 'Triage',   desc: 'Classify & extract intent',  color: 'bg-cyan'   },
                        { name: 'Context',  desc: 'RAG over knowledge base',     color: 'bg-teal'   },
                        { name: 'Research', desc: 'Structured fact extraction',  color: 'bg-purple' },
                        { name: 'Draft',    desc: 'Generate response',           color: 'bg-amber'  },
                        { name: 'Quality',  desc: 'Score & retry if needed',     color: 'bg-green'  },
                        { name: 'Router',   desc: 'Auto-handle or escalate',     color: 'bg-red/70' },
                      ].map(stage => (
                        <div key={stage.name} className="flex items-center gap-3">
                          <div className={`w-1.5 h-1.5 rounded-full ${stage.color} shrink-0`} />
                          <div>
                            <span className="font-mono text-[10px] text-text">{stage.name}</span>
                            <span className="font-mono text-[9px] text-muted ml-2">{stage.desc}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </motion.div>
                </>
              )}

              {/* DOCUMENTS TAB */}
              {tab === 'docs' && (
                <motion.div initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.4 }}>
                  <DocumentIntelligence businessId={BUSINESS_ID} />
                </motion.div>
              )}

              {/* KNOWLEDGE BASE TAB */}
              {tab === 'kb' && (
                <motion.div initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.4 }}>
                  <KBPanel businessId={BUSINESS_ID} />
                </motion.div>
              )}

              {/* SHARE TAB */}
              {tab === 'share' && (
                <motion.div initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.4 }}>
                  <SharePanel businessId={BUSINESS_ID} />
                </motion.div>
              )}

              {/* GMAIL TAB */}
              {tab === 'gmail' && (
                <motion.div initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.4 }}>
                  <GmailPanel businessId={BUSINESS_ID} />
                </motion.div>
              )}

            </div>
          </div>

          {/* Items feed */}
          <div className="col-span-8">
            <div className="flex items-center gap-1 mb-5">
              {[
                { key: 'all',        label: 'ALL'          },
                { key: 'processing', label: 'PROCESSING'   },
                { key: 'auto',       label: 'AUTO-HANDLED' },
                { key: 'review',     label: 'NEEDS REVIEW' },
                { key: 'failed',     label: 'FAILED'       },
              ].map(t => (
                <button
                  key={t.key}
                  onClick={() => setFilter(t.key)}
                  className={`px-3 py-1.5 rounded font-mono text-[9px] tracking-widest border transition-all duration-200 ${
                    filter === t.key
                      ? 'border-cyan/40 bg-cyan/8 text-cyan'
                      : 'border-b1 text-muted hover:text-muted2'
                  }`}
                >
                  {t.label}
                  {counts[t.key] > 0 && <span className="ml-1.5 opacity-60">{counts[t.key]}</span>}
                </button>
              ))}
            </div>

            {filtered.length === 0 && (
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="flex flex-col items-center justify-center py-24 text-center"
              >
                <div className="w-16 h-16 rounded-full border border-b2 flex items-center justify-center mb-4">
                  <div className="w-2 h-2 rounded-full bg-muted animate-pulse" />
                </div>
                <p className="font-mono text-[10px] tracking-widest text-muted">AWAITING INBOUND</p>
                <p className="text-xs text-muted/60 mt-2">Submit an item to start the pipeline</p>
              </motion.div>
            )}

            <div className="space-y-3">
              <AnimatePresence mode="popLayout">
                {filtered.map(item => (
                  <PipelineCard
                    key={item.id}
                    item={item}
                    onApprove={id => approve(id, 'approve')}
                    onReject={id => approve(id, 'reject')}
                    onSaveEdit={(id, text) => approve(id, 'edit', text)}
                    onRetry={retry}
                    onDelivery={deliver}
                  />
                ))}
              </AnimatePresence>
            </div>
          </div>

        </div>
      </div>
    </div>
  )
}
