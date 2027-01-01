import { useTheme } from '../lib/useTheme'

export function Wallpaper() {
  return (
    <svg className="wallpaper" viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <rect className="wall-1" x="-160" y="250" width="620" height="620" rx="120" />
      <rect className="wall-2" x="930" y="-250" width="760" height="760" rx="148" />
      <rect className="wall-3" x="560" y="560" width="560" height="560" rx="108" />
      <rect className="wall-4" x="1230" y="610" width="300" height="300" rx="58" />
    </svg>
  )
}

export function ThemeButton() {
  const [dark, toggle] = useTheme()
  return (
    <button type="button" className="icon-btn" onClick={toggle} aria-label={dark ? 'Use light theme' : 'Use dark theme'}>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
        {dark
          ? <><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.500 17.500L19 19M19 5l-1.500 1.500M6.500 17.500L5 19" /></>
          : <path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z" />}
      </svg>
    </button>
  )
}

export function PageHead({ title, children, compact }) {
  return (
    <header className={compact ? 'my-3 flex flex-wrap items-baseline gap-x-4' : 'my-6 sm:my-8 max-w-2xl'}>
      <h1 tabIndex={-1}>{title}</h1>
      <p className={compact ? '' : 'mt-2 text-lg'}>{children}</p>
    </header>
  )
}

export function Loading({ what }) {
  return (
    <div role="status" className="space-y-3">
      <span className="sr-only">Loading {what}</span>
      <div className="skeleton" /><div className="skeleton" />
    </div>
  )
}

export function ErrorState({ children, onRetry }) {
  return (
    <div role="alert" className="problem">
      <p>{children}</p>
      {onRetry && <button type="button" className="text-link" onClick={onRetry}>Try again</button>}
    </div>
  )
}
