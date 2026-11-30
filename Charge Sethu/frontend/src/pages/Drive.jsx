import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'
import Shell from '../components/Shell'
import MapView from '../components/MapView'
import ChargerSheet from '../components/ChargerSheet'
import Copilot from '../components/Copilot'

const PLACES = [
  'Coimbatore', 'Ooty', 'Coonoor', 'Kotagiri', 'Mettupalayam', 'Pollachi', 'Palani',
  'Dindigul', 'Madurai', 'Tiruppur', 'Erode', 'Salem', 'Kodaikanal', 'Chennai',
  'Bengaluru', 'Vellore', 'Krishnagiri', 'Hosur', 'Kanchipuram', 'Trichy',
]
const hm = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`)

function matchesFilters(c, filters, highlightIds, compatOnly) {
  if (compatOnly && !c.compatible) return false
  if (highlightIds.length && !highlightIds.includes(c.id)) return false
  const cat = c.category || (c.source === 'ocm' || c.source === 'osm' ? 'unverified_external' : c.source === 'community' ? 'verified_residential' : 'public_commercial')
  if (filters.category === 'public' && cat !== 'public_commercial') return false
  if (filters.category === 'residential' && cat !== 'verified_residential') return false
  if (filters.category === 'community' && cat !== 'community') return false
  if (filters.category === 'unverified_external' && cat !== 'unverified_external') return false
  if (filters.kind !== 'all' && c.kind !== filters.kind) return false
  if (filters.connector !== 'all' && c.connector !== filters.connector) return false
  if (filters.availableOnly && c.availability_status !== 'available') return false
  if (filters.maxPrice !== '' && (c.price == null || c.price > Number(filters.maxPrice))) return false
  return true
}

function Battery({ from, to }) {
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-mist" title={`${from}% to ${to}%`}>
      <div className="h-full rounded-full bg-peacock" style={{ width: `${to}%`, boxShadow: `inset ${from * 0.01 * 100}px 0 0 0 rgba(27,16,56,.25)` }} />
    </div>
  )
}

function Trip({ pool, onOpen }) {
  const app = useApp()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const veh = app.vehicles.find((v) => v.id === app.vehicleId)

  const plan = async (e) => {
    e?.preventDefault()
    setBusy(true); setErr('')
    try {
      const r = await api.plan({
        origin: app.origin,
        destination: app.destination,
        vehicle_id: app.vehicleId,
        battery_percent: app.battery,
        corridor_km: app.corridorKm,
        reserve_pct: app.reservePct,
      })
      app.setRoute(r); app.setActiveRoute(r.recommended)
      const rec = r.routes?.[r.recommended]
      app.setHighlight(rec?.stops?.map((s) => s.id) || [])
    } catch (x) { setErr(x.message); app.setRoute(null) } finally { setBusy(false) }
  }

  const r = app.route?.routes?.[app.activeRoute]
  const recs = r?.recommendations || app.route?.recommendations || {}
  const disc = app.route?.discovery_summary
  const lookupCharger = (id) => pool.find((x) => x.id === id)

  return (
    <div className="space-y-4 p-4">
      <form onSubmit={plan} className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <div><label className="label" htmlFor="o">From</label><input id="o" list="places" className="field" value={app.origin} onChange={(e) => app.setOrigin(e.target.value)} /></div>
          <div><label className="label" htmlFor="d">To</label><input id="d" list="places" className="field" value={app.destination} onChange={(e) => app.setDestination(e.target.value)} /></div>
        </div>
        <datalist id="places">{PLACES.map((p) => <option key={p} value={p} />)}</datalist>
        <div>
          <label className="label" htmlFor="v">Your car</label>
          <select id="v" className="field" value={app.vehicleId} onChange={(e) => app.setVehicleId(e.target.value)}>
            {app.vehicles.map((v) => <option key={v.id} value={v.id}>{v.name} · {v.battery_kwh} kWh</option>)}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="b">
            Battery now: <b className="text-ink">{app.battery}%</b>
            {veh && <span className="font-normal"> (about {Math.round((app.battery / 100) * veh.battery_kwh / veh.kwh_per_km)} km range)</span>}
          </label>
          <input id="b" type="range" min="5" max="100" step="1" value={app.battery} onChange={(e) => app.setBattery(+e.target.value)} className="w-full accent-ink" />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="label" htmlFor="corr">Corridor: <b className="text-ink">±{app.corridorKm} km</b></label>
            <input id="corr" type="range" min="5" max="30" step="5" value={app.corridorKm} onChange={(e) => app.setCorridorKm(+e.target.value)} className="w-full accent-ink" />
          </div>
          <div>
            <label className="label" htmlFor="resv">Safety reserve: <b className="text-ink">{app.reservePct}%</b></label>
            <input id="resv" type="range" min="5" max="25" step="1" value={app.reservePct} onChange={(e) => app.setReservePct(+e.target.value)} className="w-full accent-ink" />
          </div>
        </div>
        <button className="btn-accent w-full !py-3" disabled={busy}>{busy ? 'Planning road route…' : 'Plan trip & discover chargers'}</button>
      </form>
      {err && <p role="alert" className="rounded-xl bg-hibiscus/10 p-3 text-sm font-semibold text-hibiscus">{err}</p>}

      {app.route && r && (
        <>
          {app.route.routes.length > 1 && (
            <div className="flex gap-2">
              {app.route.routes.map((x) => (
                <button key={x.index} onClick={() => app.setActiveRoute(x.index)} className={`flex-1 rounded-xl border p-2 text-left text-xs ${app.activeRoute === x.index ? 'border-ink bg-ink text-white' : 'border-line bg-white'}`}>
                  <b className="block text-sm">{x.label}{x.index === app.route.recommended ? ' · best' : ''}</b>
                  {x.distance_km} km · {hm(x.total_minutes)}<br />
                  {x.feasible ? `${x.stops.length} stop${x.stops.length === 1 ? '' : 's'}` : 'Not reachable'}
                </button>
              ))}
            </div>
          )}

          <div className={`rounded-2xl p-4 ${r.feasible ? 'bg-ink text-white' : 'bg-hibiscus text-white'}`}>
            <p className="font-display text-2xl font-extrabold leading-tight">
              {r.feasible ? `${app.route.origin.name} to ${app.route.destination.name}` : 'Network gap or insufficient charge'}
            </p>
            <p className="mt-1 text-sm text-white/85">
              {r.distance_km} km · {hm(r.drive_minutes)} driving{r.charge_minutes ? ` + ${hm(r.charge_minutes)} charging` : ''}
            </p>
            {r.feasible ? (
              <p className="mt-2 text-sm">
                Arrive with about <b>{Math.round(r.arrival_soc_pct)}%</b>
                {r.total_cost_inr != null && r.total_cost_inr > 0 ? <> · charging about <b>₹{r.total_cost_inr}</b></> : ' · no charging needed'}
              </p>
            ) : (
              <p className="mt-2 text-sm">{r.problem}. Start with more charge, widen the corridor, or choose a nearer stop.</p>
            )}
          </div>

          {disc && (
            <div className="rounded-2xl border border-line bg-white p-3 text-xs">
              <div className="flex items-center justify-between gap-2">
                <p className="font-bold text-ink">Corridor discovery ({disc.segments_searched} segments, ±{disc.corridor_km} km)</p>
                <button type="button" onClick={() => app.setTab('chargers')} className="font-bold text-[#007a71] hover:underline">
                  View {disc.total_discovered} stations
                </button>
              </div>
              <p className="mt-1 text-ink/70">
                <b>{disc.total_discovered}</b> total · <b>{disc.total_compatible}</b> compatible · <b>{disc.total_available}</b> currently available
              </p>
              {disc.coverage_gaps?.length > 0 && (
                <p className="mt-1.5 rounded-lg bg-marigold/15 px-2.5 py-1.5 font-semibold text-[#8a5d00]">
                  {disc.coverage_gaps[0]}
                </p>
              )}
            </div>
          )}

          {(recs.best_overall || recs.cheapest_compatible || recs.fastest_suitable) && (
            <div className="space-y-1.5 rounded-2xl border border-line bg-white p-3">
              <p className="text-[11px] font-bold uppercase tracking-wide text-ink/60">Recommended for your {veh?.name}</p>
              {[
                ['Best overall', recs.best_overall, 'bg-marigold/20 text-ink'],
                ['Cheapest compatible', recs.cheapest_compatible, 'bg-peacock/15 text-[#007a71]'],
                ['Fastest suitable', recs.fastest_suitable, 'bg-hibiscus/10 text-hibiscus'],
              ].map(([tag, item, badgeCls]) => {
                if (!item) return null
                const full = lookupCharger(item.id) || item
                return (
                  <button key={tag} type="button" onClick={() => onOpen(full)} className="flex w-full items-center justify-between gap-2 rounded-xl bg-mist px-2.5 py-2 text-left text-xs hover:bg-line/60">
                    <div className="min-w-0">
                      <span className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-bold ${badgeCls}`}>{tag}</span>
                      <p className="mt-0.5 truncate font-bold text-ink">{item.name}</p>
                    </div>
                    <div className="shrink-0 text-right">
                      <p className="font-bold text-ink">{item.eff_kw ? `${item.eff_kw} kW` : 'kW n/a'}</p>
                      <p className="text-[11px] text-ink/65">{item.price != null ? `₹${item.price}/kWh` : 'Price n/a'}</p>
                    </div>
                  </button>
                )
              })}
            </div>
          )}

          <ol className="relative space-y-3 border-l-2 border-dashed border-line pl-5">
            {r.stops.map((s, i) => (
              <li key={s.id} className="relative">
                <span className="stop absolute -left-[38px] top-1 !h-7 !w-7 !text-xs">{i + 1}</span>
                <button onClick={() => onOpen(s)} className="w-full rounded-2xl border border-line bg-white p-3 text-left hover:border-ink">
                  <div className="flex items-start justify-between gap-2">
                    <p className="font-bold">{s.name}</p>
                    <span className={`chip shrink-0 ${i === 0 ? '!border-marigold !bg-marigold/20 !text-ink' : ''}`}>
                      {i === 0 ? 'Recommended' : s.charger_type === 'residential' ? 'Residential' : 'Public'}
                    </span>
                  </div>
                  <p className="text-xs text-ink/60">
                    {Math.round(s.along_km)} km along route · {s.detour_km} km detour · {s.connector} {s.eff_kw} kW · {s.price != null ? `₹${s.price}/kWh` : 'Price n/a'}
                  </p>
                  <div className="mt-2"><Battery from={s.arrive_soc_pct} to={s.depart_soc_pct} /></div>
                  <p className="mt-1 text-xs">
                    Arrive <b>{s.arrive_soc_pct}%</b>, charge to <b>{s.depart_soc_pct}%</b> in <b>{hm(s.charge_minutes)}</b>
                    {s.cost_inr != null ? ` · ₹${s.cost_inr}` : ''}
                  </p>
                  <p className="mt-1 text-xs font-bold" style={{ color: '#007a71' }}>
                    {s.bookable ? 'Check slots and book' : 'Unverified external listing'}
                  </p>
                </button>
              </li>
            ))}
            {r.stops.length === 0 && r.feasible && <li className="text-sm text-ink/60">Your battery covers the whole trip with the {app.reservePct}% reserve intact.</li>}
          </ol>

          {app.route.notes.map((n, i) => <p key={i} className="text-xs text-ink/55">{n}</p>)}
        </>
      )}
    </div>
  )
}

