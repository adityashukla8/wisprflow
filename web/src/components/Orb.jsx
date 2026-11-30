export default function Orb({ state, level = 0, speaking }) {
  const s = 1 + Math.min(level * 6, 0.35)
  return (
    <div className={`orb ${state} ${speaking ? 'speaking' : ''}`}>
      <div className="orb-ring" style={{ transform: `scale(${speaking ? 1.12 : s})` }} />
      <div className="orb-core" />
    </div>
  )
}
