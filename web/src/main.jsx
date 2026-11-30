import React from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Routes, Route } from 'react-router-dom'
import 'leaflet/dist/leaflet.css'
import './styles.css'
import Home from './pages/Home.jsx'
import Caller from './pages/Caller.jsx'
import Crew from './pages/Crew.jsx'
import Hospital from './pages/Hospital.jsx'

createRoot(document.getElementById('root')).render(
  <BrowserRouter>
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/caller" element={<Caller />} />
      <Route path="/crew" element={<Crew />} />
      <Route path="/hospital" element={<Hospital />} />
    </Routes>
  </BrowserRouter>
)
