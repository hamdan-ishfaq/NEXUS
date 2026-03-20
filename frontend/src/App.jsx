import { useAuth, AuthProvider } from './lib/AuthContext'
import Dashboard from './pages/Dashboard'
import AuthPage from './pages/AuthPage'
import ParticleField from './components/ParticleField'

function AppInner() {
  const { user, loading } = useAuth()

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="flex gap-1">
          {[0,1,2].map(i => (
            <div
              key={i}
              className="w-1 h-4 bg-cyan/40 rounded-full animate-pulse"
              style={{ animationDelay: `${i * 0.15}s` }}
            />
          ))}
        </div>
      </div>
    )
  }

  return user ? <Dashboard /> : <AuthPage />
}

export default function App() {
  return (
    <AuthProvider>
      <div className="noise min-h-screen bg-bg relative overflow-x-hidden">
        <ParticleField />
        <div className="relative z-10">
          <AppInner />
        </div>
      </div>
    </AuthProvider>
  )
}
