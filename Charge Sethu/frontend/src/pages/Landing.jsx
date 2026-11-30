import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Logo } from '../components/Shell'

const clamp = (n) => Math.min(1, Math.max(0, n))
// a funnel that rises from the bottom centre and opens out, like a window being pulled from a dock
const genie = (r) => {
  if (r >= 1) return 'none'
  const tip = r * 100, side = r * r * 100, half = r * 50
  return `polygon(0% 100%, 100% 100%, 100% ${100 - side}%, ${50 + half}% ${100 - tip}%, ${50 - half}% ${100 - tip}%, 0% ${100 - side}%)`
}

const PANELS = [
  { id: 'driver', bg: '#00A99D', fg: '#1B1038', to: '/login/driver', cta: 'Open the driver app', title: 'Say where you’re going. Get a trip that actually has plugs.',
    body: 'Tell the copilot your car and battery. It checks every road, keeps a safety reserve, and picks stops where your connector fits.',
    mock: <div className="space-y-2 text-sm"><p className="ml-auto w-fit rounded-2xl rounded-br-sm bg-ink px-4 py-2 text-white">Coimbatore to Ooty, I’m at 25 percent.</p><p className="w-fit max-w-xs rounded-2xl rounded-bl-sm bg-white px-4 py-2">Charge 14 minutes at Gandhipuram, then you reach Ooty with 15 percent. Check slots?</p></div> },
  { id: 'host', bg: '#FFB400', fg: '#1B1038', to: '/login/host', cta: 'Open the host desk', title: 'Your gate is a charging station. Name the price.',
    body: 'List a socket, set your hours and rate, and watch bookings land. Slots can’t double-book, and your Google Calendar can stay in sync.',
    mock: <div className="rounded-2xl bg-ink p-5 text-white"><p className="text-xs text-white/60">Earned this month</p><p className="font-display text-5xl font-extrabold text-marigold">₹4,860</p><p className="mt-1 text-xs text-white/60">62 kWh sold to 11 neighbours</p></div> },
  { id: 'admin', bg: '#FF2E7E', fg: '#fff', to: '/login/admin', cta: 'Open the control room', title: 'Every new charger gets a human check before it goes live.',
    body: 'Approve listings, watch demand by day, and see what the network earns, all from one screen.',
    mock: <div className="flex h-28 items-end gap-2">{[30, 55, 40, 80, 65, 95, 70].map((h, i) => <div key={i} className="w-6 rounded-t-md bg-white" style={{ height: `${h}%`, opacity: 0.5 + i * 0.07 }} />)}</div> },
]

