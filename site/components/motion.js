"use client";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

const query = "(prefers-reduced-motion: reduce)";
export const still = () => window.matchMedia(query).matches;
export const useStill = () => useSyncExternalStore(
  (tell) => { const m = window.matchMedia(query); m.addEventListener("change", tell); return () => m.removeEventListener("change", tell); },
  still, () => false);

/** True once the element has come into view. */
export function useArrived(share = 0.35) {
  const ref = useRef(null);
  const [arrived, set] = useState(false);
  useEffect(() => {
    const seen = new IntersectionObserver(([e]) => { if (e.isIntersecting) { set(true); seen.disconnect(); } }, { threshold: share });
    seen.observe(ref.current);
    return () => seen.disconnect();
  }, [share]);
  return [ref, arrived];
}
