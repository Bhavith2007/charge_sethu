import { Link, useNavigate } from 'react-router-dom'
import { useApp } from '../store'

export const Logo = ({ dark }) => (
  <Link to="/" className="flex items-center gap-2" aria-label="Charge Sethu home">
    <svg viewBox="0 0 100 100" className="h-8 w-8"><rect width="100" height="100" rx="28" fill={dark ? '#FFB400' : '#1B1038'} /><path d="M56 12 30 56h18l-4 32 26-44H52z" fill={dark ? '#1B1038' : '#FFB400'} /></svg>
    <span className="font-display text-xl font-extrabold tracking-tight">Charge Sethu</span>
  </Link>
)

const PORTALS = { driver: ['Driver', '/drive'], host: ['Host', '/host'], admin: ['Admin', '/admin'] }

export default function Shell({ role, children, right }) {
  const app = useApp()
  const nav = useNavigate()
  return (
    <div className={`portal-${role} flex h-full flex-col`}>
      <header className="z-30 flex items-center justify-between gap-3 border-b border-line bg-white px-4 py-2.5">
        <div className="flex items-center gap-3">
          <Logo />
          <span className="rounded-full px-3 py-1 text-xs font-bold text-ink" style={{ background: 'var(--accent)' }}>{PORTALS[role][0]} portal</span>
        </div>
        <div className="flex items-center gap-3">
          {right}
          <span className="hidden text-xs text-ink/50 sm:inline" title="Which integrations are live on this server">
            {app.health?.gemini ? 'Gemini on' : 'Demo copilot'} · {app.health?.open_charge_map ? 'Open Charge Map on' : 'Network chargers only'}
          </span>
          <span className="hidden text-sm font-semibold sm:inline">{app.user?.name}</span>
          <button className="btn-ghost" onClick={() => { app.logout(); nav('/') }}>Sign out</button>
        </div>
      </header>
      <main className="min-h-0 flex-1">{children}</main>
    </div>
  )
}
