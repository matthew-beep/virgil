import HealthStatus from "./HealthStatus";
import Sidebar from "./Sidebar";

// The dashboard. Just system health for now.
export default function Dashboard() {
  return (
    <main>
      <Sidebar />
      <section className="card dashboard">
        <header className="chat-head">
          <span className="chat-title">Dashboard</span>
        </header>
        <div className="dash-body">
          <div className="dash-panel">
            <h2 className="dash-panel-title">System health</h2>
            <HealthStatus />
          </div>
        </div>
      </section>
    </main>
  );
}
