import { useEffect, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'
import Shell from '../components/Shell'

export default function Admin() {
  const app = useApp()
  const [ov, setOv] = useState(null)
  const [chs, setChs] = useState([])
  const [bks, setBks] = useState([])
  const load = () => { api.adminOverview().then(setOv); api.adminChargers().then(setChs); api.adminBookings().then(setBks) }
  useEffect(load, [app.tick])
  const set = async (id, s) => { await api.adminStatus(id, s); load() }
  const pending = chs.filter((c) => c.status === 'pending')
  const max = ov ? Math.max(1, ...ov.per_day.map((d) => d.count)) : 1
  const today = new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
  return (
    <Shell role="admin">
      <div className="scroll-thin h-full overflow-y-auto">
        <div className="mx-auto max-w-6xl space-y-8 p-4 sm:p-8">
          <h1 className="font-display text-4xl font-extrabold tracking-tight sm:text-5xl">Platform control room</h1>
          {ov && (
            <section className="grid gap-4 lg:grid-cols-[1fr_1.1fr]">
              <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-3xl bg-ink/10">
                {[['Drivers', ov.drivers], ['Hosts', ov.hosts], ['Live chargers', ov.chargers.approved || 0], ['Awaiting approval', ov.chargers.pending || 0], ['Bookings', ov.bookings], ['Energy sold', `${ov.kwh} kWh`], ['Booking value', `₹${ov.gmv_inr}`], ['Platform fee (8%)', `₹${ov.platform_fee_inr}`]].map(([k, v], i) => (
                  <div key={k} className={`p-4 ${i === 3 && (ov.chargers.pending || 0) > 0 ? 'bg-hibiscus text-white' : 'bg-white'}`}><dt className="text-xs opacity-60">{k}</dt><dd className="font-display text-3xl font-extrabold">{v}</dd></div>))}
              </dl>
              <div className="rounded-3xl bg-white p-5">
                <p className="font-display text-lg font-extrabold">Bookings per day</p>
                <div className="mt-4 flex h-44 items-end gap-2">
                  {ov.per_day.map((d) => (
                    <div key={d.date} className="flex flex-1 flex-col items-center justify-end gap-1">
                      <span className="text-xs font-bold">{d.count || ''}</span>
                      <div className="bar-grow w-full rounded-t-lg" style={{ height: `${(d.count / max) * 100}%`, minHeight: 4, background: d.date === today ? '#FF2E7E' : d.date > today ? '#FFB400' : '#4B2BA8' }} title={d.date} />
                      <span className="text-[10px] text-ink/50">{d.date.slice(8)}</span>
                    </div>))}
                </div>
                <p className="mt-2 text-xs text-ink/50">Purple: past, pink: today, yellow: upcoming.</p>
              </div>
            </section>
          )}
          <section>
            <h2 className="mb-3 font-display text-2xl font-extrabold">Approval queue</h2>
            {pending.length === 0 ? <p className="rounded-2xl bg-white p-4 text-sm text-ink/60">Nothing waiting. New host submissions will appear here.</p> : (
              <ul className="space-y-2">{pending.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border-2 border-marigold bg-white p-4">
                  <div><p className="font-bold">{c.name}</p><p className="text-xs text-ink/60">{c.city} · {c.connector} {c.power_kw} kW · ₹{c.price}/kWh · host {c.host_name} · {c.lat.toFixed(3)}, {c.lng.toFixed(3)}</p></div>
                  <div className="flex gap-2"><button className="btn-ink" onClick={() => set(c.id, 'approved')}>Approve</button><button className="btn-ghost !text-hibiscus" onClick={() => set(c.id, 'rejected')}>Reject</button></div>
                </li>))}</ul>)}
          </section>
          <section className="grid gap-6 lg:grid-cols-2">
            <div><h2 className="mb-3 font-display text-2xl font-extrabold">All chargers</h2>
              <div className="overflow-x-auto rounded-2xl border border-line bg-white"><table className="w-full min-w-[420px] text-left text-sm"><tbody>
                {chs.map((c) => (<tr key={c.id} className="border-t border-line first:border-0"><td className="p-3"><b>{c.name}</b><br /><span className="text-xs text-ink/60">{c.city} · {c.connector} · {c.host_name || 'Open Charge Map'}</span></td>
                  <td className="pr-3 text-right"><select aria-label={`Status of ${c.name}`} className="field !w-auto !py-1" value={c.status} onChange={(e) => set(c.id, e.target.value)}><option>approved</option><option>pending</option><option>rejected</option></select></td></tr>))}</tbody></table></div></div>
            <div><h2 className="mb-3 font-display text-2xl font-extrabold">Latest bookings</h2>
              <div className="overflow-x-auto rounded-2xl border border-line bg-white"><table className="w-full min-w-[420px] text-left text-sm"><tbody>
                {bks.slice(0, 12).map((b) => (<tr key={b.id} className="border-t border-line first:border-0"><td className="p-3"><b>{b.charger_name}</b><br /><span className="text-xs text-ink/60">{b.driver_name} · {b.date} · {b.start_hour % 12 || 12} {b.start_hour < 12 ? 'AM' : 'PM'}</span></td><td className="pr-3 text-right"><span className="chip">{b.status}</span></td></tr>))}</tbody></table></div></div>
          </section>
        </div>
      </div>
    </Shell>
  )
}
