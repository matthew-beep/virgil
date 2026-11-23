"use client";

import { useEffect, useRef } from "react";

import { drawOrb, lodFor, makeOrb, type OrbKind } from "./orbs";

// A thinking orb (orbs.ts), drawn in the element's text color. All mounted orbs
// share one animation loop and one clock, so orbs side by side stay in step.
//
// A new `kind` crossfades in, but each kind holds for at least HOLD_MS, so quick
// steps don't make it flicker; the latest kind asked for wins. With reduced
// motion it's one still frame.
const HOLD_MS = 1200;
const CROSSFADE_S = 0.4;
const STILL_AT = 1.2; // the reduced-motion frame, in seconds

type Live = {
  cv: HTMLCanvasElement;
  g: CanvasRenderingContext2D;
  size: number;
  lod: number;
  kind: OrbKind;
  state: Record<string, unknown>;
  prev: { kind: OrbKind; state: Record<string, unknown>; at: number } | null;
  changedAt: number;
  ink: string;
  inkAt: number;
};

const live = new Set<Live>();
let raf = 0;
let clock = 0;
let last = 0;

const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function frame(now: number) {
  clock += Math.min(0.05, (now - last) / 1000);
  last = now;
  live.forEach(render);
  raf = live.size ? requestAnimationFrame(frame) : 0;
}

function start() {
  if (raf || reduced()) return;
  last = performance.now();
  raf = requestAnimationFrame(frame);
}

function render(o: Live) {
  if (o.cv.offsetParent === null) return; // not displayed
  const t = reduced() ? STILL_AT : clock;
  // The theme can change under it; the color is cheap to re-read now and then.
  if (Math.abs(t - o.inkAt) > 0.5 || !o.ink) {
    o.ink = getComputedStyle(o.cv).color;
    o.inkAt = t;
  }
  const d = devicePixelRatio || 1;
  const px = Math.round(o.size * d);
  if (o.cv.width !== px) o.cv.width = o.cv.height = px;
  const { g } = o;
  g.setTransform(d, 0, 0, d, 0, 0);
  g.clearRect(0, 0, o.size, o.size);
  g.fillStyle = g.strokeStyle = o.ink;
  const R = o.size * 0.44;
  const geo = { cx: o.size / 2, cy: o.size / 2, R, b: Math.max(0.55, (R * 0.03) / Math.sqrt(o.lod)) };
  const m = o.prev && !reduced() ? Math.min(1, (clock - o.prev.at) / CROSSFADE_S) : 1;
  if (o.prev && m < 1) drawOrb(g, o.prev.kind, o.prev.state, t, geo, 1 - m);
  else o.prev = null;
  drawOrb(g, o.kind, o.state, t, geo, m);
}

export default function Orb({ kind, size, className }: { kind: OrbKind; size: number; className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const orb = useRef<Live | null>(null);

  useEffect(() => {
    const cv = ref.current!;
    const lod = lodFor(size);
    const o: Live = {
      cv,
      g: cv.getContext("2d")!,
      size,
      lod,
      kind,
      state: makeOrb(kind, lod),
      prev: null,
      changedAt: performance.now(),
      ink: "",
      inkAt: 0,
    };
    orb.current = o;
    live.add(o);
    render(o);
    start();
    return () => {
      live.delete(o);
      orb.current = null;
    };
    // kind changes go through the effect below, not a remount.
  }, [size]);

  useEffect(() => {
    const o = orb.current;
    if (!o || o.kind === kind) return;
    const apply = () => {
      o.prev = { kind: o.kind, state: o.state, at: clock };
      o.kind = kind;
      o.state = makeOrb(kind, o.lod);
      o.changedAt = performance.now();
      render(o);
    };
    const wait = o.changedAt + HOLD_MS - performance.now();
    if (wait <= 0) {
      apply();
      return;
    }
    const timer = setTimeout(apply, wait);
    return () => clearTimeout(timer);
  }, [kind]);

  return <canvas ref={ref} className={className ? `orb ${className}` : "orb"} style={{ width: size, height: size }} aria-hidden="true" />;
}
