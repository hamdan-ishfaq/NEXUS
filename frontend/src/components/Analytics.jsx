import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from '../lib/api'
import { categoryName, urgencyName } from '../lib/explain'
import { ErrorState, Loading } from './ui'

function Bars({ title, rows, note }) {
  if (!rows.length) return null
  const max = Math.max(...rows.map(r => r.total), 1)
  return (
    <section className="panel">
      <h2>{title}</h2>
      {note && <p className="small soft">{note}</p>}
      <ul className="rows mt-2">
        {rows.map(row => (
          <li key={row.name} className="py-2">
            <div className="flex justify-between gap-3">
              <span>{row.name}</span>
              <span className="tabular-nums text-right">{row.detail ?? row.total}</span>
            </div>
            <div className="bar" aria-hidden="true">
              {row.parts
                ? row.parts.map((part, i) => <span key={i} style={{ width: `${(part / max) * 100}%` }} />)
                : <span style={{ width: `${(row.total / max) * 100}%` }} />}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

export default function Analytics({ businessId }) {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)

  const load = useCallback(async () => {
    try {
      const res = await apiFetch(`/api/analytics/${businessId}`)
      if (!res.ok) throw new Error()
      setData(await res.json())
      setFailed(false)
    } catch {
      setFailed(true)
    }
  }, [businessId])

  useEffect(() => {
    load()
    const id = setInterval(load, 30000)
    return () => clearInterval(id)
  }, [load])

  if (!data) {
    return <div className="panel">{failed ? <ErrorState onRetry={load}>Could not load the numbers.</ErrorState> : <Loading what="numbers" />}</div>
  }
  if (!data.total) return <div className="panel"><p>No numbers yet. They appear once the first message has been processed.</p></div>

  const share = data.total ? Math.round((data.auto_handled / data.total) * 100) : 0
  const categories = Object.entries(data.by_category || {}).map(([name, v]) => ({
    name: categoryName(name), total: v.total, detail: `${v.total}, ${v.review} waiting`,
  }))
  const days = (data.daily_volume || []).map(d => ({
    name: new Date(`${d.date}T00:00`).toLocaleDateString([], { day: 'numeric', month: 'short' }),
    total: d.total, parts: [d.auto, d.total - d.auto], detail: `${d.total}, ${d.auto} automatic`,
  }))
  const urgency = (data.urgency_dist || []).map(u => ({ name: urgencyName(u.urgency), total: u.total }))

  return (
    <div className="space-y-4">
      <dl className="panel facts">
        <div><dt>Messages</dt><dd>{data.total}</dd></div>
        <div><dt>Handled without a person</dt><dd>{data.auto_handled} ({share}%)</dd></div>
        <div><dt>Waiting for you</dt><dd>{data.pending_human}</dd></div>
        <div><dt>Average check score</dt><dd>{Math.round((data.avg_quality || 0) * 100)} of 100</dd></div>
      </dl>
      <div className="grid gap-4 lg:grid-cols-3 items-start">
        <Bars title="By topic" rows={categories} />
        <Bars title="Last 14 days" note="Dark: automatic. Yellow: everything else." rows={days} />
        <Bars title="By urgency" rows={urgency} />
      </div>
    </div>
  )
}