export default function Landing() {
  const stage = useRef(null)
  const [p, setP] = useState(0)
  const [still, setStill] = useState(false)
  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    setStill(mq.matches)
    let raf = 0
    const on = () => {
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(() => {
        const el = stage.current
        if (!el) return
        const r = el.getBoundingClientRect()
        setP(clamp(-r.top / (r.height - window.innerHeight)))
      })
    }
    window.addEventListener('scroll', on, { passive: true })
    on()
    return () => window.removeEventListener('scroll', on)
  }, [])
  const reveal = [1, clamp((p - 0.18) / 0.3), clamp((p - 0.58) / 0.3)]

  return (
    <div className="bg-ink text-white">
      <header className="absolute inset-x-0 top-0 z-20 flex items-center justify-between p-4 sm:px-8"><Logo dark /><nav className="flex gap-2 text-sm font-semibold">
        <Link className="rounded-full px-3 py-2 hover:bg-white/10" to="/login/driver">Drive</Link><Link className="rounded-full px-3 py-2 hover:bg-white/10" to="/login/host">Host</Link><Link className="rounded-full bg-marigold px-4 py-2 text-ink" to="/login/admin">Admin</Link></nav></header>

      <section className="relative grid min-h-screen items-center gap-6 overflow-hidden px-4 pb-10 pt-24 sm:px-8 lg:grid-cols-[1.25fr_1fr]">
        <div>
          <h1 className="hero-title">Charge at your neighbour’s gate.</h1>
          <p className="mt-6 max-w-xl text-lg text-white/75">Charge Sethu connects EV drivers with home and shop chargers across India. Talk to the copilot, and it plans the route, checks your battery, and books the slot.</p>
          <div className="mt-8 flex flex-wrap gap-3"><Link to="/login/driver" className="btn bg-marigold !px-6 !py-3 text-base text-ink">Plan a trip</Link><Link to="/login/host" className="btn border border-white/30 !px-6 !py-3 text-base text-white hover:bg-white/10">List my charger</Link></div>
        </div>
        <div className="relative mx-auto w-full max-w-md">
          <svg viewBox="0 0 520 560" className="w-full" role="img" aria-label="Route from Coimbatore to Ooty with two charging stops">
            <path className="route-line" d="M70 500 C 120 380, 300 420, 250 300 S 360 150, 440 70" fill="none" stroke="#FFB400" strokeWidth="10" strokeLinecap="round" />
            {[[130, 392, 'Gandhipuram', '#FF2E7E'], [254, 296, 'Mettupalayam', '#00A99D'], [372, 168, 'Coonoor', '#00A99D']].map(([x, y, n, c]) => (
              <g key={n}><circle className="ping" cx={x} cy={y} r="14" fill={c} /><circle cx={x} cy={y} r="11" fill={c} stroke="#fff" strokeWidth="4" /><text x={x + 20} y={y + 5} fill="#fff" fontSize="15" fontWeight="700">{n}</text></g>))}
            <circle cx="70" cy="500" r="13" fill="#fff" /><text x="92" y="506" fill="#fff" fontSize="16" fontWeight="800">Coimbatore</text>
            <rect x="415" y="42" width="30" height="30" rx="8" fill="#fff" /><text x="360" y="36" fill="#fff" fontSize="16" fontWeight="800">Ooty</text>
          </svg>
          <p className="absolute -bottom-2 left-0 flex max-w-[16rem] items-center gap-2 rounded-2xl bg-white px-4 py-3 text-sm font-semibold text-ink shadow-xl"><span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-hibiscus text-white">●</span>Find a charger on my way to Ooty.</p>
        </div>
      </section>

      {still ? (
        PANELS.map((x) => <Panel key={x.id} x={x} />)
      ) : (
        <section ref={stage} className="relative h-[340vh]" aria-label="The three Charge Sethu portals">
          <div className="sticky top-0 h-screen overflow-hidden">
            {PANELS.map((x, i) => <div key={x.id} className="genie-panel" style={{ clipPath: genie(reveal[i]), zIndex: i }}><Panel x={x} fill /></div>)}
            <div className="absolute bottom-5 left-1/2 z-10 flex -translate-x-1/2 gap-2" aria-hidden>{PANELS.map((x, i) => <span key={x.id} className="h-2 rounded-full bg-ink/80 transition-all" style={{ width: reveal[i] > 0.6 ? 36 : 10, opacity: reveal[i] > 0.6 ? 1 : 0.35 }} />)}</div>
          </div>
        </section>
      )}

      <section className="mx-auto max-w-5xl px-4 py-24 sm:px-8">
        <h2 className="font-display text-4xl font-extrabold tracking-tight sm:text-6xl">From “I need a charge” to a confirmed slot.</h2>
        <ol className="mt-12 grid gap-8 sm:grid-cols-2">
          {[['You say it', 'Type or speak in plain English: your route, your battery, the time you want.'], ['The planner does the sums', 'Real road distance, your car’s consumption, a 10% reserve, and only connectors that fit.'], ['The slot is checked, not guessed', 'The database blocks double bookings, and the host’s calendar is consulted when connected.'], ['You confirm, then it’s booked', 'The copilot never books without a yes. You get a calendar invite and the host is notified.']].map(([h, b], i) => (
            <li key={h} className="flex gap-4"><span className="font-display text-5xl font-extrabold text-marigold">{i + 1}</span><div><h3 className="font-display text-xl font-bold">{h}</h3><p className="mt-1 text-white/70">{b}</p></div></li>))}
        </ol>
        <p className="mt-16 max-w-2xl text-sm text-white/50">Prototype note: distances come from OSRM and public listings from Open Charge Map when available. Prices and availability for community chargers are set by hosts in this demo network.</p>
      </section>
    </div>
  )
}

function Panel({ x, fill }) {
  return (
    <div className={`${fill ? 'h-full' : 'min-h-[80vh]'} flex items-center`} style={{ background: x.bg, color: x.fg }}>
      <div className="mx-auto grid w-full max-w-6xl items-center gap-8 px-4 py-16 sm:px-8 lg:grid-cols-2">
        <div>
          <h2 className="font-display text-4xl font-extrabold leading-[1.02] tracking-tight sm:text-6xl">{x.title}</h2>
          <p className="mt-5 max-w-lg text-lg opacity-85">{x.body}</p>
          <Link to={x.to} className="btn mt-7 !px-6 !py-3 text-base" style={{ background: x.fg, color: x.bg }}>{x.cta}</Link>
        </div>
        <div className="max-w-md" style={{ color: '#1B1038' }}>{x.mock}</div>
      </div>
    </div>
  )
}
