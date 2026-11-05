"use client";

import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useConversations } from "@/hooks/useConversations";
import type { ConversationSummary } from "@/lib/api";

import { formatWhen } from "./formatWhen";
import Rise, { EASE } from "./Rise";

// The topic ring from the design, showing recent conversations until real topics
// exist: newer ones stand taller. It only moves when you hover: a block lifts and its
// row lights up, and the reverse. Blue marks one with activity in the last day.
const SLOTS = 8;
const ROWS = 5;
const FRESH_MS = 24 * 60 * 60 * 1000;

const W = 346;
const CX = W / 2;
const CY = 104;
const RX = 140;
const RY = 48;
const HALF_W = 13; // half a block's width
const HALF_D = 6.5; // half a block's depth
const TITLE_CHARS = 26;

export default function RecentRing() {
  const conversations = useConversations().data;
  const router = useRouter();
  const [hot, setHot] = useState<number | null>(null);

  const recent = (conversations ?? []).slice(0, SLOTS);
  const hotOne = hot === null ? undefined : recent[hot];

  return (
    <section className="section" aria-labelledby="recent">
      <div className="section-head">
        <h2 className="section-title" id="recent">
          Recent
        </h2>
        <span className="status-line">BY LAST ACTIVITY</span>
      </div>

      <Rise className="card ring-card">
        <div className="ring-wrap">
          <svg className="ring" viewBox={`0 0 ${W} 168`} role="img" aria-label="Recent conversations on a ring; newer ones are taller">
            <ellipse cx={CX} cy={CY} rx={RX} ry={RY} fill="var(--ring-fill)" stroke="var(--ring-line)" />
            <ellipse cx={CX} cy={CY} rx={100} ry={33} fill="none" stroke="var(--dot-idle)" strokeDasharray="2 4" />
            <path d={`M${CX - 18} 98 v8 a18 7 0 0 0 36 0 v-8`} fill="var(--ink-soft)" />
            <ellipse cx={CX} cy={98} rx={18} ry={7} fill="var(--ink)" />

            {placeBlocks(recent).map(({ conversation, index, x, y, height }) => (
              <Block
                key={conversation.id}
                x={x}
                y={y}
                height={height}
                fresh={isFresh(conversation)}
                hot={hot === index}
                onEnter={() => setHot(index)}
                onLeave={() => setHot(null)}
                onOpen={() => router.push(`/c/${conversation.id}`)}
              />
            ))}

            <AnimatePresence>
              {hotOne && hot !== null && (
                <motion.g
                  key={hotOne.id}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.2, ease: EASE }}
                  className="ring-call"
                >
                  <Callout conversation={hotOne} slot={hot} />
                </motion.g>
              )}
            </AnimatePresence>
          </svg>
          {conversations?.length === 0 && <p className="ring-empty">No conversations yet</p>}
        </div>

        {recent.slice(0, ROWS).map((c, i) => (
          <Link
            key={c.id}
            href={`/c/${c.id}`}
            className={hot === i ? "ring-row hot" : "ring-row"}
            onMouseEnter={() => setHot(i)}
            onMouseLeave={() => setHot(null)}
            onFocus={() => setHot(i)}
            onBlur={() => setHot(null)}
          >
            <span className="ring-row-title">{c.title || "Untitled"}</span>
            <span className="bar" aria-hidden="true">
              <span style={{ width: `${attention(i, recent.length) * 100}%` }} />
            </span>
            {isFresh(c) ? <span className="pill virgil">Fresh</span> : <span className="pill">{formatWhen(c.updated_at)}</span>}
          </Link>
        ))}
      </Rise>
    </section>
  );
}

// 0.95 for the newest down to 0.12 for the oldest shown.
function attention(index: number, count: number) {
  return count < 2 ? 0.95 : 0.95 - (index / (count - 1)) * 0.83;
}

function isFresh(c: ConversationSummary) {
  return Date.now() - new Date(c.updated_at).getTime() < FRESH_MS;
}

// Round the ring from the top, painted back to front.
function placeBlocks(recent: ConversationSummary[]) {
  return recent
    .map((conversation, index) => {
      const angle = -Math.PI / 2 + (index * Math.PI * 2) / SLOTS;
      return {
        conversation,
        index,
        x: CX + RX * Math.cos(angle),
        y: CY + RY * Math.sin(angle),
        height: 8 + 44 * attention(index, recent.length),
      };
    })
    .sort((a, b) => a.y - b.y);
}

function points(list: [number, number][]) {
  return list.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
}

function Block({
  x,
  y,
  height,
  fresh,
  hot,
  onEnter,
  onLeave,
  onOpen,
}: {
  x: number;
  y: number;
  height: number;
  fresh: boolean;
  hot: boolean;
  onEnter: () => void;
  onLeave: () => void;
  onOpen: () => void;
}) {
  const top = y - height;
  return (
    <motion.g
      className={`block${fresh ? " fresh" : ""}${hot ? " hot" : ""}`}
      animate={{ y: hot ? -6 : 0 }}
      transition={{ duration: 0.34, ease: EASE }}
      onMouseEnter={onEnter}
      onMouseLeave={onLeave}
      onClick={onOpen}
    >
      <polygon className="left" points={points([[x - HALF_W, top], [x, top + HALF_D], [x, y + HALF_D], [x - HALF_W, y]])} />
      <polygon className="right" points={points([[x, top + HALF_D], [x + HALF_W, top], [x + HALF_W, y], [x, y + HALF_D]])} />
      <polygon className="top" points={points([[x - HALF_W, top], [x, top - HALF_D], [x + HALF_W, top], [x, top + HALF_D]])} />
    </motion.g>
  );
}

// In the top corner opposite the hovered block.
function Callout({ conversation, slot }: { conversation: ConversationSummary; slot: number }) {
  const onLeft = Math.cos(-Math.PI / 2 + (slot * Math.PI * 2) / SLOTS) < 0;
  const title = conversation.title || "Untitled";
  const x = onLeft ? W : 0;
  const anchor = onLeft ? "end" : "start";
  return (
    <>
      <text x={x} y={14} textAnchor={anchor} className="ring-call-title">
        {title.length > TITLE_CHARS ? `${title.slice(0, TITLE_CHARS - 1)}…` : title}
      </text>
      <text x={x} y={28} textAnchor={anchor} className="ring-call-when">
        {formatWhen(conversation.updated_at)}
      </text>
    </>
  );
}
