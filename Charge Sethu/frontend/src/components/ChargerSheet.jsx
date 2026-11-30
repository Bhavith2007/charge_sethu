import { useEffect, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'

const dayChips = () => Array.from({ length: 7 }, (_, i) => {
  const iso = new Date(Date.now() + i * 864e5).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
  return { iso, label: i === 0 ? 'Today' : i === 1 ? 'Tomorrow' : new Date(iso + 'T00:00').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric' }) }
})

const CATEGORY_LABEL = {
  public_commercial: 'Public commercial hub',
  verified_residential: 'Verified residential host',
  community: 'Community charging facility',
  unverified_external: 'Unverified external listing',
}

const VERIFICATION_LABEL = {
  verified_provider: 'Verified provider',
  pending_verification: 'Pending admin verification',
  unverified_external: 'Unverified external directory',
}

const AVAIL_LABEL = {
  available: 'Available',
  occupied: 'Occupied',
  unavailable: 'Unavailable',
  unknown: 'Unknown availability',
}

const AVAIL_SOURCE_LABEL = {
  live: 'Live calendar sync',
  provider_reported: 'Provider-reported schedule',
  externally_sourced: 'Externally sourced status',
  unknown: 'Unknown',
}

const PRICE_SOURCE_LABEL = {
  provider_reported: 'Provider-reported tariff',
  externally_sourced: 'Externally sourced',
  simulated: 'Simulated demo tariff',
  unavailable: 'Information unavailable',
}

const NA = 'Information unavailable'

export default function ChargerSheet({ charger, onClose }) {
  const app = useApp()
  const days = dayChips()
  const [date, setDate] = useState(days[0].iso)
  const [slots, setSlots] = useState([])
  const [start, setStart] = useState(null)
  const [hours, setHours] = useState(1)
  const [err, setErr] = useState('')
  const [done, setDone] = useState(null)
  const [busy, setBusy] = useState(false)

  const veh = app.vehicles.find((v) => v.id === app.vehicleId)
  const compatStatus = charger.compatibility_status || (!veh ? 'unverified' : (!charger.connector || !charger.power_kw ? 'unverified' : veh.connectors.includes(charger.connector) ? 'compatible' : 'incompatible'))
  const compatible = compatStatus === 'compatible'
  const kw = charger.eff_kw ?? (veh && charger.power_kw && charger.kind ? Math.round(Math.min(charger.power_kw, charger.kind === 'DC' ? veh.dc_kw : veh.ac_kw) * 10) / 10 : charger.power_kw)
  const hasPrice = charger.price !== null && charger.price !== undefined
  const est = kw ? (veh ? Math.min(kw * hours * 0.9, veh.battery_kwh * 0.8) : kw * hours * 0.5) : null
  const estCost = est !== null && hasPrice ? Math.round(est * charger.price) : null
  const estMinutes = charger.est_charging_minutes ?? (kw ? Math.round(((veh ? veh.battery_kwh * 0.5 : 15) / (kw * 0.9)) * 60) : null)
  const bookable = charger.source !== 'ocm' && charger.source !== 'osm' && charger.bookable !== false

  const navUrl = `https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(`${charger.lat},${charger.lng}`)}`

  useEffect(() => {
    if (!bookable) return
    setStart(null); setErr('')
    api.slots(charger.id, date).then((r) => setSlots(r.slots)).catch((e) => setErr(e.message))
  }, [charger.id, date, bookable])

  const free = new Set(slots.filter((s) => s.available).map((s) => s.hour))
  const fits = (h) => Array.from({ length: hours }, (_, i) => h + i).every((x) => free.has(x))

  const book = async () => {
    setBusy(true); setErr('')
    try {
      const b = await api.book({ charger_id: charger.id, date, start_hour: start, hours, vehicle_id: app.vehicleId })
      setDone(b); app.refresh()
    } catch (e) {
      setErr(e.message + (e.detail?.free_slots ? `. Free nearby: ${e.detail.free_slots.slice(0, 4).join(', ')}` : ''))
      api.slots(charger.id, date).then((r) => setSlots(r.slots)).catch(() => {})
    } finally { setBusy(false) }
  }

  const availStatus = charger.availability_status || (bookable ? 'available' : 'unknown')
  const availClass = availStatus === 'available'
    ? 'border-peacock bg-peacock/10 text-[#007a71]'
    : availStatus === 'occupied'
      ? 'border-marigold bg-marigold/15 text-[#8a5d00]'
      : availStatus === 'unavailable'
        ? 'border-hibiscus bg-hibiscus/10 text-hibiscus'
        : 'border-line bg-mist text-ink/70'

  const specs = [
    ['Address', charger.address || charger.city || NA],
    ['Coordinates', `${Number(charger.lat).toFixed(5)}, ${Number(charger.lng).toFixed(5)}`],
    ['Distance from origin', charger.distance_from_user_km != null ? `${charger.distance_from_user_km} km` : charger.distance_km != null ? `${charger.distance_km} km` : NA],
    ['Distance from route', charger.distance_from_route_km != null ? `${charger.distance_from_route_km} km` : charger.off_km != null ? `${charger.off_km} km` : NA],
    ['Additional detour', charger.detour_km != null ? `${charger.detour_km} km` : NA],
    ['Est. detour time', charger.detour_min != null ? `${charger.detour_min} min` : NA],
    ['Charging type', charger.kind ? `${charger.kind === 'DC' ? 'Fast DC' : 'AC'}` : NA],
    ['Charging power', charger.power_kw ? `${charger.power_kw} kW${kw && kw !== charger.power_kw ? ` (${kw} kW max for car)` : ''}` : NA],
    ['Connector type', charger.connector || NA],
    ['Connectors count', charger.num_connectors != null ? String(charger.num_connectors) : NA],
    ['Charging standards', charger.standards?.length ? charger.standards.join(', ') : NA],
    ['Price per kWh', hasPrice ? `₹${charger.price}/kWh (${PRICE_SOURCE_LABEL[charger.pricing_source] || 'reported'})` : NA],
    ['Est. charging cost', charger.cost_inr != null ? `₹${charger.cost_inr}` : estCost != null ? `₹${estCost} (${hours}h)` : NA],
    ['Est. charge duration', charger.charge_minutes != null ? `${charger.charge_minutes} min` : estMinutes != null ? `${estMinutes} min` : NA],
    ['Availability', `${AVAIL_LABEL[availStatus] || availStatus} · ${AVAIL_SOURCE_LABEL[charger.availability_source] || NA}`],
    ['Provider name', charger.provider_name || NA],
    ['Provider rating', charger.rating ? `★ ${charger.rating}` : NA],
    ['Verification', VERIFICATION_LABEL[charger.verification_status] || (bookable ? 'Verified provider' : 'Unverified external')],
    ['Last updated', charger.last_updated || NA],
  ]

  return (
    <div className="absolute inset-0 z-20 flex flex-col overflow-y-auto bg-white scroll-thin">
      <div className="flex items-start justify-between gap-3 p-4 pb-2">
        <div>
          <span className="inline-block rounded-full bg-mist px-2.5 py-0.5 text-[11px] font-bold text-ink/75">
            {CATEGORY_LABEL[charger.category] || (charger.source === 'community' ? 'Residential / Community' : 'Public station')}
          </span>
          <h2 className="mt-1 font-display text-2xl font-extrabold leading-tight">{charger.name}</h2>
          <p className="text-sm text-ink/60">{charger.address || charger.city || NA}</p>
        </div>
        <button onClick={onClose} aria-label="Close" className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-mist hover:bg-line">✕</button>
      </div>

      <div className="flex flex-wrap gap-1.5 px-4">
        <span className={`chip ${availClass}`}>{AVAIL_LABEL[availStatus] || availStatus}</span>
        {charger.is_emergency_ready && <span className="chip !border-hibiscus !text-hibiscus">24/7 Emergency ready</span>}
        <span className="chip">{charger.connector || 'Connector unknown'}</span>
        <span className="chip">{charger.power_kw ? `${charger.power_kw} kW ${charger.kind || ''}` : 'Power unknown'}</span>
        <span className="chip">{hasPrice ? `₹${charger.price}/kWh` : 'Price unavailable'}</span>
      </div>

      <div className="mx-4 mt-3 flex flex-wrap gap-2">
        <a href={navUrl} target="_blank" rel="noreferrer" className="btn-ink !py-2 !text-xs">
          Navigate to station ↗
        </a>
        {charger.amenities && <span className="self-center text-xs text-ink/65">{charger.amenities}</span>}
      </div>

      {compatStatus === 'incompatible' && (
        <p className="mx-4 mt-3 rounded-xl bg-hibiscus/10 p-3 text-sm font-semibold text-hibiscus">
          Incompatible: {charger.connector} does not fit your {veh?.name}.
        </p>
      )}
      {compatStatus === 'unverified' && (
        <p className="mx-4 mt-3 rounded-xl bg-marigold/15 p-3 text-sm font-semibold text-[#8a5d00]">
          Compatibility unverified: essential connector or power specification is missing. Do not assume this station is safe for your vehicle.
        </p>
      )}
      {compatible && veh && (
        <p className="mx-4 mt-3 rounded-xl bg-peacock/10 p-3 text-sm text-[#007a71]">
          Verified compatible with <b>{veh.name}</b> at up to <b>{kw} kW</b>.
          {charger.arrive_soc_pct != null && ` Estimated arrival battery: ${charger.arrive_soc_pct}%.`}
        </p>
      )}

      {/* Comprehensive 22-point station specifications */}
      <dl className="mx-4 mt-3 grid grid-cols-1 gap-1.5 rounded-2xl border border-line bg-mist/60 p-3 text-xs sm:grid-cols-2">
        {specs.map(([label, val]) => (
          <div key={label} className="rounded-lg bg-white px-2.5 py-1.5">
            <dt className="text-[10px] font-bold uppercase tracking-wide text-ink/50">{label}</dt>
            <dd className={`mt-0.5 font-semibold ${val === NA ? 'text-ink/40 italic' : 'text-ink'}`}>{val}</dd>
          </div>
        ))}
      </dl>

      {!bookable ? (
        <p className="m-4 rounded-xl bg-mist p-3 text-sm text-ink/75">
          This is an unverified external directory listing ({charger.source === 'osm' ? 'OpenStreetMap' : 'Open Charge Map'}). Live slot availability and booking are not available here; verify operator details before travelling.
        </p>
      ) : done ? (
        <div className="m-4 rounded-2xl border-2 p-4" style={{ borderColor: 'var(--accent)' }}>
          <p className="font-display text-xl font-extrabold">Booked</p>
          <p className="mt-1 text-sm">{done.charger_name}, {done.date}, {done.start_hour % 12 || 12}:00 {done.start_hour < 12 ? 'AM' : 'PM'} for {done.hours} hour{done.hours > 1 ? 's' : ''}. About {done.est_kwh} kWh, ₹{done.est_cost}.</p>
          <p className="mt-2 text-xs text-ink/60">{done.calendar_status === 'created' ? 'Added to the host\'s Google Calendar.' : done.calendar_status === 'failed' ? 'Your booking is saved, but the host calendar sync failed.' : 'Host calendar not connected. Download the invite to add it to yours.'}</p>
          <div className="mt-3 flex gap-2"><a className="btn-ink" href={api.icsUrl(done.id)}>Add to my calendar</a><button className="btn-ghost" onClick={onClose}>Done</button></div>
        </div>
      ) : (
        <div className="p-4">
          <p className="label">Book a charging slot</p>
          <div className="flex flex-wrap gap-2">{days.map((d) => <button key={d.iso} onClick={() => setDate(d.iso)} className={`chip ${date === d.iso ? 'chip-on' : ''}`}>{d.label}</button>)}</div>
          <div className="mt-4 flex items-end justify-between"><p className="label !mb-0">Start time</p>
            <label className="flex items-center gap-2 text-xs font-semibold">Hours
              <select value={hours} onChange={(e) => { setHours(+e.target.value); setStart(null) }} className="field !w-auto !py-1">{[1, 2, 3, 4].map((h) => <option key={h}>{h}</option>)}</select></label></div>
          <div className="mt-2 grid grid-cols-4 gap-2">
            {slots.map((s) => {
              const ok = s.available && fits(s.hour)
              return <button key={s.hour} disabled={!ok} onClick={() => setStart(s.hour)} title={s.reason || ''}
                className={`rounded-xl border px-1 py-2 text-xs font-bold ${start === s.hour ? 'border-ink bg-ink text-white' : ok ? 'border-line bg-white hover:border-ink' : 'border-transparent bg-mist text-ink/30 line-through'}`}>{s.label}</button>
            })}
          </div>
          {slots.length === 0 && !err && <p className="mt-2 text-sm text-ink/50">Loading slots…</p>}
          {start !== null && est !== null && (
            <p className="mt-4 rounded-xl bg-mist p-3 text-sm">
              About <b>{est.toFixed(1)} kWh</b>{estCost !== null ? <> for roughly <b>₹{estCost}</b></> : ' (price unavailable)'}. Final cost depends on actual vehicle draw.
            </p>
          )}
          {err && <p role="alert" className="mt-3 rounded-xl bg-hibiscus/10 p-3 text-sm font-semibold text-hibiscus">{err}</p>}
          {!app.user ? <p className="mt-3 text-sm">Sign in to book.</p> : app.user.role !== 'driver' ? <p className="mt-3 text-sm text-ink/60">Switch to a driver account to book.</p> : (
            <button className="btn-accent mt-4 w-full !py-3" disabled={start === null || busy || !compatible} onClick={book}>{busy ? 'Booking…' : start === null ? 'Pick a start time' : 'Confirm booking'}</button>
          )}
        </div>
      )}
    </div>
  )
}
