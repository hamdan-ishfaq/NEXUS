// Hash routing: "#/review/<id>" is page "review" with argument "<id>". No server setup needed.
import { useSyncExternalStore } from 'react'

const subscribe = callback => {
  window.addEventListener('hashchange', callback)
  return () => window.removeEventListener('hashchange', callback)
}

export function useRoute() {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash)
  const [page = '', arg = ''] = hash.replace(/^#\/?/, '').split('/')
  return { page, arg }
}

export function go(page, arg) {
  window.location.hash = `/${page}${arg ? `/${arg}` : ''}`
}
