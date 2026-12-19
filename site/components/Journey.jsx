"use client";
// How a request travels. Each one takes its own way past six stops; the line goes under the
// stops it doesn't need.
import { useState } from "react";
import { ROUTES, STATIONS } from "@/lib/routes";
import { useArrived } from "./motion";

const line = (steps) => {
  const points = steps.map((s, i) => [100 * i + 4, s ? 16 : 52]);
  return points.reduce((d, [x, y], i) => {
    if (!i) return `M${x} ${y}`;
    const [px, py] = points[i - 1];
    return `${d}C${px + 50} ${py} ${x - 50} ${y} ${x} ${y}`;
  }, "");
};

export default function Journey() {
  const [pick, setPick] = useState(0);
  const [run, setRun] = useState(0);
  const [ref, arrived] = useArrived(0.4);
  const route = ROUTES[pick];
  return (
    <div className="journey" ref={ref}>
      <div className="asks" role="group" aria-label="Choose a request">
        {ROUTES.map((r, i) => (
          <button key={r.name} type="button" aria-pressed={i === pick} onClick={() => { setPick(i); setRun(run + 1); }}>“{r.said}”</button>
        ))}
      </div>
      <div className={`trail ${arrived ? "go" : "wait"}`} key={`${pick}-${run}-${arrived}`}>
        <svg viewBox="0 0 600 64" preserveAspectRatio="none" aria-hidden="true"><path d={line(route.steps)} /></svg>
        <ol aria-live="polite">
          {STATIONS.map((name, i) => (
            <li key={name} className={route.steps[i] ? "" : "past"} style={{ "--i": i }}>
              <b>{name}</b>
              <span>{route.steps[i] || "Not needed"}</span>
            </li>
          ))}
        </ol>
      </div>
      <p className="total"><span>From your words to done: <b>{route.time}</b>.</span> <button type="button" className="quiet" onClick={() => setRun(run + 1)}>Show it again</button></p>
    </div>
  );
}
