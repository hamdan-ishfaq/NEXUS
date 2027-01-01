import { useEffect } from 'react'
import { go } from '../lib/router'
import { TOUR } from '../lib/useTour'

export default function Tour({ tour, page }) {
  const { step, index, finished, complete, end } = tour
  const target = step && step.page === page ? step.target : null

  // Outline the real control. It can appear later (a list that is still loading).
  useEffect(() => {
    if (!target) return undefined
    let element = null
    const mark = () => {
      const found = document.querySelector(`[data-tour="${target}"]`)
      if (found === element) return
      element?.classList.remove('tour-target')
      element = found
      element?.classList.add('tour-target')
    }
    mark()
    const timer = setInterval(mark, 300)
    return () => {
      clearInterval(timer)
      element?.classList.remove('tour-target')
    }
  }, [target])

  if (!step && !finished) return null

  const show = () => {
    if (step.page !== page) go(step.page)
    setTimeout(() => {
      const element = document.querySelector(`[data-tour="${step.target}"]`)
      element?.scrollIntoView({ block: 'center' })
      ;(element?.matches('button') ? element : element?.querySelector('button, summary, [tabindex]'))?.focus()
    }, 100)
  }

  return (
    <aside className="tour-bar" aria-label="Guided tour">
      {finished ? (
        <div className="flex flex-wrap items-center gap-x-4">
          <p className="flex-1 min-w-48"><strong>That is the whole path.</strong> Restart it any time with "Tour".</p>
          <button type="button" className="btn btn-secondary" onClick={end}>Close</button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-x-4">
          <p className="flex-1 min-w-60" aria-live="polite">
            <span className="small soft block">Step {index + 1} of {TOUR.length}</span>
            <strong>{step.title}</strong> {step.page === page ? step.text : 'Press "Show me" to go there.'}
          </p>
          <div className="flex flex-wrap items-center gap-x-3">
            <button type="button" className="btn btn-secondary" onClick={show}>Show me</button>
            <button type="button" className="text-link" onClick={() => complete(step.id)}>Skip step</button>
            <button type="button" className="text-link" onClick={end}>End tour</button>
          </div>
        </div>
      )}
    </aside>
  )
}
