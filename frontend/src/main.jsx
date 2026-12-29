import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import axios from 'axios'
import './index.css'
import App from './App.jsx'

const apiAuthToken = (import.meta.env.VITE_API_AUTH_TOKEN || '').trim()
if (apiAuthToken) {
  axios.defaults.headers.common.Authorization = `Bearer ${apiAuthToken}`
  const origFetch = window.fetch.bind(window)
  window.fetch = (input, init = {}) => {
    const url = typeof input === 'string' ? input : (input?.url || '')
    const isApiCall = url.startsWith('/api/') || url.includes('/api/')
    if (!isApiCall) return origFetch(input, init)
    const headers = new Headers(init.headers || {})
    if (!headers.has('Authorization') && !headers.has('X-API-Key')) {
      headers.set('Authorization', `Bearer ${apiAuthToken}`)
    }
    return origFetch(input, { ...init, headers })
  }
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
