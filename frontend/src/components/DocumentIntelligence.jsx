import { useState } from 'react'
import { apiFetch, readEvents } from '../lib/api'
import { go } from '../lib/router'
import Progress from './card/Progress'

const words = key => key.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase())
const show = value => (Array.isArray(value) ? value.join(', ') : typeof value === 'object' ? JSON.stringify(value) : String(value))

function List({ title, items, problem }) {
  if (!items?.length) return null
  return (
    <div className={problem ? 'problem' : 'good'}>
      <h3>{title}</h3>
      <ul className="list-disc pl-5">{items.map((text, i) => <li key={i}>{show(text)}</li>)}</ul>
    </div>
  )
}

export default function DocumentIntelligence({ businessId, onComplete }) {
  const [dragging, setDragging] = useState(false)
  const [processing, setProcessing] = useState(false)
  const [agents, setAgents] = useState([])
  const [active, setActive] = useState(null)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [filename, setFilename] = useState(null)

  const processFile = async file => {
    if (!file || !file.name.toLowerCase().endsWith('.pdf')) {
      setError('Only PDF files can be read. Choose a file ending in .pdf.')
      return
    }
    setProcessing(true)
    setAgents([])
    setResult(null)
    setError(null)
    setFilename(file.name)

    const form = new FormData()
    form.append('business_id', businessId)
    form.append('file', file)
    let id = null
    let ended = false
    try {
      const res = await apiFetch('/api/documents/upload', { method: 'POST', body: form })
      if (!res.ok) {
        const body = await res.json().catch(() => ({}))
        throw new Error(typeof body.detail === 'string' ? body.detail : 'Upload failed')
      }
      await readEvents(res, (event, data) => {
        id = data.item_id || id
        if (event === 'step_started') setActive(data.agent)
        if (event === 'agent_complete') setAgents(prev => [...prev, data.agent])
        if (event === 'complete') {
          ended = true
          setResult({ ...data, id })
          onComplete?.(data)
        }
        if (event === 'error') {
          ended = true
          setError(data.error)
        }
      })
      if (!ended) setError('The connection ended early. The document is saved: look under History.')
    } catch (e) {
      setError(e.message)
    } finally {
      setProcessing(false)
    }
  }

  const drop = event => {
    event.preventDefault()
    setDragging(false)
    const file = event.dataTransfer.files[0]
    if (file && !processing) processFile(file)
  }

  const extracted = result?.extracted_fields ?? {}
  const fields = Object.entries(extracted.extracted_fields ?? {}).filter(([, v]) => v && (!Array.isArray(v) || v.length))

  return (
    <section className="panel space-y-4" aria-labelledby="pdf-title">
      <div>
        <h2 id="pdf-title">Check a PDF</h2>
        <p className="soft">A contract or invoice is read for its parties, terms and risks. A person always checks the result.</p>
      </div>
      <div
        onDragOver={e => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
        className="rounded-2xl border-2 border-dashed p-6 text-center"
        style={{ borderColor: 'var(--line-strong)', background: dragging ? 'var(--hi)' : 'transparent' }}
      >
        <label className="btn btn-secondary">
          {processing ? `Reading ${filename}...` : 'Choose a PDF'}
          <input type="file" accept=".pdf" className="sr-only" disabled={processing} onChange={e => { if (e.target.files[0]) processFile(e.target.files[0]); e.target.value = '' }} />
        </label>
        <p className="small soft mt-2">or drop it here, up to 10 MB</p>
      </div>
      {(processing || result) && <Progress done={agents} active={active} running={processing} />}
      {error && <p role="alert" className="problem">{error}</p>}
      {result && (
        <div className="space-y-4 enter">
          <h3>{filename}</h3>
          {result.research_summary && <p>{result.research_summary}</p>}
          {fields.length > 0 && (
            <dl className="grid sm:grid-cols-2 gap-3">
              {fields.map(([key, value]) => (
                <div key={key}><dt className="small soft">{words(key)}</dt><dd className="m-0">{show(value)}</dd></div>
              ))}
            </dl>
          )}
          <List title="Parties" items={extracted.key_entities?.parties} />
          <List title="Unusual clauses" items={extracted.unusual_clauses ?? extracted.extracted_fields?.unusual_clauses} problem />
          <List title="Risks" items={extracted.risk_flags ?? extracted.extracted_fields?.risk_flags} problem />
          {result.draft_response && <div><h3>Suggested reply</h3><p className="pre">{result.draft_response}</p></div>}
          {result.id && <button type="button" className="btn btn-secondary" onClick={() => go('review', result.id)}>Review it</button>}
        </div>
      )}
    </section>
  )
}
