"use client";

import { motion, type HTMLMotionProps } from "motion/react";

// The same curve as --ease in tokens.css, for Motion components.
export const EASE = [0.32, 0.72, 0, 1] as const;

// A screen or block arriving: a 360 ms, 8 px rise.
export const riseFrom = { opacity: 0, y: 8 };
export const riseTo = { opacity: 1, y: 0 };
export const riseTransition = { duration: 0.36, ease: EASE };

// Put this on each glass surface itself, not on a wrapper around several. A parent
// with opacity below 1 cuts its children's backdrop blur off from the art behind them,
// so the blur would pop in when the rise ends.
export default function Rise(props: HTMLMotionProps<"div">) {
  return <motion.div initial={riseFrom} animate={riseTo} transition={riseTransition} {...props} />;
}
