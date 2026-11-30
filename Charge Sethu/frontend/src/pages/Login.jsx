import { useEffect, useState } from 'react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { api, tokenStore } from '../api'
import { useApp } from '../store'
import { Logo } from '../components/Shell'

const COPY = {
  driver: { title: 'Pick a driver', path: '/drive', color: '#00A99D', line: 'Plan a trip, find a plug, book a slot.' },
  host: { title: 'Pick a host', path: '/host', color: '#FFB400', line: 'Set prices, watch bookings, earn from your gate.' },
  admin: { title: 'Open the control room', path: '/admin', color: '#FF2E7E', line: 'Approve chargers and watch the network.' },
}

export default function Login() {
  const { portal } = useParams()
  const app = useApp()
  const nav = useNavigate()
  const [users, setUsers] = useState([])
  const [err, setErr] = useState('')
  const [newName, setNewName] = useState('')
  const [creating, setCreating] = useState(false)
  const c = COPY[portal]
  useEffect(() => { api.demoUsers().then(setUsers).catch(() => setErr('The server is not reachable. Start the backend, then reload.')) }, [])
  if (!c) return <Navigate to="/" />
  if (app.user && app.user.role === portal) return <Navigate to={c.path} />
  return (
    <div className="grid min-h-full place-items-center p-4" style={{ background: c.color }}>
      <div className="w-full max-w-md rounded-3xl bg-white p-6 shadow-2xl">
        <Logo />
        <h1 className="mt-6 font-display text-4xl font-extrabold leading-none">{c.title}</h1>
        <p className="mt-2 text-sm text-ink/60">{c.line} These are demo accounts, so there's no password.</p>
        {err && <p role="alert" className="mt-4 rounded-xl bg-hibiscus/10 p-3 text-sm font-semibold text-hibiscus">{err}</p>}
        {['driver', 'host'].includes(portal) && <form className="mt-5 space-y-3 rounded-2xl border border-line bg-mist p-4" onSubmit={async (e) => { e.preventDefault(); setErr(''); setCreating(true); try { const result = await api.register(newName, portal); tokenStore.set(result.token); await app.login(result.user.id); nav(c.path) } catch (x) { setErr(x.message) } finally { setCreating(false) } }}>
          <div><p className="font-bold">Create a {portal} account</p><p className="mt-1 text-xs text-ink/60">Enter the name you want displayed in Charge Sethu.</p></div>
          <input required minLength={2} maxLength={80} className="field" value={newName} onChange={(e) => setNewName(e.target.value)} placeholder={`Enter ${portal} name`} aria-label={`${portal} name`} />
          <button className="btn-accent w-full" disabled={creating}>{creating ? 'Creating…' : `Continue as ${portal}`}</button>
        </form>}
        <p className="mt-5 text-sm font-bold">Or choose an existing demo account</p>
        <ul className="mt-2 space-y-2">
          {users.filter((u) => u.role === portal).map((u) => (
            <li key={u.id}><button onClick={async () => { await app.login(u.id); nav(c.path) }} className="w-full rounded-2xl border border-line p-4 text-left transition hover:border-ink hover:bg-mist">
              <p className="font-bold">{u.name}</p><p className="text-sm text-ink/60">{u.blurb}</p></button></li>
          ))}
        </ul>
        <button className="mt-5 text-sm font-semibold underline" onClick={() => nav('/')}>Back to home</button>
      </div>
    </div>
  )
}
