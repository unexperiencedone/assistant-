"use client";
// The question Nova asked in the film, asked again here. Both answers work.
import { useState } from "react";
import { hush, say } from "./voice";

const LINES = { wait: "May I move old-packing-list.txt to the Trash?", yes: "Done. It’s in the Trash, and you can still get it back.", no: "Fine. I’ve left it where it is." };

export default function Ask() {
  const [answer, set] = useState("wait");
  const reply = (a) => { set(a); hush(); say(a === "wait" ? "ask" : a); };
  return (
    <div className="question" data-answer={answer}>
      <div className="desktop" aria-hidden="true">
        <svg className="paper" viewBox="0 0 120 150"><path className="sheet-of" d="M8 4h72l32 32v110H8z" /><path d="M80 4v32h32M26 58h66M26 76h66M26 94h48M26 112h58" /></svg>
        <span>old-packing-list.txt</span>
        <svg className="bin" viewBox="0 0 150 170"><path className="lid" d="M14 34h122M56 34V18h38v16" /><path d="M26 34l10 128h78l10-128M58 58l4 82M92 58l-4 82" /></svg>
      </div>
      <p className="says" aria-live="polite">“{LINES[answer]}”</p>
      {answer === "wait" ? (
        <>
          <code>gio trash ~/Downloads/old-packing-list.txt</code>
          <div className="answers"><button type="button" data-sound onClick={() => reply("yes")}>Yes, run it</button><button type="button" data-sound onClick={() => reply("no")}>No</button></div>
        </>
      ) : <div className="answers"><button type="button" data-sound onClick={() => reply("wait")}>Ask me again</button></div>}
    </div>
  );
}
