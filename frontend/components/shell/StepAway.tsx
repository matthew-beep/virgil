"use client";

// Step away: the sidebar and the main container clear off, the background art goes
// to full opacity, and a small summary card sits over it until you come back.
// See the "Dark with art" board on the Paper & Key canvas. The scene behind is the
// current background for now; the ASCII pond (docs/specs/Step Away Pond.md) can
// take its place later.

import { AnimatePresence, motion } from "motion/react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

import { useConversations } from "@/hooks/useConversations";

import Button from "@/components/ui/Button";
import { useServiceStatuses } from "./HealthStatus";
import { EASE } from "../ui/Rise";

type StepAway = { away: boolean; stepAway: () => void; comeBack: () => void };

const StepAwayContext = createContext<StepAway | null>(null);

export function useStepAway() {
  const value = useContext(StepAwayContext);
  if (!value) throw new Error("useStepAway needs a StepAwayProvider");
  return value;
}

export function StepAwayProvider({ children }: { children: React.ReactNode }) {
  const [away, setAway] = useState(false);
  // Whatever had focus when you stepped away gets it back on return.
  const returnFocus = useRef<HTMLElement | null>(null);

  const stepAway = useCallback(() => {
    returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setAway(true);
  }, []);
  const comeBack = useCallback(() => setAway(false), []);

  // The CSS that clears the screen keys off this (globals.css, "Step away").
  useEffect(() => {
    const root = document.documentElement;
    if (away) root.dataset.away = "";
    else delete root.dataset.away;
  }, [away]);

  // Escape comes back. Runs after Shell has dropped `inert`, so focus can land.
  useEffect(() => {
    if (!away) {
      if (returnFocus.current?.isConnected) returnFocus.current.focus({ preventScroll: true });
      returnFocus.current = null;
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setAway(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [away]);

  const value = useMemo(() => ({ away, stepAway, comeBack }), [away, stepAway, comeBack]);
  return <StepAwayContext.Provider value={value}>{children}</StepAwayContext.Provider>;
}

// The app's frame. Inert while away, so Tab and clicks only reach the summary card.
export function Shell({ children }: { children: React.ReactNode }) {
  const { away } = useStepAway();
  return (
    <main className="shell" inert={away}>
      {children}
    </main>
  );
}

const AWAY_LINE = "Virgil is minding the house";

// The summary over the art. Arrives after the screen has started clearing.
export function AwayCard() {
  const { away } = useStepAway();
  return (
    <AnimatePresence>
      {away && (
        <motion.div
          key="away"
          className="away"
          role="region"
          aria-label="Away"
          initial={{ opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0, transition: { duration: 0.6, ease: EASE, delay: 0.26 } }}
          exit={{ opacity: 0, y: 14, transition: { duration: 0.5, ease: EASE } }}
        >
          <AwaySummary />
        </motion.div>
      )}
    </AnimatePresence>
  );
}

function AwaySummary() {
  const { comeBack } = useStepAway();
  const count = useConversations().data?.length;
  const services = useServiceStatuses();
  const ok = services.filter((s) => s.status === "ok").length;
  const backRef = useRef<HTMLButtonElement>(null);

  // Types itself out, a character every 33 ms; all at once with reduced motion.
  const [typed, setTyped] = useState(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setTyped(AWAY_LINE.length);
      return;
    }
    const timer = setInterval(() => {
      setTyped((n) => {
        if (n + 1 >= AWAY_LINE.length) clearInterval(timer);
        return Math.min(n + 1, AWAY_LINE.length);
      });
    }, 33);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => backRef.current?.focus({ preventScroll: true }), []);

  const stats = [
    count !== undefined && `${count} ${count === 1 ? "conversation" : "conversations"}`,
    services.length > 0 && `${ok} of ${services.length} services ok`,
  ].filter(Boolean);

  return (
    <>
      <span className="away-line" aria-hidden="true">
        {AWAY_LINE.slice(0, typed)}
        <span className="away-caret" />
      </span>
      <h1 className="away-title">{greeting(new Date().getHours())}</h1>
      {stats.length > 0 && <span className="away-stats">{stats.join(" · ")}</span>}
      <div className="away-actions">
        <Button ref={backRef} variant="primary" className="away-back" onClick={comeBack}>
          Back home
        </Button>
        <span className="away-hint">or press Esc</span>
      </div>
    </>
  );
}

function greeting(hour: number) {
  if (hour < 5 || hour >= 18) return "Good evening.";
  if (hour < 12) return "Good morning.";
  return "Good afternoon.";
}
