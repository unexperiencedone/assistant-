"use client";
// The welcome, the captions and the sound switch. Browsers hold back sound until someone
// clicks or presses a key, so Nova speaks at once where that's allowed, and otherwise on the
// first press anywhere. Once in half an hour, in one tab, never after someone chose silence.
import { useEffect, useSyncExternalStore } from "react";
import { hour, hush, keep, kept, mute, now, say, server, wake, watch } from "./voice";

const AGAIN = 30 * 60 * 1000;
const greet = () => { keep("nova-met", String(Date.now())); return say(`welcome-${hour()}`); };
export const useVoice = () => useSyncExternalStore(watch, now, server);

/** The button in the opening: always greets, whatever happened before. */
export function Hello() {
  const { on, said } = useVoice();
  return (
    <button type="button" className="hello" data-sound data-talking={said ? true : undefined} onClick={async () => { keep("nova-sound", "on"); if (said) hush(); else if (await wake()) greet(); }}>
      <i aria-hidden="true"><b /><b /><b /><b /><b /></i>{said ? "Stop" : on ? "Say that again" : "Let Nova introduce itself"}
    </button>
  );
}

export default function Sound() {
  const { on, said } = useVoice();
  useEffect(() => {
    if (kept("nova-sound") === "off") return;
    const met = Date.now() - Number(kept("nova-met") || 0) < AGAIN;
    const quit = new AbortController();
    let timer;
    const first = async (event) => {
      if (event.target.closest?.("[data-sound], video")) return;
      if (event.type === "keydown" && ["Escape", "Tab", "Shift", "Control", "Alt", "Meta"].includes(event.key)) return;
      if (!(await wake())) return;
      quit.abort();
      if (!met && window.scrollY < window.innerHeight && !event.target.closest?.("a, button")) greet();
    };
    const begin = async () => {
      if (document.hidden) return;
      document.removeEventListener("visibilitychange", begin);
      if (!(await wake())) return;
      quit.abort();
      if (!met) timer = setTimeout(greet, 1400);
    };
    for (const kind of ["pointerup", "keydown"]) window.addEventListener(kind, first, { signal: quit.signal });
    document.addEventListener("visibilitychange", begin, { signal: quit.signal });
    begin();
    return () => { quit.abort(); clearTimeout(timer); hush(); };
  }, []);
  useEffect(() => {
    const leave = () => { if (document.hidden) hush(); };
    const film = (e) => { if (!e.target.muted) hush(); };
    document.addEventListener("visibilitychange", leave);
    document.addEventListener("play", film, true);
    return () => { document.removeEventListener("visibilitychange", leave); document.removeEventListener("play", film, true); };
  }, []);
  return (
    <div className="sound">
      <p className="caption" data-on={said ? true : undefined} aria-hidden={!said}>{said}</p>
      <button type="button" data-sound aria-pressed={on} aria-label="Nova’s voice and sounds" onClick={async () => { if (on) mute(); else { keep("nova-sound", "on"); if (await wake()) say("here"); } }}>
        <i aria-hidden="true" data-talking={said ? true : undefined}><b /><b /><b /><b /><b /></i><span>{on ? "Sound on" : "Sound off"}</span>
      </button>
    </div>
  );
}
