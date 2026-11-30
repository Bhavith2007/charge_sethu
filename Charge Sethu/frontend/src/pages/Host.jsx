import { useEffect, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'
import Shell from '../components/Shell'
import MapView from '../components/MapView'
import Copilot from '../components/Copilot'

const statusStyle = { approved: '!border-peacock !text-[#007a71]', pending: '!border-marigold !text-[#9a6b00]', rejected: '!border-hibiscus !text-hibiscus' }
const hr = (h) => `${h % 12 || 12}${h < 12 || h === 24 ? ' AM' : ' PM'}`.replace('12 AM', h === 24 ? '12 AM' : '12 AM')

function ChargerRow({ c, onSaved }) {
  const [price, setPrice] = useState(c.price)
  const [from, setFrom] = useState(c.open_from)
  const [to, setTo] = useState(c.open_to)
  const [cal, setCal] = useState(c.calendar_id || '')
  const [msg, setMsg] = useState('')
  useEffect(() => { setPrice(c.price); setFrom(c.open_from); setTo(c.open_to) }, [c.price, c.open_from, c.open_to])
  const save = async () => {
    try { await api.patchCharger(c.id, { price: +price, open_from: +from, open_to: +to, calendar_id: cal || null }); setMsg('Saved'); onSaved() }
    catch (e) { setMsg(e.message) }
    setTimeout(() => setMsg(''), 2500)
  }
  return (
    <li className="rounded-2xl border border-line bg-white p-4">
      <div className="flex items-start justify-between gap-2">
        <div><p className="font-display text-lg font-extrabold leading-tight">{c.name}</p><p className="text-xs text-ink/60">{c.city} · {c.connector} · {c.power_kw} kW</p></div>
        <span className={`chip ${statusStyle[c.status]}`}>{c.status === 'pending' ? 'Waiting for admin approval' : c.status}</span>
      </div>
      <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div><label className="label">₹ per kWh</label><input type="number" step="0.5" min="3" max="60" className="field" value={price} onChange={(e) => setPrice(e.target.value)} /></div>
        <div><label className="label">Opens</label><input type="number" min="0" max="23" className="field" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
        <div><label className="label">Closes</label><input type="number" min="1" max="24" className="field" value={to} onChange={(e) => setTo(e.target.value)} /></div>
        <div className="col-span-2 sm:col-span-1"><label className="label">Google Calendar id</label><input className="field" placeholder="optional" value={cal} onChange={(e) => setCal(e.target.value)} /></div>
      </div>
      <div className="mt-3 flex items-center gap-3"><button className="btn-accent" onClick={save}>Save changes</button><span className="text-sm font-semibold text-ink/60" role="status">{msg}</span></div>
    </li>
  )
}

function AddCharger({ onAdded }) {
  const blank = { name: '', city: '', address: '', lat: '', lng: '', connector: 'Type2', power_kw: 7.4, price: 9, open_from: 7, open_to: 21, amenities: '' }
  const [f, setF] = useState(blank)
  const [err, setErr] = useState('')
  const [ok, setOk] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault(); setErr(''); setOk(false)
    try {
      await api.addCharger({ ...f, lat: +f.lat, lng: +f.lng, power_kw: +f.power_kw, price: +f.price, open_from: +f.open_from, open_to: +f.open_to })
      setF(blank); setOk(true); onAdded()
    } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit} className="grid gap-4 lg:grid-cols-2">
      <div className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2"><label className="label">Charger name</label><input required className="field" value={f.name} onChange={set('name')} placeholder="e.g. Lakshmi's Garden Plug" /></div>
          <div><label className="label">City</label><input required className="field" value={f.city} onChange={set('city')} /></div>
          <div><label className="label">Connector</label><select className="field" value={f.connector} onChange={set('connector')}><option>Type2</option><option>CCS2</option><option>CHAdeMO</option></select></div>
          <div className="col-span-2"><label className="label">Address</label><input className="field" value={f.address} onChange={set('address')} /></div>
          <div><label className="label">Power (kW)</label><input type="number" step="0.1" className="field" value={f.power_kw} onChange={set('power_kw')} /></div>
          <div><label className="label">₹ per kWh</label><input type="number" step="0.5" className="field" value={f.price} onChange={set('price')} /></div>
          <div><label className="label">Opens (hour)</label><input type="number" min="0" max="23" className="field" value={f.open_from} onChange={set('open_from')} /></div>
          <div><label className="label">Closes (hour)</label><input type="number" min="1" max="24" className="field" value={f.open_to} onChange={set('open_to')} /></div>
          <div className="col-span-2"><label className="label">What can drivers enjoy while waiting?</label><input className="field" value={f.amenities} onChange={set('amenities')} placeholder="Chai, shade, Wi-Fi" /></div>
          <div><label className="label">Latitude</label><input required className="field" value={f.lat} onChange={set('lat')} /></div>
          <div><label className="label">Longitude</label><input required className="field" value={f.lng} onChange={set('lng')} /></div>
        </div>
        {err && <p role="alert" className="rounded-xl bg-hibiscus/10 p-3 text-sm font-semibold text-hibiscus">{err}</p>}
        {ok && <p role="status" className="rounded-xl bg-peacock/15 p-3 text-sm font-semibold">Submitted. An admin will review it before drivers can book.</p>}
        <button className="btn-accent !py-3">Submit for approval</button>
      </div>
      <div><p className="label">Click the map to place your charger</p><div className="h-72 overflow-hidden rounded-2xl border border-line lg:h-full lg:min-h-[320px]"><MapView onPick={(p) => setF((x) => ({ ...x, lat: p.lat, lng: p.lng }))} pick={f.lat ? { lat: +f.lat, lng: +f.lng } : null} /></div></div>
    </form>
  )
}

