"use client";
// The last scene: say Nova's name, and the dust writes it. The page only measures how loud
// the microphone is, in this tab; it can't tell what was said, and says so.
import { useEffect, useRef, useState } from "react";
import { stage } from "./stage";
import { chime, hush, keep, listen, ready, say, wake } from "./voice";

const HOLD = 9000, WAIT = 7000;

export default function Name() {
  const [step, set] = useState("idle");     // idle, asking, hearing, met
  const stop = useRef(() => {});
  const timer = useRef(0);
  const quit = () => { clearTimeout(timer.current); stop.current(); stop.current = () => {}; };
  useEffect(() => () => { quit(); stage.name = 0; }, []);
  const meet = (line) => {
    quit(); set("met"); stage.name = 1; chime(); say(line);
    timer.current = setTimeout(() => { stage.name = 0; set("idle"); }, HOLD);
  };
  const begin = async () => {
    if (step === "asking" || step === "hearing") { meet("here"); return; }
    quit(); hush(); stage.name = 0; set("asking");
    keep("nova-sound", "on"); ready("heard", "here"); await wake();
    const ear = await listen(() => meet("heard"));
    if (!ear) { meet("here"); return; }
    stop.current = ear; set("hearing");
    timer.current = setTimeout(() => meet("here"), WAIT);
  };
  return (
    <div className="call" data-step={step}>
      <button type="button" data-sound onClick={begin}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3.5" /></svg>
        {{ idle: "Say “Nova”", asking: "Allow the microphone", hearing: "Listening. Say “Nova”", met: "Say it again" }[step]}
      </button>
      <p>Your microphone only tells this page how loud you are. Nothing is recorded or sent.</p>
    </div>
  );
}
