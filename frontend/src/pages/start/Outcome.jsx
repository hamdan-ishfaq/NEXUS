import { useState } from 'react'
import { explainReason } from '../../lib/explain'

// The decision, the person's choice and what happens after it.
export default function Outcome({ sample, route, reason }) {
  const draft = sample.sentences.map(s => s.text).join(' ')
  const [choice, setChoice] = useState(null) // null | 'editing' | 'approved' | 'edited' | 'rejected'
  const [text, setText] = useState(draft)
  const action = sample.proposed_actions?.[0]
  const [ticked, setTicked] = useState(false)
  const details = (
    <details className="small">
      <summary className="text-link">Technical details</summary>
      <p className="mono">route: {route}<br />reason: {reason}<br />quality score: {sample.quality_score}, category: {sample.category}</p>
    </details>
  )

  if (route === 'auto') {
    return (
      <div className="enter space-y-1">
        <h3>Decided: send it without a person</h3>
        <p>{explainReason(reason)}</p>
        <p className="good">In a real workspace the reply is now queued for e-mail. Nothing is sent from this page.</p>
        {details}
      </div>
    )
  }

  return (
    <div className="enter space-y-2">
      <h3>Decided: ask a person. That is you.</h3>
      <p>{explainReason(reason, { sources: sample.passages.length })}</p>
      {action && (choice === null || choice === 'editing') && (
        <label className="flex gap-3 items-center cursor-pointer" style={{ minHeight: '2.75rem' }}>
          <input type="checkbox" className="size-5 flex-none" checked={ticked} onChange={() => setTicked(!ticked)} />
          <span><strong>{action.label}</strong> <span className="small soft">in the shop&apos;s order system</span></span>
        </label>
      )}
      {choice === null && (
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="btn btn-primary" onClick={() => setChoice('approved')}>Approve</button>
          <button type="button" className="btn btn-secondary" onClick={() => setChoice('editing')}>Edit</button>
          <button type="button" className="text-link btn-danger ml-2" onClick={() => setChoice('rejected')}>Reject</button>
        </div>
      )}
      {choice === 'editing' && (
        <div className="space-y-2">
          <label className="label" htmlFor="demo-edit">Your reply</label>
          <textarea id="demo-edit" className="field" rows={4} value={text} onChange={e => setText(e.target.value)} autoFocus />
          <button type="button" className="btn btn-primary" disabled={!text.trim()} onClick={() => setChoice('edited')}>Save and approve</button>
        </div>
      )}
      {(choice === 'approved' || choice === 'edited') && (
        <div role="status" className="good">
          <p><strong>{choice === 'edited' ? 'Your wording is approved.' : 'Approved.'}</strong> Your name and the time are recorded.</p>
          <p className="pre small">{choice === 'edited' ? text : draft}</p>
          {action && <p>{ticked ? `${action.label}: done, once. (Invented shop, no money moves.)` : `${action.label}: not done, you did not tick it.`}</p>}
          <p className="small">E-mail sending is off in a new installation, so the reply is held until someone switches it on and presses "Send now".</p>
        </div>
      )}
      {choice === 'rejected' && (
        <p role="status" className="good"><strong>Rejected.</strong> Nothing is sent. The message stays in the history so you can answer it yourself.</p>
      )}
      {choice && choice !== 'editing' && <button type="button" className="text-link" onClick={() => { setChoice(null); setText(draft) }}>Undo and choose again</button>}
      {details}
    </div>
  )
}
