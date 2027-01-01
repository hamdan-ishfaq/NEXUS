import { STEPS } from '../../lib/explain'

export default function Progress({ done = [], active, running, finished }) {
  return (
    <ol className="steps" aria-label="Progress" data-tour="progress">
      {STEPS.map(([key, name]) => {
        const state = done.includes(key) ? 'done' : running && active === key ? 'active' : 'waiting'
        const skipped = finished && state === 'waiting'
        return (
          <li key={key} data-state={state}>
            {name}<span className="sr-only">: {state === 'done' ? 'done' : state === 'active' ? 'running' : skipped ? 'not needed' : 'not run'}</span>
            {skipped && <span aria-hidden="true" className="small soft"> (not needed)</span>}
          </li>
        )
      })}
    </ol>
  )
}
