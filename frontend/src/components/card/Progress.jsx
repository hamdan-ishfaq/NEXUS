import { STEPS } from '../../lib/explain'

export default function Progress({ done = [], active, running }) {
  return (
    <ol className="steps" aria-label="Progress" data-tour="progress">
      {STEPS.map(([key, name]) => {
        const state = done.includes(key) ? 'done' : running && active === key ? 'active' : 'waiting'
        return (
          <li key={key} data-state={state}>
            {name}<span className="sr-only">: {state === 'done' ? 'done' : state === 'active' ? 'running' : 'not run'}</span>
          </li>
        )
      })}
    </ol>
  )
}
