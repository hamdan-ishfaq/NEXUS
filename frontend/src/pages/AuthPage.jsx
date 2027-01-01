import { useState } from 'react'
import { useAuth } from '../lib/AuthContext'
import { go } from '../lib/router'
import { ThemeButton } from '../components/ui'

const slugify = value => value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

export default function AuthPage({ mode }) {
  const { login, register } = useAuth()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [bizName, setBizName] = useState('')
  const [bizSlug, setBizSlug] = useState('')
  const signup = mode === 'register'
  const ready = email && password && (!signup || (bizName.trim() && bizSlug))

  const submit = async event => {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      if (signup) await register(email, password, bizName.trim(), bizSlug)
      else await login(email, password)
      go('review')
    } catch (e) {
      setError(typeof e.message === 'string' && e.message !== '[object Object]' ? e.message : 'Check what you typed and try again.')
      setBusy(false)
    }
  }

  return (
    <div className="max-w-md mx-auto px-4 pb-12">
      <header className="flex items-center justify-between py-2">
        <a className="brand" href="#/">NEXUS</a>
        <ThemeButton />
      </header>
      <main className="mt-8">
        <h1>{signup ? 'Create a workspace' : 'Sign in'}</h1>
        <p className="mt-2">NEXUS drafts replies to customer messages from your documents, and a person decides.</p>
        <form className="panel mt-6 space-y-4" onSubmit={submit}>
          <div>
            <label className="label" htmlFor="email">Email</label>
            <input id="email" type="email" autoComplete="email" className="field" value={email} onChange={e => { setEmail(e.target.value); setError('') }} required />
          </div>
          <div>
            <label className="label" htmlFor="password">Password</label>
            <input id="password" type="password" autoComplete={signup ? 'new-password' : 'current-password'} className="field" value={password} onChange={e => { setPassword(e.target.value); setError('') }} required />
          </div>
          {signup && (
            <>
              <div>
                <label className="label" htmlFor="biz">Business name</label>
                <input id="biz" className="field" value={bizName} onChange={e => { setBizName(e.target.value); setBizSlug(slugify(e.target.value)) }} required />
              </div>
              <div>
                <label className="label" htmlFor="slug">Short name</label>
                <input id="slug" className="field" aria-describedby="slug-hint" value={bizSlug} onChange={e => setBizSlug(slugify(e.target.value) + (e.target.value.endsWith('-') ? '-' : ''))} required />
                <p id="slug-hint" className="small soft">Filled in from the business name. It must be unique.</p>
              </div>
            </>
          )}
          {error && <p role="alert" className="problem">{error}</p>}
          <button type="submit" className="btn btn-primary w-full" disabled={busy || !ready}>
            {busy ? 'One moment...' : signup ? 'Create workspace' : 'Sign in'}
          </button>
        </form>
        <p className="mt-3">
          <a className="text-link" href={signup ? '#/signin' : '#/signup'} onClick={() => setError('')}>
            {signup ? 'I already have an account' : 'Create a new workspace'}
          </a>
        </p>
      </main>
    </div>
  )
}
