"use client";

import { Suspense, useEffect, useRef } from "react";

import { useMonitorFeed } from "@/hooks/useMonitorFeed";
import { useTurns } from "@/hooks/useTurns";

import { ServiceDown } from "@/components/shell/HealthStatus";
import TurnDetailsHost from "../jobs/TurnDetailsHost";
import HomeBaselines from "./HomeBaselines";
import HomeHeader from "./HomeHeader";
import HomeIssues from "./HomeIssues";
import HomeNow, { NowChip } from "./HomeNow";
import HomeTurns from "./HomeTurns";
import LogsKey from "./LogsKey";

// Wait this long after the feed's last step before refetching the turns, so a
// burst of steps is one request (as the turn view does).
const SETTLE_MS = 400;

// Home (canvas board G2): what's running, then two rows of three. Its one Monitor
// feed (docs/specs/Monitor.md §4) is opened here and shared: the running card,
// the turns list and the Server card all read it.
export default function HomeView() {
  const feed = useMonitorFeed();
  const turns = useTurns();

  // A turn started, ended or took a step (or the feed reconnected): the
  // turns, and the running one's stages, changed.
  const { refetch } = turns;
  const signature = [feed.epoch, ...feed.running.map((j) => `${j.job_id}:${j.steps.length}`)].join();
  // Not on mount: the query has just fetched. The epoch only goes up, so the
  // signature never comes back to this.
  const atMount = useRef(signature);
  useEffect(() => {
    if (signature === atMount.current) return;
    const t = setTimeout(() => void refetch(), SETTLE_MS);
    return () => clearTimeout(t);
  }, [signature, refetch]);

  return (
    <div className="stage scrolls home">
      <HomeHeader now={<NowChip feed={feed} />} end={<LogsKey feed={feed} />} />
      <HomeNow feed={feed} turns={turns.data ?? []} />
      <div className="home-grid">
        <HomeTurns query={turns} feed={feed} />
        {/* The right column: quiet, secondary (Monitor §13.1). Services only
            show when one is down. */}
        <div className="home-rail">
          <ServiceDown />
          <HomeIssues feed={feed} turns={turns.data ?? []} turnsPending={turns.isPending} />
          <HomeBaselines turns={turns.data ?? []} />
        </div>
      </div>
      {/* Details for ?turn={id}, over Home (docs/specs/Monitor.md §13.1). */}
      <Suspense fallback={null}>
        <TurnDetailsHost />
      </Suspense>
    </div>
  );
}
