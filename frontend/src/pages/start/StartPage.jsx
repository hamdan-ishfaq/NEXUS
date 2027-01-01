import Demo from './Demo'
import { ThemeButton } from '../../components/ui'

export default function StartPage() {
  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 pb-16">
      <header className="flex items-center justify-between py-2">
        <span className="brand">NEXUS</span>
        <span className="flex items-center gap-3">
          <a className="text-link" href="#/signin">Sign in</a>
          <ThemeButton />
        </span>
      </header>
      <main className="grid gap-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] items-start mt-4">
        <div className="lg:sticky lg:top-8">
          <h1>Customers write in all day, and someone has to answer each one correctly.</h1>
          <p className="mt-4 text-lg">NEXUS reads each message, drafts a reply from your own documents, checks it, and asks a person before anything goes out.</p>
          <p className="mt-6"><a className="btn btn-primary" href="#/signup">Try it in the app</a></p>
          <p className="small mt-2">Create a free workspace, then load sample data with one click.</p>
        </div>
        <Demo />
      </main>
    </div>
  )
}
