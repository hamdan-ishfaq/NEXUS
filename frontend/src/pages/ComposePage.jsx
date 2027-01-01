import { useState } from 'react'
import { PageHead } from '../components/ui'
import { ALL_MESSAGES } from '../lib/sampleData'

export default function ComposePage({ onSend }) {
  const [text, setText] = useState('')
  const [type, setType] = useState('email')
  const [sample, setSample] = useState(0)

  const send = event => {
    event?.preventDefault()
    if (text.trim()) onSend(text.trim(), type)
  }

  return (
    <>
      <PageHead title="New message">Paste what a customer wrote. NEXUS drafts a reply from your documents.</PageHead>
      <form className="panel max-w-2xl space-y-4" onSubmit={send}>
        <div>
          <span className="label" id="type-label">What is it?</span>
          <div className="choice" role="group" aria-labelledby="type-label">
            {[['email', 'E-mail'], ['ticket', 'Support ticket']].map(([key, name]) => (
              <button key={key} type="button" aria-pressed={type === key} onClick={() => setType(key)}>{name}</button>
            ))}
          </div>
        </div>
        <div>
          <label className="label" htmlFor="message">Message</label>
          <textarea
            id="message" className="field" rows={8} value={text}
            onChange={e => setText(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) send(e) }}
          />
          <p className="small soft">Ctrl+Enter also sends it in.</p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <button type="submit" className="btn btn-primary" disabled={!text.trim()} data-tour="send">Process message</button>
          <button type="button" className="text-link" onClick={() => { setText(ALL_MESSAGES[sample % ALL_MESSAGES.length]); setSample(sample + 1) }}>
            Use a sample message
          </button>
        </div>
      </form>
    </>
  )
}
