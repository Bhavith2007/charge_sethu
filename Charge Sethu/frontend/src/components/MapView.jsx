import { useCallback, useEffect, useRef, useState } from 'react'
import maplibregl from 'maplibre-gl'

const STYLE = {
  version: 8,
  sources: { osm: { type: 'raster', tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: 19, attribution: '© OpenStreetMap contributors' } },
  layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
}

const el = (cls, html = '') => {
  const d = document.createElement('div')
  d.className = cls
  if (html) d.innerHTML = html
  return d
}

const hm = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`)

function sliceCoords(coords, progress) {
  if (!coords?.length) return []
  if (coords.length === 1 || progress >= 1) return coords
  if (progress <= 0) return [coords[0], coords[0]]
  const exact = progress * (coords.length - 1)
  const idx = Math.floor(exact)
  const frac = exact - idx
  const out = coords.slice(0, idx + 1)
  if (idx + 1 < coords.length) {
    const [x1, y1] = coords[idx]
    const [x2, y2] = coords[idx + 1]
    out.push([x1 + (x2 - x1) * frac, y1 + (y2 - y1) * frac])
  }
  return out
}

function buildCumDist(coords) {
  const cum = [0]
  for (let i = 1; i < coords.length; i += 1) {
    const dx = coords[i][0] - coords[i - 1][0]
    const dy = coords[i][1] - coords[i - 1][1]
    cum.push(cum[i - 1] + Math.hypot(dx, dy))
  }
  return cum
}

function pointAtProgress(coords, cum, t) {
  if (!coords?.length) return null
  if (coords.length === 1) return { lngLat: coords[0], angle: 0 }
  const total = cum[cum.length - 1] || 1
  const target = Math.max(0, Math.min(1, t)) * total
  let lo = 0
  let hi = cum.length - 1
  while (lo < hi - 1) {
    const mid = (lo + hi) >> 1
    if (cum[mid] <= target) lo = mid
    else hi = mid
  }
  const segLen = cum[hi] - cum[lo] || 1
  const frac = (target - cum[lo]) / segLen
  const [x1, y1] = coords[lo]
  const [x2, y2] = coords[hi]
  const lng = x1 + (x2 - x1) * frac
  const lat = y1 + (y2 - y1) * frac
  const angle = (Math.atan2(x2 - x1, y2 - y1) * 180) / Math.PI
  return { lngLat: [lng, lat], angle }
}

function clusterStations(chargers, m, priorityIds) {
  if (!m || !chargers.length) return []
  const zoom = m.getZoom()
  if (zoom >= 11.8 || chargers.length <= 8) {
    return chargers.map((c) => ({ type: 'single', charger: c, lng: c.lng, lat: c.lat }))
  }
  const radiusPx = 44
  const clusters = []
  for (const c of chargers) {
    const isPriority = priorityIds.has(c.id)
    const pt = m.project([c.lng, c.lat])
    if (isPriority) {
      clusters.push({ type: 'single', charger: c, lng: c.lng, lat: c.lat })
      continue
    }
    let matched = null
    for (const cl of clusters) {
      if (cl.type !== 'cluster' && cl.priority) continue
      const dx = cl.px.x - pt.x
      const dy = cl.px.y - pt.y
      if (dx * dx + dy * dy <= radiusPx * radiusPx) {
        matched = cl
        break
      }
    }
    if (!matched) {
      clusters.push({ type: 'single', charger: c, lng: c.lng, lat: c.lat, px: pt, priority: false, items: [c] })
    } else {
      matched.type = 'cluster'
      matched.items.push(c)
      const n = matched.items.length
      matched.lat = matched.items.reduce((s, x) => s + x.lat, 0) / n
      matched.lng = matched.items.reduce((s, x) => s + x.lng, 0) / n
    }
  }
  return clusters
}

export default function MapView({ chargers = [], highlight = [], selectedId, onSelect, route, activeRoute = 0, onPick, pick, focus, filters, onFilterChange }) {
  const box = useRef(null)
  const map = useRef(null)
  const markers = useRef([])
  const extra = useRef([])
  const evMarker = useRef(null)
  const pickMarker = useRef(null)
  const routeLayers = useRef([])
  const routeSources = useRef([])
  const drawRaf = useRef(null)
  const evRaf = useRef(null)
  const [ready, setReady] = useState(false)
  const [demoDrive, setDemoDrive] = useState(true)
  const [zoomTick, setZoomTick] = useState(0)
  const pickCb = useRef(onPick)
  pickCb.current = onPick
  const selectCb = useRef(onSelect)
  selectCb.current = onSelect

  useEffect(() => {
    const m = new maplibregl.Map({ container: box.current, style: STYLE, center: [77.2, 11.1], zoom: 7.2, attributionControl: { compact: true } })
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right')
    m.on('load', () => setReady(true))
    m.on('zoomend', () => setZoomTick((t) => t + 1))
    m.on('moveend', () => setZoomTick((t) => t + 1))
    m.on('click', (e) => pickCb.current && pickCb.current({ lat: +e.lngLat.lat.toFixed(5), lng: +e.lngLat.lng.toFixed(5) }))
    map.current = m
    const ro = new ResizeObserver(() => m.resize())
    ro.observe(box.current)
    return () => { ro.disconnect(); m.remove(); map.current = null }
  }, [])

  const renderMarkers = useCallback(() => {
    if (!ready || !map.current) return
    const m = map.current
    markers.current.forEach((x) => x.remove())
    markers.current = []

    const stopIds = new Set((route?.routes?.[activeRoute]?.stops || []).map((s) => s.id))
    const rec = route?.recommendations || route?.routes?.[activeRoute]?.recommendations || {}
    const recIds = new Set([rec.best_overall?.id, rec.cheapest_compatible?.id, rec.fastest_suitable?.id].filter(Boolean))
    const priorityIds = new Set([...highlight, ...stopIds, ...recIds, ...(selectedId ? [selectedId] : [])])
    const hasHl = highlight.length > 0

    const clustered = clusterStations(chargers, m, priorityIds)
    markers.current = clustered.map((entry) => {
      if (entry.type === 'cluster') {
        const count = entry.items.length
        const node = el('cluster-pin', `<span>${count}</span>`)
        node.title = `${count} charging stations in this area — click to zoom in`
        node.addEventListener('click', (e) => {
          e.stopPropagation()
          m.flyTo({ center: [entry.lng, entry.lat], zoom: Math.min(14, m.getZoom() + 2.3), duration: 600, essential: true })
        })
        return new maplibregl.Marker({ element: node }).setLngLat([entry.lng, entry.lat]).addTo(m)
      }

      const c = entry.charger
      const isHl = highlight.includes(c.id) || stopIds.has(c.id) || recIds.has(c.id)
      const cat = c.category || (c.source === 'ocm' || c.source === 'osm' ? 'unverified_external' : c.source === 'community' ? 'verified_residential' : 'public_commercial')
      const typeCls = cat === 'unverified_external'
        ? 'ocm'
        : cat === 'verified_residential'
          ? 'res'
          : cat === 'community'
            ? 'comm'
            : c.kind === 'DC' ? 'dc' : 'ac'
      const cls = `pin ${typeCls} ${hasHl && !isHl ? 'dim' : ''} ${isHl ? 'hl' : ''} ${selectedId === c.id ? 'sel' : ''}`
      const glyph = cat === 'unverified_external' ? '?' : cat === 'verified_residential' ? '⌂' : cat === 'community' ? '◎' : c.kind === 'DC' ? '⚡' : '●'
      const avail = c.availability_status || 'unknown'
      const node = el(cls, `<span>${glyph}</span><i class="pin-avail ${avail}"></i>`)
      const priceTxt = c.price != null ? `₹${c.price}/kWh` : 'Price unavailable'
      node.title = `${c.name} · ${c.connector || 'Unknown connector'} ${c.power_kw ? `${c.power_kw} kW` : ''} · ${priceTxt} · ${avail}`
      node.addEventListener('click', (e) => { e.stopPropagation(); selectCb.current && selectCb.current(c) })
      return new maplibregl.Marker({ element: node }).setLngLat([c.lng, c.lat]).addTo(m)
    })
  }, [chargers, highlight, selectedId, route, activeRoute, ready, zoomTick])

  useEffect(() => {
    renderMarkers()
  }, [renderMarkers])

  // Fit bounds to highlighted chargers when no route is active
  useEffect(() => {
    if (!ready || route || !highlight.length || !chargers.length) return
    const pts = chargers.filter((c) => highlight.includes(c.id))
    if (!pts.length) return
    if (pts.length === 1) {
      map.current.flyTo({ center: [pts[0].lng, pts[0].lat], zoom: 11.8, duration: 750, essential: true })
      return
    }
    const b = new maplibregl.LngLatBounds()
    pts.forEach((p) => b.extend([p.lng, p.lat]))
    map.current.fitBounds(b, { padding: { top: 90, bottom: 70, left: 60, right: 60 }, duration: 850, maxZoom: 12 })
  }, [highlight, chargers, route, ready])

  // Route lines, animated drawing, origin/destination markers, and stop pins
  useEffect(() => {
    if (!ready) return
    const m = map.current
    if (drawRaf.current) { cancelAnimationFrame(drawRaf.current); drawRaf.current = null }
    routeLayers.current.forEach((id) => { if (m.getLayer(id)) m.removeLayer(id) })
    routeSources.current.forEach((id) => { if (m.getSource(id)) m.removeSource(id) })
    routeLayers.current = []
    routeSources.current = []
    extra.current.forEach((x) => x.remove())
    extra.current = []
    if (!route) return

    const order = route.routes.map((r) => r.index).sort((a, b) => (a === activeRoute) - (b === activeRoute))
    order.forEach((i) => {
      const r = route.routes[i]
      const on = i === activeRoute
      const srcId = `route-src-${i}`
      if (!on) {
        const lid = `route-${i}`
        m.addSource(srcId, { type: 'geojson', data: { type: 'Feature', geometry: { type: 'LineString', coordinates: r.coords } } })
        m.addLayer({
          id: lid, type: 'line', source: srcId,
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: { 'line-color': '#8d80b8', 'line-width': 4, 'line-opacity': 0.5, 'line-dasharray': [1.5, 1.5] },
        })
        routeSources.current.push(srcId)
        routeLayers.current.push(lid)
      } else {
        const casingId = `route-casing-${i}`
        const lid = `route-${i}`
        m.addSource(srcId, { type: 'geojson', data: { type: 'Feature', geometry: { type: 'LineString', coordinates: sliceCoords(r.coords, 0.02) } } })
        m.addLayer({
          id: casingId, type: 'line', source: srcId,
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: { 'line-color': '#ffffff', 'line-width': 9, 'line-opacity': 0.88 },
        })
        m.addLayer({
          id: lid, type: 'line', source: srcId,
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: {
            'line-color': !route.is_navigable_road_route ? '#f59e0b' : (r.feasible ? '#1B1038' : '#FF2E7E'),
            'line-width': 5.5,
            'line-opacity': 0.96,
            ...(!route.is_navigable_road_route ? { 'line-dasharray': [2, 2] } : {}),
          },
        })
        routeSources.current.push(srcId)
        routeLayers.current.push(casingId, lid)

        const startTs = performance.now()
        const duration = 750
        const step = (now) => {
          const prog = Math.min(1, (now - startTs) / duration)
          const eased = 1 - Math.pow(1 - prog, 3)
          const src = m.getSource(srcId)
          if (src) {
            src.setData({ type: 'Feature', geometry: { type: 'LineString', coordinates: sliceCoords(r.coords, eased) } })
          }
          if (prog < 1) drawRaf.current = requestAnimationFrame(step)
        }
        drawRaf.current = requestAnimationFrame(step)
      }
    })

    const a = route.routes[activeRoute]
    const originNode = el('endpoint endpoint-origin', '<span>A</span>')
    originNode.title = `Start: ${route.origin.name} (${route.origin.lat.toFixed(4)}, ${route.origin.lng.toFixed(4)})`
    extra.current.push(new maplibregl.Marker({ element: originNode }).setLngLat([route.origin.lng, route.origin.lat]).addTo(m))

    const destNode = el('endpoint endpoint-dest', '<span>B</span>')
    destNode.title = `Destination: ${route.destination.name} (${route.destination.lat.toFixed(4)}, ${route.destination.lng.toFixed(4)})`
    extra.current.push(new maplibregl.Marker({ element: destNode }).setLngLat([route.destination.lng, route.destination.lat]).addTo(m))

    a.stops.forEach((s, i) => {
      const n = el(`stop stop-pulse ${i === 0 ? 'stop-rec' : ''}`, `<span>${i + 1}</span>`)
      const costStr = s.cost_inr != null ? `, ₹${s.cost_inr}` : ''
      n.title = `${i === 0 ? 'Recommended stop: ' : ''}${s.name} · Arrive ${s.arrive_soc_pct}% → ${s.depart_soc_pct}% (${hm(s.charge_minutes)}${costStr})`
      n.style.cursor = 'pointer'
      n.addEventListener('click', (e) => { e.stopPropagation(); selectCb.current && selectCb.current(s) })
      extra.current.push(new maplibregl.Marker({ element: n }).setLngLat([s.lng, s.lat]).addTo(m))
    })

    const b = new maplibregl.LngLatBounds()
    b.extend([route.origin.lng, route.origin.lat])
    b.extend([route.destination.lng, route.destination.lat])
    a.coords.forEach((c) => b.extend(c))
    a.stops.forEach((s) => b.extend([s.lng, s.lat]))
    m.fitBounds(b, { padding: { top: 120, bottom: 72, left: 60, right: 60 }, duration: 950, maxZoom: 12 })

    return () => {
      if (drawRaf.current) { cancelAnimationFrame(drawRaf.current); drawRaf.current = null }
    }
  }, [route, activeRoute, ready])

  // Animated EV marker along actual road geometry
  useEffect(() => {
    if (evRaf.current) { cancelAnimationFrame(evRaf.current); evRaf.current = null }
    evMarker.current?.remove()
    evMarker.current = null
    if (!ready || !route || !demoDrive || !route.is_navigable_road_route) return
    const a = route.routes?.[activeRoute]
    if (!a?.coords || a.coords.length < 2) return

    const cum = buildCumDist(a.coords)
    const carEl = el('ev-marker', '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M12 2L19 21l-7-4-7 4 7-19z"/></svg>')
    carEl.title = 'Demo EV vehicle along route'
    const mk = new maplibregl.Marker({ element: carEl }).setLngLat(a.coords[0]).addTo(map.current)
    evMarker.current = mk

    const travelMs = 11000
    const pauseMs = 1500
    const cycleMs = travelMs + pauseMs
    const startTs = performance.now()
    const tick = (now) => {
      const elapsed = (now - startTs) % cycleMs
      const prog = Math.min(1, elapsed / travelMs)
      const pt = pointAtProgress(a.coords, cum, prog)
      if (pt) {
        mk.setLngLat(pt.lngLat)
        if (carEl.firstChild) carEl.firstChild.style.transform = `rotate(${Math.round(pt.angle)}deg)`
      }
      evRaf.current = requestAnimationFrame(tick)
    }
    evRaf.current = requestAnimationFrame(tick)

    return () => {
      if (evRaf.current) { cancelAnimationFrame(evRaf.current); evRaf.current = null }
      mk.remove()
      evMarker.current = null
    }
  }, [route, activeRoute, demoDrive, ready])

  // Fly to a focused charger
  useEffect(() => {
    if (ready && focus) map.current.flyTo({ center: [focus.lng, focus.lat], zoom: Math.max(map.current.getZoom(), 12), duration: 700, essential: true })
  }, [focus, ready])

  // Host: placement marker
  useEffect(() => {
    if (!ready) return
    pickMarker.current?.remove()
    pickMarker.current = null
    if (pick && pick.lat) pickMarker.current = new maplibregl.Marker({ element: el('stop', '+') }).setLngLat([pick.lng, pick.lat]).addTo(map.current)
  }, [pick, ready])

  const active = route?.routes?.[activeRoute]
  const disc = route?.discovery_summary
  const topStop = active?.stops?.[0] || route?.recommendations?.best_overall

  return (
    <div className="relative h-full w-full">
      <div ref={box} className="h-full w-full" role="application" aria-label="Map of charging stations" />

      {route && active && (
        <div className="pointer-events-auto absolute left-3 top-3 z-10 max-w-[calc(100%-24px)] sm:max-w-[440px] rounded-2xl border border-line bg-white/95 px-3.5 py-2.5 shadow-lg backdrop-blur-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-display text-sm font-extrabold text-ink">
              {route.origin.name} → {route.destination.name}
            </p>
            <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${active.feasible ? 'bg-peacock/15 text-[#007a71]' : 'bg-hibiscus/15 text-hibiscus'}`}>
              {active.feasible ? `Arrive ${Math.round(active.arrival_soc_pct)}%` : 'Insufficient range'}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-ink/80">
            <b>{active.distance_km} km</b> · {hm(active.drive_minutes)} driving
            {active.charge_minutes > 0 ? ` + ${hm(active.charge_minutes)} charging` : ''}
            {active.total_cost_inr != null && active.total_cost_inr > 0 ? ` · est. ₹${active.total_cost_inr}` : ''}
          </p>
          {disc && (
            <p className="mt-1 text-[11px] text-ink/70">
              Corridor ({disc.corridor_km} km): <b>{disc.total_discovered}</b> found · <b>{disc.total_compatible}</b> compatible · <b>{disc.total_available}</b> available
              {topStop ? ` · Rec: ${topStop.name}` : ''}
            </p>
          )}
          {!route.is_navigable_road_route && (
            <p className="mt-1 rounded-lg bg-marigold/20 px-2 py-1 text-[11px] font-semibold text-[#8a5d00]">
              Routing service unreachable — showing straight-line fallback, not a navigable road route.
            </p>
          )}
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px]">
            <span className="text-ink/55">
              {route.source === 'osrm' ? 'Live OSRM road route' : route.source === 'google_routes' ? 'Google Routes API' : 'Straight-line fallback'}
            </span>
            {route.is_navigable_road_route && (
              <button
                type="button"
                onClick={() => setDemoDrive((v) => !v)}
                className="rounded-full border border-line bg-mist px-2 py-0.5 font-semibold text-ink hover:border-ink"
              >
                {demoDrive ? 'Pause EV demo' : 'Animate EV'}
              </button>
            )}
          </div>
        </div>
      )}

      {filters && onFilterChange && (
        <div className="pointer-events-auto absolute right-3 top-3 z-10 hidden flex-wrap gap-1 rounded-full border border-line bg-white/95 p-1 shadow-sm backdrop-blur-sm lg:flex">
          {[
            ['all', 'All'],
            ['public', 'Public'],
            ['residential', 'Residential'],
          ].map(([k, lbl]) => (
            <button
              key={k}
              type="button"
              onClick={() => onFilterChange({ category: k })}
              className={`rounded-full px-2.5 py-1 text-[11px] font-bold transition ${filters.category === k ? 'bg-ink text-white' : 'text-ink/70 hover:bg-mist'}`}
            >
              {lbl}
            </button>
          ))}
          <button
            type="button"
            onClick={() => onFilterChange({ availableOnly: !filters.availableOnly })}
            className={`rounded-full px-2.5 py-1 text-[11px] font-bold transition ${filters.availableOnly ? 'bg-[#16a34a] text-white' : 'text-ink/70 hover:bg-mist'}`}
          >
            Available
          </button>
          <button
            type="button"
            onClick={() => onFilterChange({ kind: filters.kind === 'DC' ? 'all' : 'DC' })}
            className={`rounded-full px-2.5 py-1 text-[11px] font-bold transition ${filters.kind === 'DC' ? 'bg-hibiscus text-white' : 'text-ink/70 hover:bg-mist'}`}
          >
            Fast DC
          </button>
        </div>
      )}

      {chargers.length > 0 && (
        <div className="pointer-events-none absolute bottom-3 left-3 z-10 hidden flex-wrap items-center gap-2.5 rounded-full border border-line bg-white/92 px-3 py-1.5 text-[11px] font-semibold text-ink shadow-sm backdrop-blur-sm sm:flex">
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-[#059669]" /> Residential</span>
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-[#0284c7]" /> Community</span>
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-[#FF2E7E]" /> Public DC</span>
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-[#00A99D]" /> Public AC</span>
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full border border-dashed border-slate-600 bg-slate-100" /> External</span>
          {route && <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full border border-ink bg-[#FFB400]" /> Stop</span>}
        </div>
      )}
    </div>
  )
}
