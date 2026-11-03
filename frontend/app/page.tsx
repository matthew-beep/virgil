import HealthStatus from "./HealthStatus";

// Home. Just system health for now.
export default function Home() {
  return (
    <section className="card dashboard">
      <header className="chat-head">
        <span className="chat-title">Home</span>
      </header>
      <div className="dash-body">
        <section className="dash-panel" aria-labelledby="system-health">
          <h2 className="dash-panel-title" id="system-health">
            System health
          </h2>
          <HealthStatus />
        </section>
      </div>
    </section>
  );
}
