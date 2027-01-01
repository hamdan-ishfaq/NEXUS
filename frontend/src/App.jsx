import AuthPage from './pages/AuthPage'
import Dashboard from './pages/Dashboard'
import ShareView from './pages/ShareView'
import StartPage from './pages/start/StartPage'
import { Wallpaper } from './components/ui'
import { AuthProvider, useAuth } from './lib/AuthContext'
import { useRoute } from './lib/router'

function Screen() {
  const { user, loading } = useAuth()
  const { page } = useRoute()
  if (window.location.pathname.startsWith('/share/')) return <ShareView />
  if (loading) return <p role="status" className="p-6">Loading...</p>
  if (user) return <Dashboard />
  if (page === 'signin') return <AuthPage key="login" mode="login" />
  if (page === 'signup') return <AuthPage key="register" mode="register" />
  return <StartPage />
}

export default function App() {
  return (
    <AuthProvider>
      <Wallpaper />
      <Screen />
    </AuthProvider>
  )
}
