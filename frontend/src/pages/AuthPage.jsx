import { useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { useAuth } from '../lib/AuthContext'

export default function AuthPage() {
  const { login, register } = useAuth()
  const [mode, setMode]       = useState('login')   // 'login' | 'register'
  const [loading, setLoading] = useState(false)
  const [error, setError]     = useState('')

  // Login fields
  const [email, setEmail]     = useState('')
  const [password, setPassword] = useState('')

  // Register extra fields
  const [bizName, setBizName] = useState('')
  const [bizSlug, setBizSlug] = useState('')

  const handleSubmit = async () => {
    setError('')
    setLoading(true)
    try {
      if (mode === 'login') {
        await login(email, password)
      } else {
        await register(email, password, bizName, bizSlug)
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter') handleSubmit()
  }

  // Auto-generate slug from business name
  const handleBizName = (val) => {
    setBizName(val)
    setBizSlug(val.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''))
  }

  return (
    <div className="min-h-screen flex items-center justify-center px-6">
      <motion.div
        initial={{ opacity: 0, y: 24 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
        className="w-full max-w-sm"
      >
        {/* Logo */}
        <div className="text-center mb-10">
          <h1 className="font-serif text-4xl font-semibold tracking-tight mb-2">
            NEX<span className="text-cyan">US</span>
          </h1>
          <p className="font-mono text-[9px] tracking-[0.25em] text-muted uppercase">
            Autonomous Inbound Processing
          </p>
        </div>

        {/* Card */}
        <div className="rounded-2xl border border-b1 bg-s1/80 backdrop-blur-sm overflow-hidden">
          {/* Tab switcher */}
          <div className="flex border-b border-b1">
            {['login', 'register'].map(m => (
              <button
                key={m}
                onClick={() => { setMode(m); setError('') }}
                className={`flex-1 py-3.5 font-mono text-[9px] tracking-widest uppercase transition-all duration-200 ${
                  mode === m
                    ? 'text-cyan border-b-2 border-cyan bg-cyan/5'
                    : 'text-muted hover:text-muted2'
                }`}
              >
                {m}
              </button>
            ))}
          </div>

          <div className="p-6 space-y-4">
            {/* Email */}
            <div>
              <label className="font-mono text-[8px] tracking-widest text-muted block mb-1.5">
                EMAIL
              </label>
              <input
                type="email"
                value={email}
                onChange={e => setEmail(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="you@company.com"
                className="w-full bg-s2 border border-b1 rounded-lg px-3 py-2.5 text-sm text-text placeholder-muted focus:outline-none focus:border-cyan/40 transition-colors font-mono"
              />
            </div>

            {/* Password */}
            <div>
              <label className="font-mono text-[8px] tracking-widest text-muted block mb-1.5">
                PASSWORD
              </label>
              <input
                type="password"
                value={password}
                onChange={e => setPassword(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="••••••••"
                className="w-full bg-s2 border border-b1 rounded-lg px-3 py-2.5 text-sm text-text placeholder-muted focus:outline-none focus:border-cyan/40 transition-colors font-mono"
              />
            </div>

            {/* Register extra fields */}
            <AnimatePresence>
              {mode === 'register' && (
                <motion.div
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: 'auto' }}
                  exit={{ opacity: 0, height: 0 }}
                  className="space-y-4 overflow-hidden"
                >
                  <div>
                    <label className="font-mono text-[8px] tracking-widest text-muted block mb-1.5">
                      BUSINESS NAME
                    </label>
                    <input
                      type="text"
                      value={bizName}
                      onChange={e => handleBizName(e.target.value)}
                      onKeyDown={handleKeyDown}
                      placeholder="Acme Support Agency"
                      className="w-full bg-s2 border border-b1 rounded-lg px-3 py-2.5 text-sm text-text placeholder-muted focus:outline-none focus:border-cyan/40 transition-colors font-mono"
                    />
                  </div>
                  <div>
                    <label className="font-mono text-[8px] tracking-widest text-muted block mb-1.5">
                      SLUG
                    </label>
                    <input
                      type="text"
                      value={bizSlug}
                      onChange={e => setBizSlug(e.target.value)}
                      onKeyDown={handleKeyDown}
                      placeholder="acme-support"
                      className="w-full bg-s2 border border-b1 rounded-lg px-3 py-2.5 text-sm text-text placeholder-muted focus:outline-none focus:border-cyan/40 transition-colors font-mono"
                    />
                    <p className="font-mono text-[8px] text-muted mt-1">
                      nexus.ai/{bizSlug || 'your-slug'}
                    </p>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>

            {/* Error */}
            <AnimatePresence>
              {error && (
                <motion.p
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className="font-mono text-[9px] text-red tracking-wide"
                >
                  ✗ {error}
                </motion.p>
              )}
            </AnimatePresence>

            {/* Submit */}
            <button
              onClick={handleSubmit}
              disabled={loading || !email || !password}
              className="w-full py-3 rounded-lg border border-cyan/30 bg-cyan/5 text-cyan font-mono text-[10px] tracking-widest hover:bg-cyan/10 hover:border-cyan/50 disabled:opacity-30 disabled:cursor-not-allowed transition-all duration-200 relative overflow-hidden group mt-2"
            >
              <span className="relative z-10">
                {loading
                  ? 'AUTHENTICATING...'
                  : mode === 'login' ? 'SIGN IN  →' : 'CREATE ACCOUNT  →'}
              </span>
              <div className="absolute inset-0 bg-gradient-to-r from-cyan/0 via-cyan/5 to-cyan/0 translate-x-[-100%] group-hover:translate-x-[100%] transition-transform duration-700" />
            </button>
          </div>
        </div>

        {/* Demo credentials hint */}
        <p className="text-center font-mono text-[8px] text-muted mt-4">
          Demo: demo@nexus.ai / nexus123
        </p>
      </motion.div>
    </div>
  )
}
