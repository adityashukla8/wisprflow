import { Link } from 'react-router-dom'
export default function Home() {
  return (
    <div className="home">
      <h1>ResQOS</h1>
      <p>One voice system from the first call to the hospital bed.</p>
      <div className="home-links">
        <Link to="/caller">Caller phone</Link>
        <Link to="/crew">Ambulance tablet</Link>
        <Link to="/hospital">Hospital ER desk</Link>
      </div>
    </div>
  )
}
