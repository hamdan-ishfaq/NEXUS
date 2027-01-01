import { useState, useRef } from 'react'
import { motion, AnimatePresence } from 'framer-motion'

import { apiFetch } from '../lib/api'
const API = ''

const AGENTS = ['triage', 'context', 'research', 'draft', 'quality', 'router']

export default function DocumentIntelligence({ businessId, onComplete }) {
  const [dragging, setDragging]   = useState(false)
  const [processing, setProcessing] = useState(false)
  const [agents, setAgents]       = useState([])
  const [result, setResult]       = useState(null)
  const [error, setError]         = useState(null)
  const [filename, setFilename]   = useState(null)
  const inputRef = useRef()

  const processFile = async (file) => {
    if (!file || !file.name.endsWith('.pdf')) {
      setError('Only PDF files supported')
      return
    }

    setProcessing(true)
    setAgents([])
    setResult(null)
    setError(null)
    setFilename(file.name)

    const formData = new FormData()
    formData.append('business_id', businessId)
    formData.append('file', file)

    try {
      const res = await apiFetch(`${API}/api/documents/upload`, {
        method: 'POST',
        body: formData,
      })

      if (!res.ok) {
        const err = await res.json()
        setError(err.detail || 'Upload failed')
        setProcessing(false)
        return
      }

      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })

        const lines = buffer.split('\n')
        buffer = lines.pop()

        let event = null
        let data = null
        for (const line of lines) {
          if (line.startsWith('event: ')) event = line.slice(7).trim()
          if (line.startsWith('data: ')) {
            try { data = JSON.parse(line.slice(6)) } catch {}
          }
          if (event && data) {
            if (event === 'agent_complete') {
              const _agent = data.agent; setAgents(prev => [...prev, _agent])
            }
            if (event === 'complete') {
              setResult(data)
              setProcessing(false)
              if (onComplete) onComplete(data)
            }
            if (event === 'error') {
              setError(data.error)
              setProcessing(false)
            }
            event = null
            data = null
          }
        }
      }
    } catch (e) {
      setError(e.message)
      setProcessing(false)
    }
  }

  const onDrop = (e) => {
    e.preventDefault()
    setDragging(false)
    const file = e.dataTransfer.files[0]
    if (file) processFile(file)
  }

  const fields = result?.extracted_fields?.extracted_fields ?? {}
  const unusual = result?.extracted_fields?.unusual_clauses ?? []
  const risks   = result?.extracted_fields?.risk_flags ?? []
  const parties = result?.extracted_fields?.key_entities?.parties ?? []

  return (
    <div className="space-y-4">
      {/* Drop zone */}
      <motion.div
        onDragOver={e => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => !processing && inputRef.current?.click()}
        animate={{
          borderColor: dragging ? '#2dd4bf' : processing ? '#38bdf8' : '#1e2530',
          backgroundColor: dragging ? 'rgba(45,212,191,0.05)' : 'transparent',
        }}
        className="rounded-xl border-2 border-dashed p-8 text-center cursor-pointer transition-colors"
      >
        <input
          ref={inputRef}
          type="file"
          accept=".pdf"
          className="hidden"
          onChange={e => e.target.files[0] && processFile(e.target.files[0])}
        />

        {processing ? (
          <div>
            <div className="flex justify-center gap-1 mb-3">
              {[0,1,2].map(i => (
                <motion.div
                  key={i}
                  animate={{ scaleY: [1, 2, 1] }}
                  transition={{ repeat: Infinity, duration: 0.8, delay: i * 0.15 }}
                  className="w-1 h-3 bg-cyan rounded-full origin-bottom"
                />
              ))}
            </div>
            <p className="font-mono text-[9px] tracking-widest text-cyan">ANALYSING {filename}</p>

            {/* Agent progress */}
            <div className="flex justify-center gap-2 mt-3">
              {AGENTS.map(a => (
                <span key={a} className={`font-mono text-[8px] tracking-wider ${agents.includes(a) ? 'text-green' : 'text-muted'}`}>
                  {a.slice(0,4).toUpperCase()}
                </span>
              ))}
            </div>
          </div>
        ) : (
          <div>
            <div className="w-10 h-10 rounded-lg border border-b2 flex items-center justify-center mx-auto mb-3">
              <span className="text-lg">📄</span>
            </div>
            <p className="font-mono text-[10px] tracking-widest text-muted mb-1">
              DROP PDF HERE
            </p>
            <p className="text-xs text-muted/60">Contract, invoice, agreement — any business document</p>
          </div>
        )}
      </motion.div>

      {/* Error */}
      <AnimatePresence>
        {error && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            className="rounded-lg border border-red/30 bg-red/5 px-4 py-3"
          >
            <p className="font-mono text-[9px] text-red tracking-widest">✗ {error}</p>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Results */}
      <AnimatePresence>
        {result && (
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            className="space-y-3"
          >
            {/* Summary */}
            <div className="rounded-xl border border-b1 bg-s1/80 overflow-hidden">
              <div className="px-4 py-3 border-b border-b1 flex items-center justify-between">
                <p className="font-mono text-[9px] tracking-widest text-muted">DOCUMENT ANALYSIS</p>
                <span className="font-mono text-[9px] text-cyan">{filename}</span>
              </div>
              <div className="p-4">
                <p className="text-sm text-muted2 leading-relaxed">{result.research_summary}</p>
              </div>
            </div>

            {/* Extracted fields */}
            {Object.keys(fields).length > 0 && (
              <div className="rounded-xl border border-b1 bg-s1/80 overflow-hidden">
                <div className="px-4 py-3 border-b border-b1">
                  <p className="font-mono text-[9px] tracking-widest text-muted">EXTRACTED FIELDS</p>
                </div>
                <div className="p-4 grid grid-cols-2 gap-3">
                  {Object.entries(fields).map(([key, val]) => val && (
                    <div key={key}>
                      <p className="font-mono text-[8px] tracking-widest text-muted mb-1">
                        {key.replace(/_/g, ' ').toUpperCase()}
                      </p>
                      <p className="text-xs text-text">{Array.isArray(val) ? val.join(', ') : val}</p>
                    </div>
                  ))}
                </div>
                {parties.length > 0 && (
                  <div className="px-4 pb-4">
                    <p className="font-mono text-[8px] tracking-widest text-muted mb-2">PARTIES</p>
                    <div className="flex flex-wrap gap-1">
                      {parties.map((p, i) => (
                        <span key={i} className="font-mono text-[9px] px-2 py-0.5 rounded border border-purple/30 bg-purple/5 text-purple">{p}</span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Unusual clauses — the money moment */}
            {unusual.length > 0 && (
              <motion.div
                initial={{ opacity: 0, scale: 0.98 }}
                animate={{ opacity: 1, scale: 1 }}
                transition={{ delay: 0.2 }}
                className="rounded-xl border border-amber/30 bg-amber/5 overflow-hidden"
              >
                <div className="px-4 py-3 border-b border-amber/20 flex items-center gap-2">
                  <div className="w-1.5 h-1.5 rounded-full bg-amber animate-pulse" />
                  <p className="font-mono text-[9px] tracking-widest text-amber">UNUSUAL CLAUSES DETECTED</p>
                </div>
                <div className="p-4 space-y-2">
                  {unusual.map((clause, i) => (
                    <div key={i} className="flex gap-2">
                      <span className="font-mono text-[9px] text-amber shrink-0 mt-0.5">⚠</span>
                      <p className="text-xs text-amber/80 leading-relaxed">{clause}</p>
                    </div>
                  ))}
                </div>
              </motion.div>
            )}

            {/* Risk flags */}
            {risks.length > 0 && (
              <div className="rounded-xl border border-red/30 bg-red/5 overflow-hidden">
                <div className="px-4 py-3 border-b border-red/20 flex items-center gap-2">
                  <div className="w-1.5 h-1.5 rounded-full bg-red animate-pulse" />
                  <p className="font-mono text-[9px] tracking-widest text-red">RISK FLAGS</p>
                </div>
                <div className="p-4 space-y-2">
                  {risks.map((risk, i) => (
                    <div key={i} className="flex gap-2">
                      <span className="font-mono text-[9px] text-red shrink-0 mt-0.5">✗</span>
                      <p className="text-xs text-red/80 leading-relaxed">{risk}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Draft response */}
            {result.draft_response && (
              <div className="rounded-xl border border-b1 bg-s1/80 overflow-hidden">
                <div className="px-4 py-3 border-b border-b1">
                  <p className="font-mono text-[9px] tracking-widest text-muted">SUGGESTED RESPONSE</p>
                </div>
                <div className="p-4">
                  <p className="text-xs text-muted2 leading-relaxed">{result.draft_response}</p>
                </div>
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
