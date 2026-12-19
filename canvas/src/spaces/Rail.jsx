// The side menu: Nova's name, every place in the app one press away, the Needs-you count,
// and at its foot what Nova is doing right now, from the real status slice.

import { useEffect, useRef } from "react";
import Logo from "../Logo.jsx";

export const SPACES = [
  { id: "now", key: "1", en: "Now" },
  { id: "work", key: "2", en: "Work" },
  { id: "studio", key: "3", en: "Studio" },
  { id: "you", key: "4", en: "You" },
];
// What used to be tabs inside You. "You" itself is the profile.
const PLACES = [
  { id: "connections", en: "Connections" },
  { id: "memory", en: "Memory" },
  { id: "awareness", en: "Activity" },
  { id: "usage", en: "Usage" },
];

const STATE_WORD = {
  idle: "Ready",
  listening: "Listening for “Nova”",
  transcribing: "Hearing you",
  thinking: "Thinking",
  speaking: "Speaking",
  working: "Working",
  offline: "Offline",
};

function liveLine(live) {
  const job = live?.running?.[0];
  const what = job ? job.phase || job.command?.tool?.replace(/_/g, " ") : live?.macro;
  if (!what) return "";
  const target = job && !job.phase ? job.command?.target : "";
  const more = (live?.running?.length ?? 0) - 1;
  return `${what}${target ? ` on ${target}` : ""}${more > 0 ? `, and ${more} more` : ""}`;
}

export default function Rail({ space, youTab, onSpace, onYou, status, working, count, live, talk, onBriefing }) {
  const state = working && status === "idle" ? "working" : status;
  const busy = !["idle", "offline", "listening"].includes(state);
  const line = liveLine(live);
  const here = (id) => (space === "you" ? (youTab === "profile" ? id === "you" : id === youTab) : id === space);
  // On a phone the menu is a strip: keep the open place in sight.
  const bar = useRef(null);
  useEffect(() => {
    bar.current?.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [space, youTab]);
  const item = (id, en, onClick, title, badge) => (
    <button key={id} type="button" aria-current={here(id) ? "page" : undefined} title={title} onClick={onClick}>
      {en}
      {badge ? (
        <span className="m-count" aria-label={`${badge} waiting on you`}>
          {badge}
        </span>
      ) : null}
    </button>
  );
  return (
    <header className="s-rail" ref={bar}>
      <span className="brand">
        <Logo kind="wordmark" height={40} />
      </span>
      <nav aria-label="Places">
        <div>{SPACES.map((s) => item(s.id, s.en, () => (s.id === "you" ? onYou("profile") : onSpace(s.id)), `${s.en} (press ${s.key})`, s.id === "now" ? count : 0))}</div>
        <div>{PLACES.map((p) => item(p.id, p.en, () => onYou(p.id)))}</div>
        <div>{item("briefing", "Briefing", onBriefing, "Weather, markets and headlines")}</div>
      </nav>
      <div className="foot" aria-live="polite">
        {talk?.kind ? <p title='Say "back to work" to stop'>{talk.label}</p> : null}
        <p className="state">
          <span className={`m-orb${busy ? " live" : ""}`} aria-hidden="true" />
          {STATE_WORD[state] ?? state}
        </p>
        {line ? <p className="line" title={line}>{line}</p> : null}
      </div>
    </header>
  );
}
