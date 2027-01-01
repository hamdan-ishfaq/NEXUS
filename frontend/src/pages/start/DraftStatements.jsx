import { PASSAGES } from '../../lib/sampleData'

// Each sentence of the draft with the document it came from. Press one to light it up.
export default function DraftStatements({ sentences, lit, onLight }) {
  return (
    <div className="enter">
      <p><strong>Draft reply.</strong> <span className="small soft">Press a sentence to see where it came from.</span></p>
      {sentences.map((s, i) => (
        <button key={i} type="button" className="statement" aria-pressed={Boolean(s.source) && lit === s.source} onClick={() => onLight(s.source)}>
          {s.text} <span className={`pill ${s.source || s.courtesy ? '' : 'pill-fault'}`}>
            {s.source ? PASSAGES[s.source].source : s.courtesy ? 'courtesy' : 'no source'}
          </span>
        </button>
      ))}
    </div>
  )
}
