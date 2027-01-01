import { useState } from 'react'
import PipelineCard from '../components/PipelineCard'
import { ErrorState, Loading, PageHead } from '../components/ui'
import { categoryName, statusName } from '../lib/explain'
import { go } from '../lib/router'
import { PROCESSING } from '../lib/useStream'

const FILTERS = [
  ['all', 'All', () => true],
  ['processing', 'In progress', i => PROCESSING.includes(i.status)],
  ['auto', 'Automatic', i => i.status === 'auto_handled'],
  ['review', 'Waiting for you', i => i.status === 'pending_human'],
  ['failed', 'Failed', i => i.status === 'failed'],
]

const time = value => (value ? new Date(value).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '')

const DELIVERY = {
  held: 'Reply held: sending is switched off', pending: 'Reply waiting to be sent', sending: 'Reply being sent',
  sent: 'Reply sent', failed: 'Reply not sent', unclear: 'Unclear whether the reply arrived', no_address: 'No address to reply to',
}

const ACTION = {
  proposed: 'proposed, needs your approval', declined: 'not approved', approved: 'approved, waiting to run', running: 'running',
  done: 'done', failed: 'not done', unclear: 'unclear whether it was done',
}

function timeline(item) {
  const events = [[item.created_at, 'Message received and saved']]
  if (item.agents?.includes('router')) events.push([null, 'Draft written and checked'])
  if (item.status === 'pending_human') events.push([null, 'Waiting for a person'])
  if (item.status === 'failed') events.push([null, item.processing_error || 'Processing failed'])
  if (item.status === 'auto_handled') events.push([item.resolved_at, 'Handled without a person'])
  if (item.status === 'approved' || item.status === 'rejected') {
    const edited = item.original_draft && item.original_draft !== item.draft_response
    events.push([item.resolved_at,
      `${item.status === 'rejected' ? 'Rejected' : edited ? 'Edited and approved' : 'Approved'}${item.reviewed_by ? ` by ${item.reviewed_by}` : ''}`])
  }
  for (const action of item.actions || []) {
    if (ACTION[action.status]) events.push([null, `${action.tool.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase())}: ${ACTION[action.status]}`])
  }
  if (item.delivery) events.push([item.delivery.sent_at, DELIVERY[item.delivery.status] || item.delivery.status])
  return events
}

export default function HistoryPage({ items, listState, reload, selected, handlers }) {
  const [filter, setFilter] = useState('all')
  const match = FILTERS.find(f => f[0] === filter)[2]
  const shown = items.filter(match)
  const current = items.find(i => i.id === selected)

  if (current) {
    return (
      <>
        <PageHead title="Message history">What happened to this message, in order.</PageHead>
        <button type="button" className="text-link" onClick={() => go('history')}>Back to all messages</button>
        <div className="space-y-4">
          <section className="panel" aria-label="Timeline">
            <ol className="rows">
              {timeline(current).map(([at, what], i) => (
                <li key={i} className="flex flex-wrap justify-between gap-x-4 py-2">
                  <span className="font-semibold">{what}</span><span className="small soft">{time(at)}</span>
                </li>
              ))}
            </ol>
          </section>
          <PipelineCard key={current.id} item={current} {...handlers} />
        </div>
      </>
    )
  }

  return (
    <>
      <PageHead title="History">The last 50 messages and what happened to each.</PageHead>
      <div className="choice mb-3" role="group" aria-label="Filter messages">
        {FILTERS.map(([key, name, test]) => (
          <button key={key} type="button" aria-pressed={filter === key} onClick={() => setFilter(key)}>
            {name} ({items.filter(test).length})
          </button>
        ))}
      </div>
      <div className="panel">
        {listState === 'loading' && items.length === 0 ? <Loading what="history" />
          : listState === 'error' && items.length === 0 ? <ErrorState onRetry={reload}>Could not load your messages.</ErrorState>
            : shown.length === 0 ? (
              <p>{items.length ? 'No message matches this filter. Choose "All" to see every one.' : 'No messages yet. Add one under "New message".'}</p>
            ) : (
              <ul className="rows">
                {shown.map((item, i) => (
                  <li key={item.id}>
                    <button type="button" className="row-btn" data-tour={i === 0 ? 'history-row' : undefined} onClick={() => go('history', item.id)}>
                      <span className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
                        <span className="min-w-0 flex-1 basis-60">
                          <span className="clamp-2">{item.original_text}</span>
                          <span className="small soft block">
                            {[categoryName(item.category), time(item.created_at), item.delivery && DELIVERY[item.delivery.status]].filter(Boolean).join(' · ')}
                          </span>
                        </span>
                        <span className={`pill ${item.status === 'failed' ? 'pill-fault' : ''}`}>{statusName(item.status)}</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
      </div>
    </>
  )
}
