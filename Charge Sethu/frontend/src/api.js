const BASE = import.meta.env.VITE_API_BASE || ''
export const tokenStore = {
  get: () => localStorage.getItem('np_token'),
  set: (t) => localStorage.setItem('np_token', t),
  clear: () => localStorage.removeItem('np_token'),
}

async function req(path, { method = 'GET', body } = {}) {
  const t = tokenStore.get()
  const r = await fetch(`${BASE}/api${path}`, {
    method,
    headers: { 'Content-Type': 'application/json', ...(t ? { Authorization: `Bearer ${t}` } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!r.ok) {
    const e = await r.json().catch(() => ({}))
    const d = e.detail
    const err = new Error((d && d.message) || (typeof d === 'string' ? d : r.statusText))
    err.status = r.status
    err.detail = d
    throw err
  }
  return r.json()
}

const qs = (o) => {
  const p = new URLSearchParams()
  Object.entries(o || {}).forEach(([k, v]) => v !== undefined && v !== null && v !== '' && p.set(k, v))
  const s = p.toString()
  return s ? `?${s}` : ''
}

export const api = {
  health: () => req('/health'),
  vehicles: () => req('/vehicles'),
  demoUsers: () => req('/demo-users'),
  login: (user_id) => req('/login', { method: 'POST', body: { user_id } }),
  register: (name, role) => req('/register', { method: 'POST', body: { name, role } }),
  me: () => req('/me'),
  chargers: (o) => req(`/chargers${qs(o)}`),
  discover: (o) => req(`/chargers/discover${qs(o)}`),
  geocode: (q) => req(`/geocode${qs({ q })}`),
  slots: (id, date) => req(`/chargers/${id}/slots${qs({ date })}`),
  plan: (b) => req('/route/plan', { method: 'POST', body: b }),
  book: (b) => req('/bookings', { method: 'POST', body: b }),
  myBookings: () => req('/bookings/mine'),
  cancel: (id) => req(`/bookings/${id}/cancel`, { method: 'POST' }),
  icsUrl: (id) => `${BASE}/api/bookings/${id}/ics?t=${encodeURIComponent(tokenStore.get() || '')}`,
  hostOverview: () => req('/host/overview'),
  hostBookings: () => req('/host/bookings'),
  addCharger: (b) => req('/host/chargers', { method: 'POST', body: b }),
  patchCharger: (id, b) => req(`/host/chargers/${id}`, { method: 'PATCH', body: b }),
  adminOverview: () => req('/admin/overview'),
  adminChargers: () => req('/admin/chargers'),
  adminBookings: () => req('/admin/bookings'),
  adminStatus: (id, status) => req(`/admin/chargers/${id}/status`, { method: 'POST', body: { status } }),
  copilot: (b) => req('/copilot', { method: 'POST', body: b }),
}
