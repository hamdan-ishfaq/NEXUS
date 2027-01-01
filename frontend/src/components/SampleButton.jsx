import { useState } from 'react'
import { loadSamples } from '../lib/loadSamples'

export default function SampleButton({ businessId, onLoaded }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const load = async () => {
    setBusy(true)
    setError('')
    try {
      await loadSamples(businessId)
      await onLoaded?.()
    } catch (err) {
      setError(`Could not load the sample data. ${err.message}`)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div>
      <button type="button" className="btn btn-secondary" onClick={load} disabled={busy}>
        {busy ? 'Loading sample data...' : 'Load sample data'}
      </button>
      <p className="small soft mt-1">Adds two invented documents and three invented customer messages. They go through the same steps as real ones.</p>
      {error && <p role="alert" className="problem mt-2">{error}</p>}
    </div>
  )
}
