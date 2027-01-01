import { useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'

import { apiFetch } from '../lib/api'
const API = ''

const DOC_TYPES = ['faq', 'policy', 'pricing', 'ticket']

async function failureText(res) {
  try {
    const body = await res.json()
    return typeof body.detail === 'string' ? body.detail : ''
  } catch {
    return ''
  }
}

export default function KBPanel({ businessId }) {
  const [docs, setDocs] = useState([])
  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const [docType, setDocType] = useState('faq')
  const [loading, setLoading] = useState(false)
  const [urlInput, setUrlInput] = useState('')
  const [crawling, setCrawling] = useState(false)
  const [status, setStatus] = useState(null)  // null | 'ok' | 'error'
  const [errorText, setErrorText] = useState('')

  const crawlUrl = async () => {
    if (!urlInput.trim() || crawling) return
    setCrawling(true)
    setStatus(null)
    try {
      const res = await apiFetch(`${API}/api/businesses/${businessId}/kb/crawl`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: urlInput.trim(), doc_type: docType }),
      })
      if (res.ok) {
        const doc = await res.json()
        setDocs(prev => [{ id: doc.id, title: doc.title, doc_type: docType }, ...prev])
        setUrlInput('')
        setStatus('ok')
        setTimeout(() => setStatus(null), 3000)
      } else {
        setErrorText(await failureText(res))
        setStatus('error')
      }
    } catch {
      setErrorText('')
      setStatus('error')
    } finally { setCrawling(false) }
  }

  const submit = async () => {
    if (!title.trim() || !content.trim() || loading) return
    setLoading(true)
    setStatus(null)

    try {
      const res = await apiFetch(`${API}/api/businesses/${businessId}/kb`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: title.trim(), content: content.trim(), doc_type: docType }),
      })
      if (res.ok) {
        const doc = await res.json()
        setDocs(prev => [doc, ...prev])
        setTitle('')
        setContent('')
        setStatus('ok')
        setTimeout(() => setStatus(null), 3000)
      } else {
        setErrorText(await failureText(res))
        setStatus('error')
      }
    } catch {
      setErrorText('')
      setStatus('error')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="rounded-xl border border-b1 bg-s1/80 backdrop-blur-sm overflow-hidden">
      <div className="px-5 py-4 border-b border-b1 flex items-center justify-between">
        <p className="font-mono text-[9px] tracking-widest text-muted uppercase">Knowledge Base</p>
        <span className="font-mono text-[9px] text-muted2">{docs.length} docs</span>
      </div>

      <div className="p-5 space-y-3">
        {/* Doc type */}
        <div className="flex gap-1">
          {DOC_TYPES.map(t => (
            <button
              key={t}
              onClick={() => setDocType(t)}
              className={`flex-1 py-1 rounded font-mono text-[8px] tracking-widest border transition-all duration-200 ${
                docType === t
                  ? 'border-teal/40 bg-teal/8 text-teal'
                  : 'border-b2 text-muted hover:text-muted2'
              }`}
            >
              {t.toUpperCase()}
            </button>
          ))}
        </div>

        {/* Title */}
        <input
          value={title}
          onChange={e => setTitle(e.target.value)}
          placeholder="Document title..."
          className="w-full bg-s2 border border-b1 rounded-lg px-3 py-2 text-xs text-text placeholder-muted focus:outline-none focus:border-teal/40 transition-colors font-mono"
        />

        {/* Content */}
        <textarea
          value={content}
          onChange={e => setContent(e.target.value)}
          placeholder="Paste document content — FAQ, policy, pricing, past ticket resolution..."
          className="w-full h-28 bg-s2 border border-b1 rounded-lg p-3 text-xs text-text placeholder-muted resize-none focus:outline-none focus:border-teal/40 transition-colors font-sans leading-relaxed"
        />

        {/* URL Crawl */}
        <div className="flex gap-2">
          <input
            value={urlInput}
            onChange={e => setUrlInput(e.target.value)}
            placeholder="https://... crawl a URL into KB"
            className="flex-1 bg-s2 border border-b1 rounded-lg px-3 py-2 text-xs text-text placeholder-muted focus:outline-none focus:border-cyan/40 transition-colors font-mono"
          />
          <button
            onClick={crawlUrl}
            disabled={!urlInput.trim() || crawling}
            className="px-3 py-2 rounded-lg border border-cyan/30 bg-cyan/5 text-cyan font-mono text-[8px] tracking-widest hover:bg-cyan/10 disabled:opacity-30 transition-all"
          >
            {crawling ? '...' : 'CRAWL'}
          </button>
        </div>

        {/* Submit */}
        <button
          onClick={submit}
          disabled={!title.trim() || !content.trim() || loading}
          className="w-full py-2 rounded-lg border border-teal/30 bg-teal/5 text-teal font-mono text-[9px] tracking-widest hover:bg-teal/10 hover:border-teal/50 disabled:opacity-30 disabled:cursor-not-allowed transition-all duration-200"
        >
          {loading ? 'INDEXING...' : 'ADD TO KB  ↵'}
        </button>

        {/* Status feedback */}
        <AnimatePresence>
          {status && (
            <motion.p
              initial={{ opacity: 0, y: -4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className={`font-mono text-[9px] text-center tracking-widest ${status === 'ok' ? 'text-green' : 'text-red'}`}
            >
              {status === 'ok' ? '✓ INDEXED — next pipeline run will use this doc' : `✗ ${errorText || 'UPLOAD FAILED'}`}
            </motion.p>
          )}
        </AnimatePresence>

        {/* Doc list */}
        {docs.length > 0 && (
          <div className="space-y-1 pt-1">
            {docs.map(doc => (
              <div key={doc.id} className="flex items-center gap-2 py-1.5 px-2 rounded bg-s2 border border-b1">
                <div className="w-1 h-1 rounded-full bg-teal shrink-0" />
                <span className="font-mono text-[9px] text-text flex-1 truncate">{doc.title}</span>
                <span className="font-mono text-[8px] text-muted">{doc.doc_type}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
