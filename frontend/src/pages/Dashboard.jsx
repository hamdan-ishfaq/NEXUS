import { useEffect, useRef, useState } from 'react'
import Analytics from '../components/Analytics'
import AssistantPanel from '../components/AssistantPanel'
import GmailPanel from '../components/GmailPanel'
import SharePanel from '../components/SharePanel'
import Tour from '../components/Tour'
import { PageHead, ThemeButton } from '../components/ui'
import { useAuth } from '../lib/AuthContext'
import { go, useRoute } from '../lib/router'
import { useStream } from '../lib/useStream'
import { useTour } from '../lib/useTour'
import ComposePage from './ComposePage'
import DocumentsPage from './DocumentsPage'
import HistoryPage from './HistoryPage'
import ReviewPage from './ReviewPage'

const NAV = [
  ['review', 'Review'], ['new', 'New message'], ['documents', 'Documents'],
  ['history', 'History'], ['results', 'Results'], ['connections', 'Connections'],
]

export default function Dashboard() {
  const { user, logout } = useAuth()
  const businessId = user?.business_id
  const { items, listState, reload, submit, approve, retry, deliver, resolveAction } = useStream(businessId)
  const route = useRoute()
  const page = NAV.some(([key]) => key === route.page) ? route.page : 'review'
  const [menu, setMenu] = useState(false)
  const main = useRef(null)
  const tour = useTour(user?.user_id || user?.email)
  const { complete } = tour
  const waiting = items.filter(i => i.status === 'pending_human').length

  // Move focus to the new page's title, so keyboard and screen reader users follow.
  const first = useRef(true)
  useEffect(() => {
    if (first.current) { first.current = false; return }
    window.scrollTo(0, 0)
    main.current?.querySelector('h1')?.focus()
  }, [page])

  useEffect(() => {
    if (page === 'history' && route.arg) complete('history')
  }, [page, route.arg, complete])

  const decide = async (id, action, text, actions) => {
    const result = await approve(id, action, text, actions)
    complete('decide')
    return result
  }
  const handlers = {
    onApprove: (id, actions) => decide(id, 'approve', undefined, actions),
    onReject: id => decide(id, 'reject'),
    onSaveEdit: (id, text, actions) => decide(id, 'edit', text, actions),
    onRetry: retry,
    onDelivery: deliver,
    onAction: resolveAction,
  }

  const send = (text, type) => {
    submit(businessId, text, type, id => {
      // Follow the new message: the temporary id first, then the saved one.
      if (!id.startsWith('temp-') && !window.location.hash.startsWith('#/review/temp-')) return
      go('review', id)
    })
    complete('message')
  }

  return (
    <div className="max-w-[90rem] mx-auto px-3 sm:px-6" style={{ paddingBottom: tour.on ? '13rem' : '3rem' }}>
      <header className="top-bar flex flex-wrap items-center justify-between gap-x-3">
        <a className="brand" href="#/review">NEXUS</a>
        <button type="button" className="btn btn-secondary xl:hidden ml-auto" aria-expanded={menu} aria-controls="menu" onClick={() => setMenu(!menu)}>
          Menu{waiting > 0 && <span className="count" aria-label={`${waiting} waiting`}>{waiting}</span>}
        </button>
        <div id="menu" className={`${menu ? 'flex' : 'hidden'} xl:flex w-full xl:w-auto xl:flex-1 flex-col xl:flex-row xl:items-center`}>
          <nav aria-label="Main" className="flex flex-col xl:flex-row xl:mx-auto">
            {NAV.map(([key, name]) => (
              <a key={key} className="nav-link" href={`#/${key}`} aria-current={page === key ? 'page' : undefined} onClick={() => setMenu(false)}>
                {name}
                {key === 'review' && waiting > 0 && <span className="count" aria-label={`${waiting} waiting`}>{waiting}</span>}
              </a>
            ))}
          </nav>
          <div className="flex items-center gap-3">
            <button type="button" className="text-link" onClick={() => { tour.restart(); setMenu(false); go('documents') }}>Tour</button>
            <button type="button" className="text-link" onClick={() => { logout(); go('') }}>Sign out</button>
          </div>
        </div>
        <ThemeButton />
      </header>

      <main ref={main}>
        {page === 'review' && (
          <ReviewPage items={items} listState={listState} reload={reload} selected={route.arg} businessId={businessId} tour={tour} handlers={handlers} />
        )}
        {page === 'new' && <ComposePage onSend={send} />}
        {page === 'documents' && <DocumentsPage businessId={businessId} onAdded={() => complete('doc')} onPdfDone={reload} />}
        {page === 'history' && <HistoryPage items={items} listState={listState} reload={reload} selected={route.arg} handlers={handlers} />}
        {page === 'results' && (
          <>
            <PageHead title="Results">What came in and what happened to it.</PageHead>
            <Analytics businessId={businessId} />
          </>
        )}
        {page === 'connections' && (
          <>
            <PageHead title="Connections">Let an AI assistant use this inbox, let mail come in by itself, or let a client look on.</PageHead>
            <div className="grid gap-4 lg:grid-cols-2 items-start">
              <AssistantPanel businessId={businessId} />
              <SharePanel businessId={businessId} />
              <GmailPanel businessId={businessId} />
            </div>
          </>
        )}
      </main>
      <Tour tour={tour} page={page} />
    </div>
  )
}
