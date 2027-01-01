import { useEffect, useState } from 'react'
import Demo from './Demo'
import { useAuth } from '../../lib/AuthContext'
import { ThemeButton } from '../../components/ui'

function TryIt() {
  const { openDemo } = useAuth()
  const [demo, setDemo] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let current = true
    fetch('/auth/demo')
      .then(res => (res.ok ? res.json() : { enabled: false }))
      .then(data => { if (current) setDemo(data.enabled === true) })
      .catch(() => {})
    return () => { current = false }
  }, [])

  const open = async () => {
    setBusy(true)
    setError('')
    try {
      await openDemo()
    } catch (err) {
      setError(`Could not open the demo. ${err.message}`)
      setBusy(false)
    }
  }

  if (!demo) {
    return (
      <>
        <p className="mt-6"><a className="btn btn-primary" href="#/signup">Try it in the app</a></p>
        <p className="small mt-2">Create a free workspace, then load sample data with one click.</p>
      </>
    )
  }
  return (
    <>
      <p className="mt-6 flex flex-wrap items-center gap-4">
        <button type="button" className="btn btn-primary" onClick={open} disabled={busy}>{busy ? 'Opening the demo...' : 'Open the demo'}</button>
        <a className="text-link" href="#/signup">Create a workspace</a>
      </p>
      <p className="small mt-2">No account needed. You get your own demo shop. It sends no e-mail and is deleted after a day, so don't enter real customer data.</p>
      {error && <p role="alert" className="problem mt-2">{error}</p>}
    </>
  )
}

export default function StartPage() {
  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 pb-16">
      <header className="flex items-center justify-between py-2">
        <span className="brand">NEXUS</span>
        <span className="flex items-center gap-3">
          <a className="text-link" href="#/signin">Sign in</a>
          <ThemeButton />
        </span>
      </header>
      <main className="grid gap-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] items-start mt-4">
        <div className="lg:sticky lg:top-8">
          <h1>Customers write in all day, and someone has to answer each one correctly.</h1>
          <p className="mt-4 text-lg">NEXUS reads each message, looks things up in your documents and systems, and drafts the reply. It asks a person before a reply goes out or a refund is made.</p>
          <TryIt />
        </div>
        <Demo />
      </main>
    </div>
  )
}