function Chargers({ pool, compatOnly, setCompatOnly, onOpen }) {
  const app = useApp()
  const [pageLimit, setPageLimit] = useState(20)

  const shown = useMemo(
    () => pool.filter((c) => matchesFilters(c, app.filters, app.highlight, compatOnly)),
    [pool, app.filters, app.highlight, compatOnly]
  )
  const visible = shown.slice(0, pageLimit)

  return (
    <div className="p-4">
      <div className="flex flex-wrap gap-1.5">
        {[
          ['all', 'All'],
          ['public', 'Public'],
          ['residential', 'Residential'],
          ['community', 'Community'],
          ['unverified_external', 'External'],
        ].map(([k, l]) => (
          <button key={k} onClick={() => app.updateFilters({ category: k })} className={`chip ${app.filters.category === k ? 'chip-on' : ''}`}>{l}</button>
        ))}
        {app.highlight.length > 0 && <button className="chip border-marigold bg-marigold/20" onClick={() => app.setHighlight([])}>Copilot picks ✕</button>}
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {[['all', 'Any speed'], ['DC', 'Fast DC'], ['AC', 'AC']].map(([k, l]) => (
          <button key={k} onClick={() => app.updateFilters({ kind: k })} className={`chip ${app.filters.kind === k ? 'chip-on' : ''}`}>{l}</button>
        ))}
        <button onClick={() => app.updateFilters({ availableOnly: !app.filters.availableOnly })} className={`chip ${app.filters.availableOnly ? '!border-[#16a34a] !bg-[#16a34a] !text-white' : ''}`}>
          Available now
        </button>
        <button onClick={() => setCompatOnly((v) => !v)} className={`chip ${compatOnly ? 'chip-on' : ''}`}>
          Compatible only
        </button>
      </div>

      <div className="mt-2 grid grid-cols-2 gap-2">
        <select aria-label="Filter by connector" className="field !py-1.5 text-xs" value={app.filters.connector} onChange={(e) => app.updateFilters({ connector: e.target.value })}>
          <option value="all">All connectors</option>
          <option value="CCS2">CCS2</option>
          <option value="Type2">Type2</option>
          <option value="CHAdeMO">CHAdeMO</option>
        </select>
        <select aria-label="Filter by price" className="field !py-1.5 text-xs" value={app.filters.maxPrice} onChange={(e) => app.updateFilters({ maxPrice: e.target.value })}>
          <option value="">Any price</option>
          <option value="10">Up to ₹10/kWh</option>
          <option value="16">Up to ₹16/kWh</option>
          <option value="20">Up to ₹20/kWh</option>
        </select>
      </div>

      <p className="mt-2 text-xs text-ink/55">
        Showing {visible.length} of {shown.length} station{shown.length === 1 ? '' : 's'}
        {app.route ? ` along ${app.route.origin.name} → ${app.route.destination.name}` : ''}.
      </p>

      <ul className="mt-3 space-y-2">
        {visible.map((c) => {
          const av = c.availability_status || 'unknown'
          return (
            <li key={c.id}>
              <button onClick={() => onOpen(c)} className="w-full rounded-2xl border border-line bg-white p-3 text-left hover:border-ink">
                <div className="flex items-start justify-between gap-2">
                  <p className="font-bold leading-tight">{c.name}</p>
                  <div className="flex shrink-0 gap-1">
                    <span className={`chip ${av === 'available' ? '!border-peacock !text-[#007a71]' : av === 'occupied' ? '!border-marigold !text-[#8a5d00]' : ''}`}>{av}</span>
                    <span className={`chip ${c.kind === 'DC' ? '!border-hibiscus !text-hibiscus' : '!border-peacock !text-[#007a71]'}`}>{c.kind || 'EV'}</span>
                  </div>
                </div>
                <p className="mt-1 text-xs text-ink/60">
                  {c.city || 'Route corridor'}
                  {c.along_km != null ? ` · ${c.along_km} km along route (${c.off_km} km off)` : c.distance_km != null ? ` · ${c.distance_km} km away` : ''}
                  {` · ${c.connector || 'Connector n/a'}`}
                  {c.eff_kw ? ` · ${c.eff_kw} kW` : c.power_kw ? ` · ${c.power_kw} kW` : ''}
                  {c.price != null ? ` · ₹${c.price}/kWh` : ' · Price n/a'}
                  {c.rating ? ` · ★ ${c.rating}` : ''}
                </p>
              </button>
            </li>
          )
        })}
        {shown.length === 0 && <li className="text-sm text-ink/60">No stations match these filters. Clear a filter or widen the corridor.</li>}
      </ul>

      {shown.length > pageLimit && (
        <button type="button" onClick={() => setPageLimit((n) => n + 20)} className="btn-ghost mt-3 w-full">
          Show more ({shown.length - pageLimit} remaining)
        </button>
      )}
    </div>
  )
}

