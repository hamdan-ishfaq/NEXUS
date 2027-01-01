// The draft. Where the writer cited a passage as "(KB-2)", show a numbered button for it.
export default function DraftText({ text, passages, onCite }) {
  const parts = text.split(/\(?\bKB-(\d+)\b\)?/)
  if (parts.length === 1) return <p className="pre">{text}</p>
  return (
    <p className="pre">
      {parts.map((part, i) => {
        if (i % 2 === 0) return part
        const n = Number(part)
        if (!passages[n - 1]) return `(KB-${n})`
        return (
          <button key={i} type="button" className="cite" onClick={() => onCite(n)} aria-label={`Show source ${n}: ${passages[n - 1].source}`}>
            {n}
          </button>
        )
      })}
    </p>
  )
}
