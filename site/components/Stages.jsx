"use client";
// A line of stages that fill in as they come into view.
import { useArrived } from "./motion";

export default function Stages({ items }) {
  const [ref, arrived] = useArrived(0.15);
  return (
    <ol ref={ref} className={`stages ${arrived ? "go" : "wait"}`}>
      {items.map(([name, what, who], i) => <li key={name} style={{ "--i": i }}><b>{name}</b><span>{what}</span>{who ? <i>{who}</i> : null}</li>)}
    </ol>
  );
}
