"use client";

import { useEffect } from "react";

import { useMonitorFeed } from "@/hooks/useMonitorFeed";
import { useTurns } from "@/hooks/useTurns";

import HealthStatus from "./HealthStatus";
import HomeHeader from "./HomeHeader";
import HomeIssues from "./HomeIssues";
import HomeNow from "./HomeNow";
import HomeTurns from "./HomeTurns";
import RecentRing from "./RecentRing";
import ServerCard from "./ServerCard";

// Wait this long after the feed's last step before refetching the turns, so a
// burst of steps is one request (as the turn view does).
const SETTLE_MS = 400;

// Home: what's running now, the latest turns, and the rest. Its one Monitor
// feed (docs/specs/Monitor.md §4) is opened here and shared: the running card,
// the turns list and the Server card all read it.
export default function HomeView() {
  const feed = useMonitorFeed();
  const turns = useTurns();

  // A turn started, ended or took a step (or the feed reconnected): the
  // turns, and the running one's stages, changed.
  const { refetch } = turns;
  const signature = [feed.epoch, ...feed.running.map((j) => `${j.job_id}:${j.steps.length}`)].join();
  useEffect(() => {
    const t = setTimeout(() => void refetch(), SETTLE_MS);
    return () => clearTimeout(t);
  }, [signature, refetch]);

  return (
    <div className="stage scrolls">
      <HomeHeader />
      <HomeNow feed={feed} turns={turns.data ?? []} />
      <HomeTurns query={turns} />
      <div className="home-grid">
        <HealthStatus />
        <RecentRing />
        <HomeIssues feed={feed} turns={turns.data ?? []} />
        <ServerCard feed={feed} />
      </div>
    </div>
  );
}
