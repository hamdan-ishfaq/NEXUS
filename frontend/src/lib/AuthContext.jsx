import { createContext, useContext, useState, useEffect } from 'react'
import { LOGOUT_EVENT, clearSession } from './api'
import { loadSamples } from './loadSamples'
import { skipTourSteps } from './useTour'

const AuthContext = createContext(null)

const API = ''

function storedUser() {
  if (!localStorage.getItem('nexus_token')) return null
  try {
    return JSON.parse(localStorage.getItem('nexus_user'))
  } catch {
    return null
  }
}

export function AuthProvider({ children }) {
  // Restore the session from localStorage before the first render.
  const [user, setUser] = useState(storedUser)
  const loading = false

  // apiFetch sends this when the server rejects the token (401)
  useEffect(() => {
    const signOut = () => setUser(null)
    window.addEventListener(LOGOUT_EVENT, signOut)
    return () => window.removeEventListener(LOGOUT_EVENT, signOut)
  }, [])

  const login = async (email, password) => {
    const res = await fetch(`${API}/auth/login`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ email, password }),
    })
    if (!res.ok) {
      const err = await res.json()
      throw new Error(err.detail || 'Login failed')
    }
    const data = await res.json()
    localStorage.setItem('nexus_token', data.access_token)
    localStorage.setItem('nexus_user',  JSON.stringify(data))
    setUser(data)
    return data
  }

  const register = async (email, password, businessName, businessSlug) => {
    const res = await fetch(`${API}/auth/register`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({
        email,
        password,
        business_name: businessName,
        business_slug: businessSlug,
      }),
    })
    if (!res.ok) {
      const err = await res.json()
      throw new Error(err.detail || 'Registration failed')
    }
    const data = await res.json()
    localStorage.setItem('nexus_token', data.access_token)
    localStorage.setItem('nexus_user',  JSON.stringify(data))
    setUser(data)
    return data
  }

  // A throwaway workspace with one invented message already on its way.
  const openDemo = async () => {
    const res = await fetch(`${API}/auth/demo`, { method: 'POST' })
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'The demo could not be opened')
    const data = await res.json()
    localStorage.setItem('nexus_token', data.access_token)
    try {
      await loadSamples(data.business_id, 1)
    } catch (err) {
      clearSession()
      throw err
    }
    skipTourSteps(data.user_id, ['doc', 'message'])
    localStorage.setItem('nexus_user', JSON.stringify(data))
    window.location.hash = '/review'
    setUser(data)
  }

  const logout = () => {
    clearSession()
    setUser(null)
  }

  return (
    <AuthContext.Provider value={{ user, loading, login, register, openDemo, logout }}>
      {children}
    </AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)
