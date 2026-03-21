import Dashboard from './pages/Dashboard'
import AuthPage from './pages/AuthPage'
import ShareView from './pages/ShareView'
import ParticleField from './components/ParticleField'
import { AuthProvider, useAuth } from './lib/AuthContext'

function AppInner() {
  const { user, loading } = useAuth()
  const isShare = window.location.pathname.startsWith('/share/')

  if (isShare) {
    return (
      <div className="noise min-h-screen bg-bg relative overflow-x-hidden">
        <ParticleField />
        <div className="relative z-10"><ShareView /></div>
      </div>
    )
  }

  if (loading) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center">
        <p className="font-mono text-[9px] tracking-widest text-muted uppercase animate-pulse">
          Loading...
        </p>
      </div>
    )
  }

  return (
    <div className="noise min-h-screen bg-bg relative overflow-x-hidden">
      <ParticleField />
      <div className="relative z-10">
        {user ? <Dashboard /> : <AuthPage />}
      </div>
    </div>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <AppInner />
    </AuthProvider>
  )
}
