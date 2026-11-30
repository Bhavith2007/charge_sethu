import { Navigate, Route, Routes } from 'react-router-dom'
import { useApp } from './store'
import Landing from './pages/Landing'
import Login from './pages/Login'
import Drive from './pages/Drive'
import Host from './pages/Host'
import Admin from './pages/Admin'

function Guard({ role, children }) {
  const { user, booting } = useApp()
  if (booting) return <p className="p-8 text-sm">Loading…</p>
  if (!user || user.role !== role) return <Navigate to={`/login/${role}`} replace />
  return children
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/login/:portal" element={<Login />} />
      <Route path="/drive" element={<Guard role="driver"><Drive /></Guard>} />
      <Route path="/host" element={<Guard role="host"><Host /></Guard>} />
      <Route path="/admin" element={<Guard role="admin"><Admin /></Guard>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
