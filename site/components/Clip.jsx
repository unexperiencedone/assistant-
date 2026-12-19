"use client";
// A short silent recording. It plays while it is on screen, and can be stopped. With
// reduced motion it waits for a click and shows its last state until then.
import { useEffect, useRef, useState } from "react";
import { BASE } from "@/lib/site";
import { still } from "./motion";

export default function Clip({ name, alt, loop = true, held, onHold, onTime, onEnded, w = 1280, h = 800, children }) {
  const film = useRef(null);
  const seen = useRef(false);
  const [own, setOwn] = useState(false);
  const [running, setRunning] = useState(false);
  const stopped = held ?? own;
  const hold = onHold ?? setOwn;
  const want = useRef(!stopped);
  useEffect(() => { if (still()) hold(true); }, []);   // eslint-disable-line
  useEffect(() => {
    want.current = !stopped;
    if (stopped) film.current.pause();
    else if (seen.current) film.current.play().catch(() => {});
  }, [stopped, name]);
  useEffect(() => {
    const watch = new IntersectionObserver(([e]) => {
      seen.current = e.isIntersecting;
      if (!e.isIntersecting) film.current?.pause();
      else if (want.current) film.current.play().catch(() => {});
    }, { threshold: 0.35 });
    watch.observe(film.current);
    return () => watch.disconnect();
  }, []);
  return (
    <figure className="clip">
      <div>
        <video ref={film} src={`${BASE}/clips/${name}.mp4`} poster={`${BASE}/clips/${name}.webp`} width={w} height={h} muted playsInline preload="none" loop={loop} aria-label={alt} role="img"
          onPlay={() => setRunning(true)} onPause={() => setRunning(false)} onEnded={onEnded}
          onTimeUpdate={onTime && ((e) => onTime(e.target.currentTime / (e.target.duration || 1)))} />
        <button type="button" className="quiet" onClick={() => hold(running)}>{running ? "Pause" : "Play"}</button>
      </div>
      {children ? <figcaption>{children}</figcaption> : null}
    </figure>
  );
}
