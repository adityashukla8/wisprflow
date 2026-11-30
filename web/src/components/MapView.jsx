import { useEffect, useRef } from 'react'
import L from 'leaflet'

const icon = (cls, html = '') => L.divIcon({ className: '', html: `<div class="mk ${cls}">${html}</div>`, iconSize: [0, 0] })

// Generic live map: GPS circle, candidate pins, final pin, ambulance + route, hospitals.
export default function MapView({ gps, candidates = [], pin, unit, hospitals = [], destination, follow = 'auto', compact }) {
  const el = useRef(null), map = useRef(null), layer = useRef(null), lastFit = useRef('')
  useEffect(() => {
    map.current = L.map(el.current, { zoomControl: !compact, attributionControl: true }).setView([18.32, 78.34], 11)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, className: 'osm-tiles', attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map.current)
    layer.current = L.layerGroup().addTo(map.current)
    return () => map.current.remove()
  }, [])

  useEffect(() => {
    const g = layer.current
    g.clearLayers()
    const pts = []
    if (gps) { L.circle([gps.lat, gps.lon], { radius: gps.accuracy || 500, color: '#3b82f6', weight: 1, fillOpacity: 0.08 }).addTo(g); pts.push([gps.lat, gps.lon]) }
    if (!pin) candidates.forEach((c, i) => {
      L.marker([c.lat, c.lon], { icon: icon('cand', i + 1) }).bindTooltip(`${c.label}<br/>${(c.matched || []).map(m => `“${m.said}” → ${m.poi}`).join('<br/>')}`).addTo(g)
      pts.push([c.lat, c.lon])
    })
    if (pin) { L.marker([pin.lat, pin.lon], { icon: icon('pin') }).bindTooltip(`Patient · near ${pin.label}`).addTo(g); pts.push([pin.lat, pin.lon]) }
    hospitals.forEach(h => {
      L.marker([h.lat, h.lon], { icon: icon('hosp ' + (h.status || ''), 'H') }).bindTooltip(`${h.name}${h.status ? ' · ' + h.status : ''}`).addTo(g)
    })
    if (destination) pts.push([destination.lat, destination.lon])
    if (unit) {
      if (unit.route?.length) L.polyline(unit.route, { color: '#e11d48', weight: 4, opacity: 0.75 }).addTo(g)
      L.marker([unit.lat, unit.lon], { icon: icon('amb', '🚑'), zIndexOffset: 1000 }).addTo(g)
      pts.push([unit.lat, unit.lon])
    }
    const key = JSON.stringify([!!gps, candidates.map(c => c.id), pin?.lat, unit?.id, unit?.leg, destination?.id])
    if (pts.length && key !== lastFit.current) {
      lastFit.current = key
      if (pts.length === 1) map.current.setView(pts[0], 15)
      else map.current.fitBounds(L.latLngBounds(pts).pad(0.25), { maxZoom: 15 })
    }
  }, [gps, candidates, pin, unit, hospitals, destination])

  return <div ref={el} className="map" />
}
