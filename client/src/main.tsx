import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Routes, Route } from 'react-router-dom'
import './index.css'
import App from './App.tsx'
import SessionDashboard from './pages/SessionDashboard.tsx'
import PolicyDashboard from './pages/PolicyDashboard.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<App />} />
        <Route path="/dashboard" element={<SessionDashboard />} />
        <Route path="/policy-dashboard" element={<PolicyDashboard />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
)

