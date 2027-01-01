import { useEffect, useRef, useState } from 'react'
import DraftStatements from './DraftStatements'
import Outcome from './Outcome'
import { categoryName, STEPS } from '../../lib/explain'
import { routeItem } from '../../lib/routing'
import { PASSAGES, SAMPLES } from '../../lib/sampleData'

const STEP_MS = 550
const still = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

// A message going through the real steps. The answers are stored; the decision is not.
export default function Demo() {
  // Opens on a finished example; picking a message replays the steps.
  const [id, setId] = useState(SAMPLES[0].id)
  const [reached, setReached] = useState(STEPS.length)
  const [lit, setLit] = useState(null)
  const [auto, setAuto] = useState(false)
  const timer = useRef(null)
  const sample = SAMPLES.find(s => s.id === id)
  useEffect(() => () => clearInterval(timer.current), [])

  const pick = next => {
    clearInterval(timer.current)
    setId(next)
    setLit(null)
    if (still()) {
      setReached(STEPS.length)
      return
    }
    setReached(0)
    let n = 0
    timer.current = setInterval(() => {
      n += 1
      setReached(n)
      if (n >= STEPS.length) clearInterval(timer.current)
    }, STEP_MS)
  }

  const [route, reason] = sample ? routeItem(sample, auto) : []
  const claims = sample?.sentences.filter(s => !s.courtesy)
  const backed = claims?.filter(s => s.source).length

  return (
    <section className="panel space-y-4" aria-labelledby="demo-title">
      <div>
        <h2 id="demo-title">Try it: pick a customer message and watch</h2>
        <p className="soft small">An invented shop with three documents. The answers are stored samples, no model runs on this page. The decision is worked out here, by the same rules the app uses.</p>
      </div>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Sample messages">
        {SAMPLES.map(s => (
          <button key={s.id} type="button" className={`btn ${s.id === id ? 'btn-primary' : 'btn-secondary'}`} aria-pressed={s.id === id} onClick={() => pick(s.id)}>
            {s.title}
          </button>
        ))}
      </div>

      {sample && (
        <div key={sample.id} className="space-y-4">
          <blockquote className="good m-0 text-lg">{sample.message}</blockquote>
          <ol className="steps" aria-label="Progress">
            {STEPS.map(([key, name], i) => (
              <li key={key} data-state={i < reached ? 'done' : i === reached ? 'active' : 'waiting'}>{name}</li>
            ))}
          </ol>
          <div aria-live="polite" className="space-y-4">
            {reached >= 1 && <p className="enter"><strong>Sorted:</strong> {categoryName(sample.category).toLowerCase()}, urgency: {sample.urgency.toLowerCase()}.</p>}
            {reached >= 2 && (
              <div className="enter">
                <p><strong>Looked up:</strong> {sample.passages.length
                  ? `found ${sample.passages.length === 1 ? 'one passage' : `${sample.passages.length} passages`}.`
                  : 'no document says anything about this.'}</p>
                {sample.passages.map(key => (
                  <div key={key} className="source" data-on={lit === key}>
                    <h3>{PASSAGES[key].source}</h3>
                    <p className="small">{PASSAGES[key].text}</p>
                  </div>
                ))}
              </div>
            )}
            {reached >= 3 && sample.lookup && <p className="enter"><strong>Asked the shop&apos;s order system:</strong> {sample.lookup}</p>}
            {reached >= 4 && <DraftStatements sentences={sample.sentences} lit={lit} onLight={setLit} />}
            {reached >= 5 && (
              <p className={`enter ${backed ? '' : 'problem'}`}>
                <strong>Checked:</strong> {Math.round(sample.quality_score * 100)} out of 100, {backed} of {claims.length} {claims.length === 1 ? 'statement comes' : 'statements come'} from a document.
                {sample.critique && ` ${sample.critique}`}
              </p>
            )}
            {reached >= 6 && <Outcome sample={sample} route={route} reason={reason} />}
          </div>
          <div className="flex items-center gap-3">
            <button type="button" role="switch" aria-checked={auto} aria-labelledby="auto-switch" className="switch" onClick={() => setAuto(!auto)} />
            <p id="auto-switch" className="small">Allow replies without a person (off in a new installation)</p>
          </div>
        </div>
      )}
    </section>
  )
}
