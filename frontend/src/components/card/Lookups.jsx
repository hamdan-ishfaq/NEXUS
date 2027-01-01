// What the agents looked up in the business's own systems, shown like the document passages.
const words = name => name.replaceAll('_', ' ')
const sentence = name => words(name).replace(/^./, letter => letter.toUpperCase())

export default function Lookups({ calls, idPrefix }) {
  if (!calls.length) return null
  return (
    <section className="mt-4" aria-labelledby={`${idPrefix}-lookups`}>
      <h2 id={`${idPrefix}-lookups`}>Looked up</h2>
      <p className="small soft">An agent asked your systems for these facts.</p>
      <ul className="rows mt-2">
        {calls.map((call, i) => (
          <li key={i} className="source">
            <h3>{sentence(call.tool)}</h3>
            <p className="small mono soft">{Object.entries(call.args).map(([key, value]) => `${words(key)}: ${value}`).join(', ')}</p>
            {call.sources?.length ? (
              <ul>
                {call.sources.map((passage, j) => (
                  <li key={j} className="mt-2">
                    <h4 className="small">{[passage.source, passage.location].filter(Boolean).join(', ')}</h4>
                    <p className="small pre">{passage.text}</p>
                  </li>
                ))}
              </ul>
            ) : <p className="small pre">{call.result}</p>}
          </li>
        ))}
      </ul>
    </section>
  )
}
