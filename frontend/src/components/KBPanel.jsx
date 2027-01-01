import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from '../lib/api'
import { SAMPLE_DOCS } from '../lib/sampleData'
import { ErrorState, Loading } from './ui'

const DOC_TYPES = [['faq', 'Questions and answers'], ['policy', 'Policy'], ['pricing', 'Pricing'], ['ticket', 'Past ticket']]

async function failureText(res) {
  try {
    const body = await res.json()
    return typeof body.detail === 'string' ? body.detail : ''
  } catch {
    return ''
  }
}

export default function KBPanel({ businessId, onAdded }) {
  const [docs, setDocs] = useState(null)
  const [listError, setListError] = useState(false)
  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const [docType, setDocType] = useState('faq')
  const [busy, setBusy] = useState('') // '' | 'text' | 'url'
  const [urlInput, setUrlInput] = useState('')
  const [result, setResult] = useState(null) // { ok, text }

  const load = useCallback(async () => {
    try {
      const res = await apiFetch(`/api/businesses/${businessId}/kb`)
      if (!res.ok) throw new Error()
      setDocs(await res.json())
      setListError(false)
    } catch {
      setListError(true)
    }
  }, [businessId])

  useEffect(() => { load() }, [load])

  const add = async (kind, path, body, done) => {
    setBusy(kind)
    setResult(null)
    try {
      const res = await apiFetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      if (res.ok) {
        done()
        setResult({ ok: true, text: 'Added. The next message can use it.' })
        onAdded?.()
        await load()
      } else {
        setResult({ ok: false, text: (await failureText(res)) || 'The document was not added. Try again.' })
      }
    } catch {
      setResult({ ok: false, text: 'Could not reach the server. Your text is still here, try again.' })
    } finally {
      setBusy('')
    }
  }

  const submit = event => {
    event.preventDefault()
    add('text', `/api/businesses/${businessId}/kb`, { title: title.trim(), content: content.trim(), doc_type: docType },
      () => { setTitle(''); setContent('') })
  }

  const crawl = event => {
    event.preventDefault()
    add('url', `/api/businesses/${businessId}/kb/crawl`, { url: urlInput.trim(), doc_type: docType }, () => setUrlInput(''))
  }

  const fill = () => {
    const doc = SAMPLE_DOCS[0]
    setTitle(doc.title)
    setContent(doc.content)
    setDocType(doc.doc_type)
  }

  return (
    <div className="grid gap-4 lg:grid-cols-2 items-start">
      <section className="panel space-y-4" aria-labelledby="add-doc">
        <h2 id="add-doc">Add a document</h2>
        <div className="choice" role="group" aria-label="Kind of document">
          {DOC_TYPES.map(([key, name]) => (
            <button key={key} type="button" aria-pressed={docType === key} onClick={() => setDocType(key)}>{name}</button>
          ))}
        </div>
        <form onSubmit={submit} className="space-y-3">
          <div>
            <label className="label" htmlFor="doc-title">Title</label>
            <input id="doc-title" className="field" value={title} onChange={e => setTitle(e.target.value)} />
          </div>
          <div>
            <label className="label" htmlFor="doc-content">Text</label>
            <textarea id="doc-content" className="field" rows={6} value={content} onChange={e => setContent(e.target.value)} />
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <button type="submit" className="btn btn-primary" data-tour="add-doc" disabled={!title.trim() || !content.trim() || Boolean(busy)}>
              {busy === 'text' ? 'Adding...' : 'Add to knowledge base'}
            </button>
            <button type="button" className="text-link" onClick={fill}>Fill in a sample</button>
          </div>
        </form>
        <form onSubmit={crawl}>
          <label className="label" htmlFor="doc-url">Or import a web page</label>
          <div className="flex flex-wrap gap-2">
            <input id="doc-url" className="field flex-1 min-w-48" style={{ width: 'auto' }} type="url" placeholder="https://" value={urlInput} onChange={e => setUrlInput(e.target.value)} />
            <button type="submit" className="btn btn-secondary" disabled={!urlInput.trim() || Boolean(busy)}>
              {busy === 'url' ? 'Importing...' : 'Import page'}
            </button>
          </div>
        </form>
        {result && <p role={result.ok ? 'status' : 'alert'} className={result.ok ? 'good' : 'problem'}>{result.text}</p>}
      </section>

      <section className="panel" aria-labelledby="doc-list">
        <h2 id="doc-list">Your documents{docs ? ` (${docs.length})` : ''}</h2>
        {listError ? <ErrorState onRetry={load}>Could not load the documents.</ErrorState>
          : !docs ? <Loading what="documents" />
            : docs.length === 0 ? <p className="mt-2">None yet. Replies are only as good as what is in here: add your policies and common answers.</p>
              : (
                <ul className="rows mt-2">
                  {docs.map(doc => (
                    <li key={doc.id} className="flex items-center justify-between gap-3 py-3">
                      <span className="min-w-0 break-words font-semibold">{doc.title}</span>
                      <span className="pill">{DOC_TYPES.find(t => t[0] === doc.doc_type)?.[1] || doc.doc_type}</span>
                    </li>
                  ))}
                </ul>
              )}
      </section>
    </div>
  )
}
