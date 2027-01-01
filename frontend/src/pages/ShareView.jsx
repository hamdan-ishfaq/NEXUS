import { useCallback, useEffect, useState } from 'react'
import { ErrorState, Loading, PageHead, ThemeButton } from '../components/ui'
import { categoryName, statusName } from '../lib/explain'

export default function ShareView() {
  const token = window.location.pathname.split('/share/')[1]
  const [data, setData] = useState(null)
  const [error, setError] = useState(token ? '' : 'This is not a valid share link.')

  const load = useCallback(async () => {
    if (!token) return
    try {
      const res = await fetch(`/api/share/view/${token}`)
      if (!res.ok) {
        setData(null)
        setError(res.status === 404 ? 'Share link not found. Ask for a new one.' : 'This link has expired or was revoked. Ask for a new one.')
        return
      }
      setData(await res.json())
      setError('')
    } catch {
      setError('Could not reach the server.')
    }
  }, [token])

  useEffect(() => {
    load() // eslint-disable-line react-hooks/set-state-in-effect -- state is set after the request
    const id = setInterval(load, 10000)
    return () => clearInterval(id)
  }, [load])

  return (
    <div className="max-w-4xl mx-auto px-3 sm:px-6 pb-12">
      <header className="top-bar flex items-center justify-between">
        <a className="brand" href="/">NEXUS</a>
        <span className="pill ml-auto mr-1">Read only</span>
        <ThemeButton />
      </header>
      <main>
        {!data ? (
          <>
            <PageHead title="Shared view">Customer messages and the replies drafted for them.</PageHead>
            <div className="panel">{error ? <ErrorState onRetry={token ? load : undefined}>{error}</ErrorState> : <Loading what="the shared view" />}</div>
          </>
        ) : (
          <>
            <PageHead title={data.business_name}>{data.token_label}. Updates every 10 seconds.</PageHead>
            <div className="space-y-4">
              <dl className="panel facts">
                <div><dt>Messages</dt><dd>{data.stats.total}</dd></div>
                <div><dt>Handled without a person</dt><dd>{data.stats.auto_handled}</dd></div>
                <div><dt>Waiting for a person</dt><dd>{data.stats.pending_human}</dd></div>
                <div><dt>Average check score</dt><dd>{Math.round((data.stats.avg_quality || 0) * 100)} of 100</dd></div>
              </dl>
              <section className="panel" aria-labelledby="recent">
                <h2 id="recent">Recent messages</h2>
                {data.recent_items.length === 0 ? <p className="mt-2">Nothing has come in yet.</p> : (
                  <ul className="rows">
                    {data.recent_items.map(item => (
                      <li key={item.id} className="py-3 space-y-2">
                        <p className="pre">{item.preview}{item.preview?.length >= 120 && '...'}</p>
                        <p className="flex flex-wrap items-center gap-2">
                          <span className="pill pill-strong">{statusName(item.status.toLowerCase())}</span>
                          {item.category && item.category !== 'UNKNOWN' && <span className="pill">{categoryName(item.category)}</span>}
                          <span className="small soft">{new Date(item.created_at).toLocaleString()}</span>
                        </p>
                        {item.draft_response && !item.draft_response.startsWith('{') && (
                          <p className="small soft clamp-2">Draft: {item.draft_response}</p>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          </>
        )}
      </main>
    </div>
  )
}
