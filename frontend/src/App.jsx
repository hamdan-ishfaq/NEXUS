import { useState } from 'react'
import Dashboard from './pages/Dashboard'
import ShareView from './pages/ShareView'
import ParticleField from './components/ParticleField'

export default function App() {
  const isShare = window.location.pathname.startsWith('/share/')

  if (isShare) {
    return (
      <div className="noise min-h-screen bg-bg relative overflow-x-hidden">
        <ParticleField />
        <div className="relative z-10">
          <ShareView />
        </div>
      </div>
    )
  }

  return (
    <div className="noise min-h-screen bg-bg relative overflow-x-hidden">
      <ParticleField />
      <div className="relative z-10">
        <Dashboard />
      </div>
    </div>
  )
}
