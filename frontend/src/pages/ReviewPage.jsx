import { useEffect } from 'react'
import PipelineCard from '../components/PipelineCard'
import SampleButton from '../components/SampleButton'
import { ErrorState, Loading, PageHead } from '../components/ui'
import { categoryName, statusName } from '../lib/explain'
import { go } from '../lib/router'
import { PROCESSING } from '../lib/useStream'

const needsCare = item => item.status === 'failed' || item.status === 'error'
  || ['failed', 'unclear'].includes(item.delivery?.status)
  || item.actions?.some(action => ['failed', 'unclear'].includes(action.status))

export default function ReviewPage({ items, listState, reload, selected, businessId, tour, handlers }) {
  const waiting = items.filter(i => i.status === 'pending_human')
  const care = items.filter(needsCare)
  const working = items.filter(i => PROCESSING.includes(i.status))
  const groups = [['Waiting for you', waiting], ['Needs attention', care], ['In progress', working]].filter(([, list]) => list.length)
  const current = items.find(i => i.id === selected) || waiting.at(-1) || care[0] || working[0]
  const next = waiting.filter(i => i.id !== current?.id).at(-1)

  // Pin the shown item, so it stays on screen after the decision.
  const currentId = current?.id
  useEffect(() => {
    if (currentId && currentId !== selected) window.history.replaceState(null, '', `#/review/${currentId}`)
  }, [currentId, selected])

  // Tour: "watch" is done when the shown item has finished.
  const finished = current && ['pending_human', 'auto_handled'].includes(current.status)
  const { complete, step } = tour
  useEffect(() => {
    if (finished && step?.id === 'watch') {
      const timer = setTimeout(() => complete('watch'), 2500)
      return () => clearTimeout(timer)
    }
    return undefined
  }, [finished, step?.id, complete])

  return (
    <>
      <PageHead title="Review" compact={Boolean(current)}>
        {listState !== 'ok' && items.length === 0 ? 'Replies wait here until a person decides.'
          : waiting.length === 0 ? 'Nothing is waiting for your decision.'
          : `${waiting.length} ${waiting.length === 1 ? 'reply is' : 'replies are'} waiting for your decision.`}
      </PageHead>
      {listState === 'loading' && items.length === 0 ? (
        <div className="panel"><Loading what="messages" /></div>
      ) : listState === 'error' && items.length === 0 ? (
        <div className="panel"><ErrorState onRetry={reload}>Could not load your messages.</ErrorState></div>
      ) : !current ? (
        <div className="panel space-y-4 max-w-2xl">
          <h2>{items.length ? 'All done' : 'No messages yet'}</h2>
          <p>{items.length
            ? 'Every reply has been decided. Earlier ones are under History.'
            : 'Add a document the replies should be based on, then send in a message. Or start with sample data.'}</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn btn-primary" onClick={() => go('new')}>Add a message</button>
            {items.length > 0 && <button type="button" className="btn btn-secondary" onClick={() => go('history')}>Open history</button>}
          </div>
          {items.length === 0 && <SampleButton businessId={businessId} onLoaded={reload} />}
        </div>
      ) : (
        <div className="space-y-4">
          {(groups.length > 1 || (groups[0]?.[1].length ?? 0) > 1) && (
            <nav className="panel" aria-label="Queue" style={{ paddingBlock: '0.6rem' }}>
              <div className="flex gap-6 overflow-x-auto pb-1">
                {groups.map(([name, list]) => (
                  <div key={name} className="flex-none">
                    <h2 className="small mb-1">{name} ({list.length})</h2>
                    <ul className="flex gap-2 list-none m-0 p-0">
                      {[...list].reverse().map(item => (
                        <li key={item.id} className="w-56">
                          <button type="button" className="row-btn" aria-current={item.id === current.id} onClick={() => go('review', item.id)}>
                            <span className="block text-sm truncate">{item.original_text}</span>
                            <span className="block text-xs soft">{item.category ? categoryName(item.category) : statusName(item.status)}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </nav>
          )}
          <PipelineCard key={current.id} item={current} {...handlers} />
          {current.status !== 'pending_human' && !PROCESSING.includes(current.status) && (
            <div className="panel flex flex-wrap items-center gap-3">
              <p className="flex-1 min-w-48">{next ? 'Another reply is waiting.' : 'Nothing else is waiting.'}</p>
              {next
                ? <button type="button" className="btn btn-primary" onClick={() => go('review', next.id)}>Next reply</button>
                : <button type="button" className="btn btn-secondary" onClick={() => go('history', current.id)}>See its history</button>}
            </div>
          )}
        </div>
      )}
    </>
  )
}
