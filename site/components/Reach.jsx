"use client";
// Every quick way to Nova, filmed: one screen, and the list of ways beside it. It moves on
// by itself until you choose one; then it stays on your choice.
import { useState } from "react";
import Clip from "./Clip";
import Keys from "./Keys";
import { say } from "./show/voice";

const WAYS = [
  { clip: "orb", name: "The floating button", text: "It sits over your other windows. Drag it anywhere, and click it to open a box to type in.", alt: "Nova's round button is dragged across a desktop, then clicked. A small panel opens above it." },
  { clip: "chat", name: "Quick chat", text: "Ask something small and get a reply in a second or two, without leaving your work. The button turns clay while Nova thinks.", alt: "In the panel someone types: I finally got my weather station working, what should I call it? Nova suggests SkyPulse. Asked for one word, it says Nimbus." },
  { clip: "monitor", name: "The monitor", text: "It shows the step Nova is on and for how long. Pull a corner to resize it, or fold it to one line.", alt: "The monitor window is made larger, shows a research job going from planning to finding sources, reading eight sources and writing, and is folded to one line and back." },
  { clip: "over", keys: "Ctrl+Alt+H", name: "Over any app", text: "Press it in any app. Nova reads what’s in front of you and answers right there, with three ways to go on.", alt: "Over a report in Chrome, Nova is asked what COP 1.8 means, and explains it in two lines." },
  { clip: "main", keys: "Ctrl+Alt+N", name: "The main window", text: "Your projects, what’s running and what needs you. Press it again and it’s gone.", alt: "Nova's main window opens over Chrome with a map of three projects, then closes." },
  { clip: "hide", keys: "Ctrl+Alt+M", name: "Monitor on, monitor off", text: "Out of the way when you need the room, and back with the same keys.", alt: "The monitor window disappears and comes back." },
  { clip: "talk", name: "Just talk", text: "“Let’s brainstorm” turns it into a conversation. You don’t need its name between turns, and nothing you say becomes a command.", alt: "A brainstorm in the main window about names for a podcast on old maps, with Nova suggesting names and then funnier ones." },
];

export default function Reach() {
  const [i, set] = useState(0);
  const [chosen, choose] = useState(false);
  const [held, hold] = useState(false);
  const [part, setPart] = useState(0);
  const way = WAYS[i];
  const go = (n) => { set(n); setPart(0); };
  return (
    <div className="reach">
      <Clip name={way.clip} alt={way.alt} loop={chosen} held={held} onHold={hold} onTime={setPart} onEnded={() => go((i + 1) % WAYS.length)}>
        Filmed on a demo computer, with real answers. Waiting is cut short, and the monitor’s job is sped up: its clock shows the real time.
      </Clip>
      <ol className="ways">
        {WAYS.map((w, n) => (
          <li key={w.clip} data-on={n === i || undefined}>
            <button type="button" aria-expanded={n === i} onClick={() => { go(n); choose(true); hold(false); say(`way-${w.clip}`); }}>
              {w.name}{w.keys ? <Keys of={w.keys} hit={n === i && !held} /> : null}
            </button>
            <div className="more"><p>{w.text}</p></div>
            <i style={{ scale: `${n === i ? part : 0} 1` }} aria-hidden="true" />
          </li>
        ))}
      </ol>
    </div>
  );
}
