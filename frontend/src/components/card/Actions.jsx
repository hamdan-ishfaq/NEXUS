// What the agents proposed to do. Nothing runs until a person ticks it and approves.
const words = name => name.replaceAll('_', ' ')
const sentence = name => words(name).replace(/^./, letter => letter.toUpperCase())

const STATE = {
  declined: ['Not done, you did not approve it.'],
  approved: ['Approved, waiting to run.'],
  running: ['Running now.'],
  done: ['Done.'],
  failed: ['Not done.', [['run', 'Try again']]],
  unclear: ['Unclear whether it was done.', [['mark_done', 'It was done'], ['run', 'Run it again (may happen twice)']]],
}

export default function Actions({ actions, deciding, ticked, busy, onTick, onResolve }) {
  if (!actions.length) return null
  return (
    <fieldset className="space-y-2" style={{ border: 0, margin: 0, padding: 0 }} data-tour="actions">
      <legend className="label">{deciding ? 'Also proposed. Tick what should be done:' : 'Proposed actions'}</legend>
      {actions.map(action => {
        const details = Object.entries(action.arguments).map(([key, value]) => `${words(key)}: ${value}`).join(', ')
        const [text, choices] = STATE[action.status] || []
        const problem = action.status === 'failed' || action.status === 'unclear'
        const label = (
          <span className="min-w-0">
            <span className="font-semibold block">{sentence(action.tool)}</span>
            <span className="small block">{details}</span>
            <span className="small soft block">In {action.server}</span>
          </span>
        )
        return deciding ? (
          <label key={action.id} className="flex gap-3 items-start py-2 cursor-pointer" style={{ minHeight: '2.75rem' }}>
            <input type="checkbox" className="mt-1 size-5 flex-none" checked={ticked.includes(action.id)} disabled={busy} onChange={() => onTick(action.id)} />
            {label}
          </label>
        ) : (
          <div key={action.id} className={problem ? 'problem' : 'good'}>
            {label}
            <p role="status" className="mt-1">{text} {action.result}</p>
            {choices && onResolve && (
              <div className="flex flex-wrap gap-2 mt-2">
                {choices.map(([decision, name]) => (
                  <button key={decision} type="button" className="btn btn-secondary" disabled={busy} onClick={() => onResolve(action.id, decision)}>{name}</button>
                ))}
              </div>
            )}
          </div>
        )
      })}
    </fieldset>
  )
}
