import { useId, useState } from 'react'
import { categoryName, explainReason, statusName, urgencyName } from '../lib/explain'
import { PROCESSING } from '../lib/useStream'
import Actions from './card/Actions'
import Delivery from './card/Delivery'
import DraftText from './card/DraftText'
import Lookups from './card/Lookups'
import Progress from './card/Progress'
import Sources from './card/Sources'

const when = value => (value ? new Date(value).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '')

// What the decision panel says about this item.
function headline(item, running) {
  const passages = item.passages?.length
  if (running) {
    return item.status === 'pending'
      ? ['Waiting for a worker', 'The message is saved. If this takes long, check that the worker is running.']
      : ['Working on it', 'You can leave this screen. Nothing is lost.']
  }
  switch (item.status) {
    case 'pending_human': return ['Your decision', explainReason(item.route, { sources: passages })]
    case 'auto_handled': return ['Handled without you', explainReason(item.route)]
    case 'approved': return ['Approved', `${item.reviewed_by ? `By ${item.reviewed_by}. ` : ''}${when(item.resolved_at)}`]
    case 'rejected': return ['Rejected', 'Nothing is sent. Answer the customer yourself if they still need a reply.']
    case 'failed': return ['Processing failed', 'Press retry. It continues at the step that failed.']
    default: return ['Not saved', 'Check the connection, then send the message again.']
  }
}

