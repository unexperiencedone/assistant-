"use client";
// One camera over a real desktop: it moves to each part as you choose it.
import { useState } from "react";
import { BASE } from "@/lib/site";

// Where to look, in the desktop's own pixels (1920 × 1080): the centre, and how wide.
const STOPS = [
  { name: "The tray icon", pic: "desk-tray", look: [1650, 176, 620], alt: "The menu under Nova's icon in the top bar: Show canvas, Open the task panel, Hide the monitor, Mute microphone, Cancel task, Quit Nova.", text: "Closing a window doesn’t stop Nova. It stays in the top bar, and the ring around the icon changes colour while it listens, thinks and works. This menu mutes the microphone, cancels a task, or quits." },
  { name: "The button", pic: "desk-work", look: [1760, 970, 460], alt: "Nova's round button at the bottom right of the desktop, in the clay colour it has while it works.", text: "A small round button that floats over your other windows. Click it to open the panel, drag it anywhere. It turns clay while Nova is busy." },
  { name: "The panel", pic: "desk-work", look: [1600, 770, 1010], alt: "The panel beside a report in Chrome: a box to type a request, the job in progress and the last things asked.", text: "Type a request without leaving what you’re doing. It shows the job in progress and the last things you asked." },
  { name: "The monitor", pic: "desk-work", look: [1660, 160, 560], alt: "The monitor window showing the current job and the web search it is running.", text: "A tiny window with the step Nova is on right now. Fold it, move it, or hide it and bring it back from the tray." },
  { name: "Over any app", pic: "desk-overlay", look: [960, 310, 1130], alt: "Nova over a web page, explaining what COP 1.8 means, with three follow-up choices.", text: "Ctrl+Alt+H puts Nova over the app in front. It reads the text on that window and answers there, with three ways to go on." },
  { name: "Pointing", pic: "desk-point", look: [990, 330, 900], alt: "A pink ring around the main menu button of the Calculator, with the words: say do it and I'll press it.", text: "Ask “where is the main menu button?” and Nova rings it on your real screen. Say “do it” and it presses it for you." },
];
const PICS = [...new Set(STOPS.map((s) => s.pic))];

export default function Tour() {
  const [i, set] = useState(0);
  const stop = STOPS[i];
  const [x, y, wide] = stop.look;
  const scale = 1920 / wide;
  const tall = wide * (10 / 16);
  const left = Math.min(Math.max(0, x - wide / 2), 1920 - wide);
  const top = Math.min(Math.max(0, y - tall / 2), 1080 - tall);
  return (
    <div className="tour">
      <div className="stops" role="group" aria-label="Choose a part of the desktop">
        {STOPS.map((s, n) => (
          <div key={s.name} className="stop" data-on={n === i || undefined}>
            <button type="button" aria-expanded={n === i} onClick={() => set(n)}>{s.name}</button>
            <div className="more"><p>{s.text}</p></div>
          </div>
        ))}
      </div>
      <div className="view" role="img" aria-label={stop.alt}>
        <div className="camera" style={{ transform: `scale(${scale}) translate(${(-left / 1920) * 100}%, ${(-top / 1080) * 100}%)` }}>
          {PICS.map((pic) => <img key={pic} src={`${BASE}/shots/${pic}.webp`} data-on={pic === stop.pic || undefined} width="3840" height="2160" alt="" loading="lazy" />)}
        </div>
      </div>
    </div>
  );
}
