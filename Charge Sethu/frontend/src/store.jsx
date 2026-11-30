import { createContext, useContext, useEffect, useState, useCallback } from 'react'
import { api, tokenStore } from './api'

const Ctx = createContext(null)
export const useApp = () => useContext(Ctx)

const DEFAULT_FILTERS = {
  category: 'all', // all | public | residential | community | unverified_external
  kind: 'all', // all | DC | AC
  connector: 'all', // all | CCS2 | Type2 | CHAdeMO
  availableOnly: false,
  maxPrice: '',
}

export function Providers({ children }) {
  const [user, setUser] = useState(null)
  const [booting, setBooting] = useState(true)
  const [health, setHealth] = useState(null)
  const [vehicles, setVehicles] = useState([])
  // drive-page state shared with the copilot and map
  const [vehicleId, setVehicleId] = useState('nexon')
  const [battery, setBattery] = useState(60)
  const [origin, setOrigin] = useState('Coimbatore')
  const [destination, setDestination] = useState('Ooty')
  const [corridorKm, setCorridorKm] = useState(15)
  const [reservePct, setReservePct] = useState(10)
  const [filters, setFilters] = useState(DEFAULT_FILTERS)
  const [tab, setTab] = useState('trip')
  const [route, setRoute] = useState(null)
  const [activeRoute, setActiveRoute] = useState(0)
  const [highlight, setHighlight] = useState([])
  const [selected, setSelected] = useState(null)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    api.health().then((h) => {
      setHealth(h)
      if (h?.default_corridor_km) setCorridorKm(h.default_corridor_km)
      if (h?.default_reserve_pct) setReservePct(h.default_reserve_pct)
    }).catch(() => setHealth({ ok: false }))
    api.vehicles().then(setVehicles).catch(() => {})
    if (tokenStore.get()) api.me().then(setUser).catch(() => tokenStore.clear()).finally(() => setBooting(false))
    else setBooting(false)
  }, [])

  const login = useCallback(async (id) => {
    const r = await api.login(id)
    tokenStore.set(r.token)
    setUser(r.user)
    return r.user
  }, [])
  const logout = useCallback(() => {
    tokenStore.clear()
    setUser(null)
    setRoute(null)
    setHighlight([])
    setSelected(null)
    setFilters(DEFAULT_FILTERS)
  }, [])
  const refresh = useCallback(() => setTick((t) => t + 1), [])
  const updateFilters = useCallback((patch) => setFilters((prev) => ({ ...prev, ...patch })), [])
  const resetFilters = useCallback(() => setFilters(DEFAULT_FILTERS), [])

  const applyActions = useCallback((actions = []) => {
    const hasRoute = actions.some((a) => a.type === 'route')
    actions.forEach((a) => {
      if (a.type === 'set_trip') {
        if (a.origin) setOrigin(a.origin)
        if (a.destination) setDestination(a.destination)
        if (a.battery !== undefined && a.battery !== null) setBattery(Number(a.battery))
        if (a.vehicle_id) setVehicleId(a.vehicle_id)
        if (a.corridor_km !== undefined && a.corridor_km !== null) setCorridorKm(Number(a.corridor_km))
        if (a.reserve_pct !== undefined && a.reserve_pct !== null) setReservePct(Number(a.reserve_pct))
      } else if (a.type === 'set_filters' && a.filters) {
        const f = a.filters
        setFilters((prev) => ({
          ...prev,
          ...(f.category ? { category: f.category === 'verified_residential' ? 'residential' : f.category === 'public_commercial' ? 'public' : f.category } : {}),
          ...(f.kind ? { kind: f.kind } : {}),
          ...(f.connector ? { connector: f.connector } : {}),
          ...(f.availableOnly !== undefined ? { availableOnly: Boolean(f.availableOnly) } : {}),
          ...(f.maxPrice !== undefined ? { maxPrice: f.maxPrice } : {}),
        }))
        if (f.corridorKm !== undefined) setCorridorKm(Number(f.corridorKm))
      } else if (a.type === 'route') {
        setRoute(a.result)
        setActiveRoute(a.result.recommended)
        if (a.result?.origin?.name) setOrigin(a.result.origin.name)
        if (a.result?.destination?.name) setDestination(a.result.destination.name)
        if (a.result?.start_soc_pct !== undefined) setBattery(Number(a.result.start_soc_pct))
        setTab('trip')
        setHighlight(Array.isArray(a.highlight_ids) ? a.highlight_ids : [])
      } else if (a.type === 'show_chargers') {
        setHighlight(a.ids || [])
        if (!a.keep_tab && !hasRoute) setTab('chargers')
      } else if (a.type === 'select_charger' && a.charger) {
        setSelected(a.charger)
      } else if (a.type === 'booked' || a.type === 'refresh') refresh()
    })
  }, [refresh])

  const value = {
    user, booting, login, logout, health, vehicles,
    vehicleId, setVehicleId, battery, setBattery, origin, setOrigin, destination, setDestination,
    corridorKm, setCorridorKm, reservePct, setReservePct, filters, setFilters, updateFilters, resetFilters,
    tab, setTab, route, setRoute, activeRoute, setActiveRoute, highlight, setHighlight,
    selected, setSelected, tick, refresh, applyActions,
  }
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