// One message from arrival to reply: message, draft, decision and sources.
export default function PipelineCard({ item, onApprove, onReject, onSaveEdit, onRetry, onDelivery, onAction }) {
  const [editing, setEditing] = useState(false)
  const [editText, setEditText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [cited, setCited] = useState(0)
  const [ticked, setTicked] = useState([])
  const textId = useId()
  const running = PROCESSING.includes(item.status)
  const isHuman = item.status === 'pending_human'
  const isFailed = item.status === 'failed'
  const passages = item.passages || []
  const actions = item.actions || []
  const [title, explanation] = headline(item, running)
  const edited = item.original_draft && item.original_draft !== item.draft_response

  // Runs a review action. While it runs the buttons are disabled; on failure the
  // error is shown and the screen keeps its state (including any typed text).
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
    run(() => onSaveEdit(item.id, text, ticked), () => setEditing(false))
  }

  const onEditKeyDown = (e) => {
    if (e.key === 'Escape') cancelEdit()
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) saveEdit()
  }

  const cite = n => {
    setCited(n)
    document.getElementById(`${textId}-source-${n}`)?.scrollIntoView?.({ block: 'nearest' })
  }

  return (
    <article className="space-y-4 enter" aria-label="Message and reply">
      <div className="panel space-y-2" style={{ paddingBlock: '0.75rem' }}>
        <p className="flex flex-wrap items-center gap-2">
          <span className={`pill ${isFailed || item.status === 'error' ? 'pill-fault' : 'pill-strong'}`}>{statusName(item.status)}</span>
          {item.category && <span className="pill">{categoryName(item.category)}</span>}
          {item.urgency && <span className="pill">{urgencyName(item.urgency)}</span>}
          {item.created_at && <span className="small soft">Received {when(item.created_at)}</span>}
        </p>
        <Progress done={item.agents} active={item.activeStep} running={running} finished={item.agents?.includes('router')} />
      </div>

      <div className="review-grid">
        <section className="panel a-message" aria-labelledby={`${textId}-message`}>
          <h2 id={`${textId}-message`}>Message</h2>
          {item.sender_email && <p className="small soft">From {item.sender_email}</p>}
          {item.subject && <p className="small soft">{item.subject}</p>}
          <p className="pre mt-2" style={{ maxHeight: '24rem', overflow: 'auto' }}>{item.original_text}</p>
        </section>

        <section className="panel a-draft" aria-labelledby={`${textId}-draft`}>
          <h2 id={`${textId}-draft`}>{item.status === 'approved' || item.status === 'auto_handled' ? 'Reply' : 'Draft reply'}</h2>
          {isHuman && editing ? (
            <div className="mt-2">
              <label htmlFor={textId} className="label">Edit draft response</label>
              <textarea
                id={textId}
                className="field"
                value={editText}
                onChange={e => setEditText(e.target.value)}
                onKeyDown={onEditKeyDown}
                disabled={busy}
                rows={10}
                aria-describedby={`${textId}-hint`}
                autoFocus
              />
              <p id={`${textId}-hint`} className="small soft mt-1">
                {editText.trim() ? 'Ctrl+Enter to save, Esc to cancel' : 'The response cannot be empty.'}
              </p>
            </div>
          ) : item.draft_response ? (
            <div className="mt-2"><DraftText text={item.draft_response} passages={passages} onCite={cite} /></div>
          ) : (
            <p className="soft mt-2">{running ? 'The draft appears here.' : 'No draft was written. Reject this and answer yourself.'}</p>
          )}
          {edited && !editing && (
            <details className="mt-3 small">
              <summary className="text-link">Edited by a person. Show the first draft</summary>
              <p className="pre soft">{item.original_draft}</p>
            </details>
          )}
        </section>

        <section className="panel a-decision space-y-3" aria-labelledby={`${textId}-decision`} data-tour="decide">
          <div>
            <h2 id={`${textId}-decision`}>{title}</h2>
            <p className="mt-1">{explanation}</p>
          </div>

          {(isFailed || (item.status === 'pending' && item.processing_error)) && (
            <p role="status" className="problem">{item.processing_error || 'Processing failed.'}</p>
          )}
          {isFailed && onRetry && (
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => run(() => onRetry(item.id))}>Retry</button>
          )}
          {item.status === 'error' && <p role="status" className="problem">Could not submit this message. Nothing was saved.</p>}

          {error && <p role="alert" className="problem">{error}</p>}
          {/* Something the reviewer should know; the action itself succeeded */}
          {item.notice && <p role="alert" className="problem">{item.notice}</p>}

          {item.delivery && (
            <Delivery item={item} busy={busy} onAction={onDelivery && (action => run(() => onDelivery(item.id, action)))} />
          )}

          <Actions
            actions={actions} deciding={isHuman && Boolean(onApprove)} ticked={ticked} busy={busy}
            onTick={id => setTicked(now => (now.includes(id) ? now.filter(x => x !== id) : [...now, id]))}
            onResolve={onAction && ((id, decision) => run(() => onAction(item.id, id, decision)))}
          />

          {isHuman && onApprove && !editing && (
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => run(() => onApprove(item.id, ticked))}>
                {ticked.length ? `Approve reply and ${ticked.length === 1 ? 'action' : `${ticked.length} actions`}` : 'Approve'}
              </button>
              {onSaveEdit && (
                <button type="button" className="btn btn-secondary" disabled={busy} onClick={startEdit} aria-label="Edit the draft response before approving">
                  Edit
                </button>
              )}
              <button type="button" className="text-link btn-danger ml-2" disabled={busy} onClick={() => run(() => onReject(item.id))}>Reject</button>
            </div>
          )}
          {isHuman && editing && (
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn btn-primary" disabled={busy || !editText.trim()} onClick={saveEdit}>
                {busy ? 'Saving...' : 'Save and approve'}
              </button>
              <button type="button" className="btn btn-secondary" disabled={busy} onClick={cancelEdit}>Cancel</button>
            </div>
          )}

          <details className="small">
            <summary className="text-link">Technical details</summary>
            <dl className="mono space-y-1">
              <div><dt className="inline">item: </dt><dd className="inline">{item.id}</dd></div>
              <div><dt className="inline">status: </dt><dd className="inline">{item.status}</dd></div>
              <div><dt className="inline">steps finished: </dt><dd className="inline">{(item.agents || []).join(', ') || 'none'}</dd></div>
              <div><dt className="inline">category: </dt><dd className="inline">{item.category || 'not set'}</dd></div>
              <div><dt className="inline">urgency: </dt><dd className="inline">{item.urgency ?? 'not set'}</dd></div>
              <div><dt className="inline">quality score: </dt><dd className="inline">{item.quality_score ?? 'not set'}</dd></div>
              <div><dt className="inline">route reason: </dt><dd className="inline">{item.route || 'not set'}</dd></div>
              {item.critique && <div><dt className="inline">critique: </dt><dd className="inline">{item.critique}</dd></div>}
            </dl>
          </details>
        </section>

        <Sources passages={passages} active={cited} running={running} idPrefix={textId}>
          <Lookups calls={item.tool_calls || []} idPrefix={textId} />
        </Sources>
      </div>
    </article>
  )
}
