import { createContext, useContext, useState, useEffect } from 'react'
import { LOGOUT_EVENT, clearSession } from './api'

const AuthContext = createContext(null)

const API = ''

export function AuthProvider({ children }) {
  const [user, setUser]   = useState(null)
  const [loading, setLoading] = useState(true)

  // On mount — restore session from localStorage
  useEffect(() => {
    const token      = localStorage.getItem('nexus_token')
    const stored     = localStorage.getItem('nexus_user')
    if (token && stored) {
      try {
        setUser(JSON.parse(stored))
      } catch {}
    }
    setLoading(false)
  }, [])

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

  const logout = () => {
    clearSession()
    setUser(null)
  }

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)
