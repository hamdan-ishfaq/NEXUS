import { useId, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'

const AGENTS = ['triage', 'context', 'research', 'draft', 'quality', 'router']

const AGENT_LABELS = {
  triage:   'TRIAGE',
  context:  'CONTEXT',
  research: 'RESEARCH',
  draft:    'DRAFT',
  quality:  'QUALITY',
  router:   'ROUTE',
}

const CATEGORY_COLORS = {
  billing:     'text-amber  border-amber/30  bg-amber/5',
  support:     'text-cyan   border-cyan/30   bg-cyan/5',
  sales:       'text-green  border-green/30  bg-green/5',
  complaint:   'text-red    border-red/30    bg-red/5',
  partnership: 'text-purple border-purple/30 bg-purple/5',
  unknown:     'text-muted2 border-muted/30  bg-muted/5',
}

const URGENCY_DOTS = {
  1: 'bg-green',
  2: 'bg-teal',
  3: 'bg-amber',
  4: 'bg-red/70',
  5: 'bg-red',
}

const BUTTON = 'py-2 px-3 rounded-lg border font-mono text-[10px] tracking-widest transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed'

// What happened to the outgoing reply, in words, and what a person can do now.
function deliveryView(item) {
  const { status, to, error } = item.delivery
  const lead = item.status === 'auto_handled' ? 'Handled automatically' : 'Approved'
  const off = { tone: 'text-amber', text: `${lead}, sending is switched off` }
  const sendNow = { action: 'send', label: 'SEND NOW' }
  switch (status) {
    case 'held':
      return item.sending_enabled
        ? { tone: 'text-amber', text: `${lead}, not sent: sending was off at the time`, actions: [sendNow] }
        : off
    case 'pending':
      if (!item.sending_enabled) return off
      return { tone: 'text-cyan', text: error ? `Waiting to try again. ${error}` : `${lead}, waiting to be sent` }
    case 'sending':
      return { tone: 'text-cyan', text: 'Sending' }
    case 'sent':
      return { tone: 'text-green', text: `Reply sent to ${to}` }
    case 'failed':
      return { tone: 'text-red', text: `Not sent. ${error || ''}`, actions: [{ ...sendNow, label: 'TRY SENDING AGAIN' }] }
    case 'unclear':
      return {
        tone: 'text-red',
        text: error,
        actions: [
          { action: 'mark_sent', label: 'IT ARRIVED' },
          { action: 'send', label: 'SEND AGAIN (MAY ARRIVE TWICE)' },
        ],
      }
    default:
      return { tone: 'text-amber', text: `${lead}. No reply address, so nothing will be sent.` }
  }
}

export default function PipelineCard({ item, onApprove, onReject, onSaveEdit, onRetry, onDelivery }) {
  const [editing, setEditing] = useState(false)
  const [editText, setEditText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const textId = useId()
  const isQueued   = item.status === 'pending'
  const isStreaming = item.status === 'streaming' || item.status === 'triaging' || isQueued
  const isFailed   = item.status === 'failed'
  const isRejected = item.status === 'rejected'
  const delivery   = item.delivery ? deliveryView(item) : null
  const isAuto     = item.status === 'auto_handled'
  const isHuman    = item.status === 'pending_human'
  const isApproved = item.status === 'approved'
  const isError    = item.status === 'error'

  const category = item.category?.replace('ItemCategory.', '').toLowerCase() ?? 'unknown'
  const catClass  = CATEGORY_COLORS[category] ?? CATEGORY_COLORS.unknown

  // Runs a review action. While it runs the buttons are disabled; on failure the
  // error is shown and the card keeps its state (including any typed text).
  const run = async (action, onDone) => {
    setBusy(true)
    setError('')
    try {
      await action()
      onDone?.()
    } catch (err) {
      setError(err.message || 'Something went wrong. Nothing was saved.')
    } finally {
      setBusy(false)
    }
  }

  const startEdit = () => {
    setEditText(item.draft_response || '')
    setError('')
    setEditing(true)
  }

  const cancelEdit = () => {
    setEditing(false)
    setError('')
  }

  const saveEdit = () => {
    const text = editText.trim()
    if (!text) return
    run(() => onSaveEdit(item.id, text), () => setEditing(false))
  }

  const onEditKeyDown = (e) => {
    if (e.key === 'Escape') cancelEdit()
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) saveEdit()
  }

  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 24, scale: 0.97 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: -12, scale: 0.97 }}
      transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }}
      className="relative rounded-xl border border-b1 bg-s1/80 backdrop-blur-sm overflow-hidden"
    >
      {/* Top glow line */}
      <div className={`h-px w-full ${isAuto ? 'bg-gradient-to-r from-transparent via-green to-transparent' : isHuman ? 'bg-gradient-to-r from-transparent via-amber to-transparent' : isStreaming ? 'bg-gradient-to-r from-transparent via-cyan to-transparent animate-pulse' : 'bg-b1'}`} />

      <div className="p-5">
        {/* Header row */}
        <div className="flex items-start justify-between gap-4 mb-4">
          <div className="flex-1 min-w-0">
            <p className="text-xs font-mono text-muted mb-1 truncate">
              {item.id?.slice(0, 8)}...
            </p>
            <p className="text-sm text-text leading-snug line-clamp-2">
              {item.original_text}
            </p>
          </div>

          <div className="flex flex-col items-end gap-2 shrink-0">
            {/* Status badge */}
            <span className={`font-mono text-[9px] tracking-widest px-2 py-1 rounded border ${
              isAuto     ? 'text-green  border-green/30  bg-green/5'  :
              isHuman    ? 'text-amber  border-amber/30  bg-amber/5'  :
              isApproved ? 'text-cyan   border-cyan/30   bg-cyan/5'   :
              isError || isFailed || isRejected ? 'text-red border-red/30 bg-red/5' :
              'text-muted2 border-muted/30 bg-muted/5 animate-pulse'
            }`}>
              {isAuto ? 'AUTO' : isHuman ? 'REVIEW' : isApproved ? 'APPROVED' : isRejected ? 'REJECTED' : isFailed ? 'FAILED' : isError ? 'ERROR' : isQueued ? 'QUEUED' : 'PROCESSING'}
            </span>

            {/* Urgency */}
            {item.urgency && (
              <div className="flex items-center gap-1">
                {[1,2,3,4,5].map(n => (
                  <div key={n} className={`w-1.5 h-1.5 rounded-full ${n <= item.urgency ? URGENCY_DOTS[item.urgency] : 'bg-b2'}`} />
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Agent pipeline progress */}
        <div className="flex items-center gap-1 mb-4">
          {AGENTS.map((agent, i) => {
            const done    = item.agents?.includes(agent)
            const active  = isStreaming && item.activeStep === agent
            return (
              <div key={agent} className="flex items-center gap-1 flex-1">
                <div className="flex-1">
                  <motion.div
                    initial={false}
                    animate={{
                      backgroundColor: done ? '#34d399' : active ? '#38bdf8' : '#1d222a',
                      opacity: done ? 1 : active ? 1 : 0.4,
                    }}
                    transition={{ duration: 0.3 }}
                    className="h-0.5 w-full rounded-full"
                  />
                  <p className={`font-mono text-[7px] tracking-wider mt-1 ${done ? 'text-green' : active ? 'text-cyan animate-pulse' : 'text-muted'}`}>
                    {AGENT_LABELS[agent]}
                  </p>
                </div>
                {i < AGENTS.length - 1 && (
                  <div className={`w-1 h-0.5 rounded ${done ? 'bg-green/40' : 'bg-b2'}`} />
                )}
              </div>
            )
          })}
        </div>

        {/* Meta row */}
        {(item.category || item.quality_score) && (
          <div className="flex items-center gap-2 mb-4">
            {item.category && (
              <span className={`font-mono text-[9px] tracking-widest px-2 py-0.5 rounded border ${catClass}`}>
                {category.toUpperCase()}
              </span>
            )}
            {item.quality_score && (
              <span className="font-mono text-[9px] text-muted2">
                Q: <span className="text-green">{(item.quality_score * 100).toFixed(0)}%</span>
              </span>
            )}
            {(isAuto || isHuman) && (
              <span className="font-mono text-[9px] text-muted2 ml-auto">
                → <span className={isAuto ? 'text-green' : 'text-amber'}>{isAuto ? 'AUTO' : 'HUMAN'}</span>
              </span>
            )}
          </div>
        )}

        {/* Would-have-been-automatic record: automatic sending is off, so a person decides */}
        {isHuman && item.would_have_been_automatic && (
          <div className="mb-4 rounded-lg border border-cyan/30 bg-cyan/5 p-3">
            <p className="font-mono text-[9px] tracking-widest text-cyan mb-1">WOULD HAVE BEEN AUTOMATIC</p>
            <p className="text-xs text-muted2 leading-relaxed">
              {(item.route || '').replace(/^Would have been automatic:\s*/, '')}
            </p>
          </div>
        )}

        {/* Temporary or final processing problem */}
        {(isFailed || (isQueued && item.processing_error)) && (
          <p role="status" className={`font-mono text-[10px] mb-3 ${isFailed ? 'text-red' : 'text-amber'}`}>
            {item.processing_error || 'Processing failed.'}
          </p>
        )}
        {isFailed && onRetry && (
          <button
            type="button"
            disabled={busy}
            onClick={() => run(() => onRetry(item.id))}
            className={`${BUTTON} w-full mb-3 border-cyan/30 bg-cyan/5 text-cyan`}
          >
            RETRY
          </button>
        )}
        {isError && (
          <p role="status" className="font-mono text-[10px] text-red mb-3">
            Could not submit this message. Nothing was saved.
          </p>
        )}

        {/* Edit box: staff change the AI draft here before it is approved */}
        {isHuman && editing && (
          <div className="mb-3">
            <label htmlFor={textId} className="block font-mono text-[9px] text-muted tracking-widest mb-2">
              EDIT DRAFT RESPONSE
            </label>
            <textarea
              id={textId}
              value={editText}
              onChange={e => setEditText(e.target.value)}
              onKeyDown={onEditKeyDown}
              disabled={busy}
              rows={6}
              aria-describedby={`${textId}-hint`}
              className="w-full bg-s2 border border-b1 rounded-lg p-3 text-xs text-text leading-relaxed focus:outline-none focus:border-cyan/50 disabled:opacity-60"
            />
            <p id={`${textId}-hint`} className="font-mono text-[9px] text-muted2 mt-1">
              {editText.trim() ? 'Ctrl+Enter to save, Esc to cancel' : 'The response cannot be empty.'}
            </p>
          </div>
        )}

        {error && (
          <p role="alert" className="font-mono text-[10px] text-red mb-3">
            {error}
          </p>
        )}

        {/* Draft preview */}
        <AnimatePresence>
          {item.draft_response && !(isHuman && editing) && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.35 }}
              className="overflow-hidden"
            >
              <div className="bg-s2 border border-b1 rounded-lg p-3 mb-3">
                <p className="font-mono text-[9px] text-muted tracking-widest mb-2">DRAFT RESPONSE</p>
                <p className="text-xs text-muted2 leading-relaxed line-clamp-3">
                  {item.draft_response}
                </p>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Something the reviewer should know; the action itself succeeded */}
        {item.notice && (
          <p role="alert" className="font-mono text-[10px] text-amber mb-3">
            {item.notice}
          </p>
        )}

        {/* The outgoing reply */}
        {delivery && (
          <div className="mb-3">
            <p role="status" className={`font-mono text-[10px] ${delivery.tone}`}>{delivery.text}</p>
            {delivery.actions && onDelivery && (
              <div className="flex gap-2 mt-2">
                {delivery.actions.map(({ action, label }) => (
                  <button
                    key={action}
                    type="button"
                    disabled={busy}
                    onClick={() => run(() => onDelivery(item.id, action))}
                    className={`${BUTTON} flex-1 border-b2 bg-s2 text-muted2`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Human review actions */}
        <AnimatePresence>
          {isHuman && onApprove && !editing && (
            <motion.div
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 8 }}
              className="flex gap-2"
            >
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => onApprove(item.id))}
                className="flex-1 py-2 px-3 rounded-lg border border-green/30 bg-green/5 text-green font-mono text-[10px] tracking-widest hover:bg-green/10 hover:border-green/50 transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                APPROVE
              </button>
              {onSaveEdit && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={startEdit}
                  aria-label="Edit the draft response before approving"
                  className="flex-1 py-2 px-3 rounded-lg border border-cyan/30 bg-cyan/5 text-cyan font-mono text-[10px] tracking-widest hover:bg-cyan/10 hover:border-cyan/50 transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  EDIT
                </button>
              )}
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => onReject(item.id))}
                className="flex-1 py-2 px-3 rounded-lg border border-red/30 bg-red/5 text-red font-mono text-[10px] tracking-widest hover:bg-red/10 hover:border-red/50 transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                REJECT
              </button>
            </motion.div>
          )}
          {isHuman && editing && (
            <motion.div
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 8 }}
              className="flex gap-2"
            >
              <button
                type="button"
                disabled={busy || !editText.trim()}
                onClick={saveEdit}
                className="flex-1 py-2 px-3 rounded-lg border border-green/30 bg-green/5 text-green font-mono text-[10px] tracking-widest hover:bg-green/10 hover:border-green/50 transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {busy ? 'SAVING...' : 'SAVE AND APPROVE'}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={cancelEdit}
                className="flex-1 py-2 px-3 rounded-lg border border-b2 bg-s2 text-muted2 font-mono text-[10px] tracking-widest hover:border-muted transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                CANCEL
              </button>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </motion.div>
  )
}
