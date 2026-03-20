import { useState } from 'react'
import Dashboard from './pages/Dashboard'
import ParticleField from './components/ParticleField'

export default function App() {
  return (
    <div className="noise min-h-screen bg-bg relative overflow-x-hidden">
      <ParticleField />
      <div className="relative z-10">
        <Dashboard />
      </div>
    </div>
  )
}
