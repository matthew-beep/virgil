"use client";

import { useEffect, useState, type ReactNode } from "react";

import { useStepAway } from "@/components/shell/StepAway";
import Button from "@/components/ui/Button";
import Rise from "@/components/ui/Rise";

// Home's title and today's date. `now` is what's running (HomeNow's chip),
// beside it; `end` sits in the corner (the logs icon). Healthy services say
// nothing here: a card on Home speaks up when one is down (ServiceDown).
export default function HomeHeader({ now, end }: { now?: ReactNode; end?: ReactNode }) {
  const { stepAway } = useStepAway();

  // The browser's clock, so it's read after mount rather than on the server.
  const [today, setToday] = useState(" ");
  useEffect(() => {
    setToday(new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" }));
  }, []);

  return (
    <Rise className="screen-head">
      <div className="screen-head-text">
        <h1 className="screen-title">Home</h1>
        <span className="home-date">{today}</span>
      </div>
      <span className="screen-head-side">
        {now}
        <Button className="step-away-key" onClick={stepAway}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
          </svg>
          Step away
        </Button>
        {end}
      </span>
    </Rise>
  );
}
