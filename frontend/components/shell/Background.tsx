"use client";

import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef } from "react";

import { useAppearance } from "./Appearance";
import type { Art } from "./backgrounds";
import { EASE } from "../ui/Rise";

// Bottom layer of the shell, at --art-opacity. Changing the art crossfades.
export default function Background() {
  const { ready, art, moving } = useAppearance();
  return (
    <div className="art-layer" aria-hidden="true">
      <AnimatePresence initial={false}>
        {ready && art && <ArtVideo key={art.id} art={art} moving={moving} />}
      </AnimatePresence>
    </div>
  );
}

// Plays unless "Background moves" is off, reduced motion is on, or the tab is hidden.
function ArtVideo({ art, moving }: { art: Art; moving: boolean }) {
  const videoRef = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    const video = videoRef.current!;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

    function sync() {
      if (!moving || reduced.matches || document.hidden) video.pause();
      // A browser can refuse to autoplay. The poster stays up, which is fine.
      else video.play().catch(() => {});
    }

    sync();
    reduced.addEventListener("change", sync);
    document.addEventListener("visibilitychange", sync);
    return () => {
      reduced.removeEventListener("change", sync);
      document.removeEventListener("visibilitychange", sync);
    };
  }, [moving]);

  return (
    <motion.video
      ref={videoRef}
      className="art"
      src={art.video}
      poster={art.poster}
      muted
      loop
      playsInline
      // Not "auto": with motion reduced or the tab hidden it stays paused, and
      // shouldn't fetch the whole file (the default, jdm, is 27.9 MB).
      preload="metadata"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.5, ease: EASE }}
    />
  );
}
