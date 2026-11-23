import HealthStatus from "./HealthStatus";
import HomeHeader from "./HomeHeader";
import RecentRing from "./RecentRing";
import ServerCard from "./ServerCard";

// Home: what's real so far. Each glass surface rises on its own (see Rise.tsx).
export default function Home() {
  return (
    <div className="stage scrolls">
      <HomeHeader />
      <div className="home-grid">
        <HealthStatus />
        <RecentRing />
        <ServerCard />
      </div>
    </div>
  );
}