export default function Host() {
  const app = useApp()
  const [ov, setOv] = useState(null)
  const [bks, setBks] = useState([])
  const [add, setAdd] = useState(false)
  const load = () => { api.hostOverview().then(setOv); api.hostBookings().then(setBks) }
  useEffect(load, [app.tick])
  const cancel = async (id) => { await api.cancel(id); load() }
  const today = new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
  return (
    <Shell role="host">
      <div className="scroll-thin h-full overflow-y-auto">
        <div className="mx-auto max-w-5xl space-y-8 p-4 pb-28 sm:p-8">
          <section>
            <h1 className="font-display text-4xl font-extrabold tracking-tight sm:text-5xl">Good day, {app.user.name.split(' ')[0]}.</h1>
            {ov && (
              <dl className="mt-5 grid grid-cols-2 overflow-hidden rounded-3xl bg-ink text-white sm:grid-cols-4">
                {[['Today', ov.today_bookings, 'bookings'], ['Coming up', ov.upcoming, 'bookings'], ['Earned so far', `₹${ov.earnings_inr}`, `${ov.kwh} kWh sold, after 8% fee`], ['This week', `${ov.booked_hours_week} h`, `${ov.utilization_pct}% of open hours`]].map(([k, v, s], i) => (
                  <div key={k} className={`p-5 ${i % 2 ? 'border-l border-white/15' : ''} ${i > 1 ? 'border-t border-white/15 sm:border-t-0' : ''} ${i === 2 ? 'sm:border-l' : ''}`}>
                    <dt className="text-xs text-white/60">{k}</dt><dd className="font-display text-4xl font-extrabold text-marigold">{v}</dd><p className="text-xs text-white/60">{s}</p>
                  </div>))}
              </dl>
            )}
          </section>
          <section>
            <div className="mb-3 flex items-center justify-between"><h2 className="font-display text-2xl font-extrabold">Your chargers</h2><button className="btn-ink" onClick={() => setAdd(!add)}>{add ? 'Close form' : 'Add a charger'}</button></div>
            {add && <div className="mb-4 rounded-3xl border border-line bg-white p-4 sm:p-6"><AddCharger onAdded={() => { load() }} /></div>}
            <ul className="space-y-3">{ov?.chargers.map((c) => <ChargerRow key={c.id} c={c} onSaved={load} />)}</ul>
          </section>
          <section>
            <h2 className="mb-3 font-display text-2xl font-extrabold">Bookings</h2>
            <div className="overflow-x-auto rounded-2xl border border-line bg-white">
              <table className="w-full min-w-[560px] text-left text-sm">
                <thead className="bg-mist text-xs text-ink/60"><tr><th className="p-3">Date</th><th>Time</th><th>Charger</th><th>Driver</th><th>Est. ₹</th><th>Status</th><th /></tr></thead>
                <tbody>{bks.map((b) => (
                  <tr key={b.id} className="border-t border-line"><td className="p-3 font-semibold">{b.date === today ? 'Today' : b.date}</td><td>{b.start_hour % 12 || 12} {b.start_hour < 12 ? 'AM' : 'PM'} · {b.hours} h</td><td>{b.charger_name}</td><td>{b.driver_name}</td><td>{b.est_cost}</td>
                    <td><span className={`chip ${b.status === 'confirmed' ? '!border-peacock' : ''}`}>{b.status}</span></td>
                    <td>{b.status === 'confirmed' && b.date >= today && <button className="text-xs font-bold text-hibiscus" onClick={() => cancel(b.id)}>Cancel</button>}</td></tr>))}
                  {bks.length === 0 && <tr><td colSpan="7" className="p-4 text-ink/60">No bookings yet. Once a driver books one of your chargers it shows up here.</td></tr>}</tbody>
              </table>
            </div>
          </section>
        </div>
      </div>
      <Copilot />
    </Shell>
  )
}
