// The passages of the business's own documents that the draft writer was given.
export default function Sources({ passages, active, running, idPrefix, children }) {
  return (
    <section className="panel a-sources" aria-labelledby={`${idPrefix}-sources`}>
      <h2 id={`${idPrefix}-sources`}>From your documents</h2>
      {passages.length === 0 ? (
        <p className="soft mt-2">
          {running
            ? 'Passages appear here when the look-up is done.'
            : 'Nothing matching was found. Check the draft carefully, and add a document that answers this kind of message.'}
        </p>
      ) : (
        <>
          <p className="small soft">The writer was given these passages. Check the draft against them.</p>
          <ol className="rows mt-2">
            {passages.map((passage, i) => (
              <li key={i}>
                <div className="source" data-on={active === i + 1} id={`${idPrefix}-source-${i + 1}`}>
                  <h3>{i + 1}. {passage.source}</h3>
                  <p className="small pre">{passage.text}</p>
                </div>
              </li>
            ))}
          </ol>
        </>
      )}
      {children}
    </section>
  )
}