function Bookings() {
  const app = useApp()
  const [items, setItems] = useState(null)
  const load = () => api.myBookings().then(setItems)
  useEffect(() => { load() }, [app.tick])
  const today = new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
  if (!items) return <p className="p-4 text-sm text-ink/50">Loading…</p>
  if (!items.length) return <p className="p-4 text-sm text-ink/60">No bookings yet. Pick a charger and choose a time, or ask the copilot to book one.</p>
  return (
    <ul className="space-y-2 p-4">
      {items.map((b) => (
        <li key={b.id} className="rounded-2xl border border-line bg-white p-3">
          <div className="flex justify-between gap-2"><p className="font-bold">{b.charger_name}</p>
            <span className={`chip ${b.status === 'confirmed' ? '!border-peacock !text-[#007a71]' : b.status === 'cancelled' ? '!text-ink/40' : ''}`}>{b.status}</span></div>
          <p className="text-xs text-ink/60">{b.date} · {b.start_hour % 12 || 12}:00 {b.start_hour < 12 ? 'AM' : 'PM'} · {b.hours} h · ₹{b.est_cost} est.</p>
          {b.status === 'confirmed' && b.date >= today && (
            <div className="mt-2 flex gap-2"><a className="btn-ghost !py-1" href={api.icsUrl(b.id)}>Add to calendar</a>
              <button className="btn-ghost !py-1 !text-hibiscus" onClick={async () => { await api.cancel(b.id); load() }}>Cancel</button></div>)}
        </li>
      ))}
    </ul>
  )
}

