"use client";
// The map from Nova's first screen, standing up. The five jobs in the film are the hills, as
// high as the time they took. It starts flat, the way you'd say a request, and rises.
import { useEffect, useRef } from "react";
import { contours, MAP_H, river } from "@/lib/made/relief";
import { took } from "@/lib/site";
import { still } from "./motion";

const WIDE = { width: 1120, slots: [[0.36, 0.46], [0.66, 0.3], [0.84, 0.66], [0.15, 0.78], [0.56, 0.84]] };
const SMALL = { width: 620, slots: [[0.36, 0.42], [0.74, 0.28], [0.84, 0.7], [0.13, 0.8], [0.56, 0.88]] };
const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
const LOW = [58, 90, 76], HIGH = [223, 233, 212];

// relief.js gives each level as loose segments; a hill that stands up needs whole rings.
function rings(d) {
  const next = new Map();
  const key = (p) => `${p[0]},${p[1]}`;
  const add = (a, b) => next.set(key(a), [...(next.get(key(a)) || []), b]);
  for (const m of d.matchAll(/M([\d.-]+) ([\d.-]+)L([\d.-]+) ([\d.-]+)/g)) {
    const a = [+m[1], +m[2]], b = [+m[3], +m[4]];
    add(a, b); add(b, a);
  }
  const out = [];
  for (const start of [...next.keys()]) {
    const ring = [];
    let here = start;
    while (next.get(here)?.length) {
      const to = next.get(here).pop();
      const back = next.get(key(to));
      back?.splice(back.findIndex((p) => key(p) === here), 1);
      ring.push(to);
      here = key(to);
    }
    if (ring.length > 4) out.push(ring);
  }
  return out;
}

function build(jobs, { width, slots }) {
  const top = Math.max(...jobs.map((j) => j.seconds));
  const fit = Math.max(0.62, Math.min(1, width / 900));
  const hills = [...jobs].sort((a, b) => b.seconds - a.seconds).map((job, i) => {
    const share = Math.sqrt(job.seconds / top);
    return { ...job, x: slots[i][0] * width, y: slots[i][1] * MAP_H, height: 14 + 80 * share, spread: (22 + 46 * share) * fit };
  });
  const levels = contours(hills, width).map((l) => ({ z: l.level, index: l.index, rings: rings(l.d) }));
  const water = [...river(hills, width).matchAll(/(-?[\d.]+) (-?[\d.]+)/g)].map((m) => [Math.max(0, Math.min(width, +m[1])), +m[2]]);
  return { width, hills, levels, water };
}

export default function Relief({ jobs }) {
  const canvas = useRef(null);
  const marks = useRef([]);
  useEffect(() => {
    const el = canvas.current;
    const ctx = el.getContext("2d");
    const quiet = still();
    let land, w, h, frame, began = 0;
    const size = () => {
      const box = el.getBoundingClientRect();
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      [w, h] = [box.width, box.height];
      [el.width, el.height] = [Math.round(w * dpr), Math.round(h * dpr)];
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const shape = w < 620 ? SMALL : WIDE;
      if (land?.width !== shape.width) land = build(jobs, shape);
    };
    const draw = (t) => {
      const box = el.getBoundingClientRect();
      const [left, right] = [box.left, document.documentElement.clientWidth - box.left];
      const rise = 1 - (1 - t) ** 4;
      const away = quiet ? 0 : Math.min(1, window.scrollY / Math.max(1, window.innerHeight));
      const yaw = rise * -0.3 - away * 0.34;
      const tilt = rise * (0.98 - away * 0.16);
      const k = (w / land.width) * (1 - rise * 0.07);
      const [cos, sin, flat, up] = [Math.cos(yaw), Math.sin(yaw), Math.cos(tilt), Math.sin(tilt) * 2.6];
      const put = (x, y, z) => {
        const a = x - land.width / 2, b = y - MAP_H / 2;
        return [w / 2 + (a * cos - b * sin) * k, h * 0.62 + (a * sin + b * cos) * k * flat - z * k * up * rise];
      };
      const trace = (points, z) => points.forEach((p, i) => ctx[i ? "lineTo" : "moveTo"](...put(p[0], p[1], z)));
      ctx.clearRect(0, 0, w, h);
      ctx.lineJoin = "round";
      ctx.beginPath();
      trace([[0, 0], [land.width, 0], [land.width, MAP_H], [0, MAP_H]], 0);
      ctx.closePath();
      ctx.fillStyle = "#36574a"; ctx.fill();
      ctx.strokeStyle = "#6d8a7d"; ctx.lineWidth = 1.25; ctx.stroke();
      ctx.beginPath(); trace(land.water, 0);
      ctx.strokeStyle = "#9cc4cb"; ctx.lineWidth = Math.max(3, 6 * k); ctx.stroke();
      const most = land.levels.at(-1).z;
      for (const level of land.levels) {
        const z = (level.z - 5) * rise;
        ctx.beginPath();
        for (const ring of level.rings) { trace(ring, z); ctx.closePath(); }
        ctx.fillStyle = `rgb(${mix(LOW, HIGH, (level.z / most) ** 0.8)})`; ctx.fill();
        ctx.strokeStyle = "#b3805f"; ctx.lineWidth = level.index ? 1.7 : 0.9; ctx.stroke();
      }
      land.hills.forEach((hill) => {
        const mark = marks.current[jobs.findIndex((j) => j.name === hill.name)];
        const [x, y] = put(hill.x, hill.y, (hill.height + 3) * rise);
        if (!mark) return;
        // A label near the edge slides back in; its line still marks the summit.
        const half = mark.firstChild.offsetWidth / 2 + 12;
        mark.style.setProperty("--shift", `${Math.min(0, right - x - half) + Math.max(0, half - x - left)}px`);
        mark.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`; mark.style.opacity = t > 0.45 ? Math.min(1, (t - 0.45) * 4) : 0;
      });
    };
    const step = (now) => {
      began ||= now;
      const t = quiet ? 1 : Math.min(1, (now - began) / 2400);
      draw(t);
      frame = t < 1 ? requestAnimationFrame(step) : 0;
    };
    const again = () => { if (!frame) frame = requestAnimationFrame(() => { frame = 0; draw(1); }); };
    size();
    frame = requestAnimationFrame(step);
    const watch = new ResizeObserver(() => { size(); again(); });
    watch.observe(el);
    if (!quiet) window.addEventListener("scroll", again, { passive: true });
    return () => { cancelAnimationFrame(frame); watch.disconnect(); window.removeEventListener("scroll", again); };
  }, [jobs]);
  return (
    <div className="relief">
      <canvas ref={canvas} aria-hidden="true" />
      {jobs.map((job, i) => (
        <a key={job.name} ref={(el) => { marks.current[i] = el; }} className="peak" href="#film" data-at={job.at}>
          <span><b>{job.name}</b> <i>{took(job.seconds)}</i></span>
        </a>
      ))}
    </div>
  );
}