export default function Drive() {
  const app = useApp()
  const [list, setList] = useState([])
  const [sheet, setSheet] = useState(null)
  const [compatOnly, setCompatOnly] = useState(true)

  useEffect(() => { api.chargers({ vehicle_id: app.vehicleId }).then(setList) }, [app.vehicleId, app.tick])

  // Merge route corridor chargers (which include external OCM/OSM stations + route detour metadata) with base network chargers
  const pool = useMemo(() => {
    const byId = new Map()
    if (app.route?.chargers_along_route?.length) {
      app.route.chargers_along_route.forEach((c) => byId.set(c.id, c))
    }
    list.forEach((c) => {
      if (!byId.has(c.id)) byId.set(c.id, c)
    })
    return Array.from(byId.values())
  }, [app.route, list])

  const mapChargers = useMemo(
    () => pool.filter((c) => matchesFilters(c, app.filters, [], false)),
    [pool, app.filters]
  )

  const open = (c) => { setSheet(c); app.setSelected(c) }
  const tabs = [['trip', 'Trip'], ['chargers', `Chargers (${pool.length})`], ['bookings', 'My bookings']]

  return (
    <Shell role="driver">
      <div className="flex h-full flex-col md:flex-row">
        <aside className="relative order-2 flex min-h-0 flex-1 flex-col bg-mist md:order-1 md:w-[430px] md:flex-none md:border-r md:border-line">
          <nav className="flex gap-1 border-b border-line bg-white p-2" role="tablist">
            {tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={app.tab === k} onClick={() => app.setTab(k)} className={`flex-1 rounded-full px-3 py-2 text-sm font-bold ${app.tab === k ? 'bg-ink text-white' : 'text-ink/60 hover:bg-mist'}`}>{l}</button>)}
          </nav>
          <div className="scroll-thin min-h-0 flex-1 overflow-y-auto">
            {app.tab === 'trip' && <Trip pool={pool} onOpen={open} />}
            {app.tab === 'chargers' && <Chargers pool={pool} compatOnly={compatOnly} setCompatOnly={setCompatOnly} onOpen={open} />}
            {app.tab === 'bookings' && <Bookings />}
          </div>
          {sheet && <ChargerSheet key={sheet.id} charger={sheet} onClose={() => { setSheet(null); app.setSelected(null) }} />}
        </aside>
        <div className="order-1 h-[44vh] md:order-2 md:h-auto md:flex-1">
          <MapView
            chargers={mapChargers}
            highlight={app.highlight}
            selectedId={sheet?.id}
            onSelect={open}
            route={app.route}
            activeRoute={app.activeRoute}
            focus={sheet}
            filters={app.filters}
            onFilterChange={app.updateFilters}
          />
        </div>
      </div>
      <Copilot />
    </Shell>
  )
}
