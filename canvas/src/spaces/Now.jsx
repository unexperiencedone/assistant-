import Said, { plain } from "../Said.jsx";
import { useEffect, useRef, useState } from "react";
import { getJSON } from "./api.js";
import doing from "../doing.js";
import NeedsYou from "./NeedsYou.jsx";
import Projects, { nextLine, useProjects, weekLine } from "./Projects.jsx";

// Now: where the week went, what is waiting on you, what is running, and today. The last
// thing said sits above the ask bar; the whole conversation opens in the map's place, and
// opens by itself when something new is said.

function useStickToBottom(dep) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [dep]);
  return ref;
}

function useToday() {
  const [items, setItems] = useState([]);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    let cancelled = false;
    const load = () =>
      getJSON("/api/schedule/today")
        .then((data) => !cancelled && setItems(data.items ?? []))
        .catch(() => {});
    load();
    const timer = setInterval(() => {
      setNow(Date.now());
      load();
    }, 60_000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);
  return [items, now];
}

/** A standing goal's instruction, shortened, with its control tokens ([[QUIET]]) removed. */
const goalText = (text) => {
  const clean = text.replace(/\[\[[A-Z]+\]\]\.?/g, "").replace(/\s+/g, " ").trim();
  return clean.length > 120 ? `${clean.slice(0, 117)}…` : clean;
};

const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });

/** Today in order, as a list: what is past is quiet, what is next stands out. */
function Today({ items, now }) {
  const rows = items.map((i) => ({ ...i, ms: i.start * 1000 })).sort((a, b) => b.all_day - a.all_day || a.ms - b.ms);
  const next = rows.find((i) => !i.all_day && i.ms >= now);
  if (!rows.length) return <p className="m-empty">Nothing scheduled. Say “remind me at…”.</p>;
  return (
    <ul className="s-today">
      {rows.map((i) => (
        <li key={`${i.title}-${i.ms}`} className={i === next ? "next" : !i.all_day && i.ms < now ? "past" : ""}>
          <span className="num">{i.all_day ? "All day" : clock(i.ms)}</span>
          {i.title}
        </li>
      ))}
    </ul>
  );
}

const minutes = (seconds) => (seconds >= 90 ? `${Math.round(seconds / 60)} min` : `${Math.round(seconds || 0)} s`);

/** What a person at the desk would say first: the hour, what is waiting, what is next. */
function hello(now, name) {
  const h = new Date(now).getHours();
  const part = h < 5 ? "Hello" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
  return `${part}${name ? `, ${name}` : ""}.`;
}

function briefly({ waiting, jobs, today, now }) {
  const next = today.filter((i) => !i.all_day && i.start * 1000 >= now).sort((a, b) => a.start - b.start)[0];
  const said = [];
  if (jobs) said.push(`I'm working on ${jobs === 1 ? "one thing" : `${jobs} things`}.`);
  if (waiting) said.push(`${waiting === 1 ? "One thing needs" : `${waiting} things need`} your answer.`);
  said.push(next ? `Next is ${next.title} at ${clock(next.start * 1000)}.` : today.length ? "Nothing else is scheduled today." : "Nothing is scheduled today.");
  return said.join(" ");
}

/** The steps of the job in hand; a graph with nothing left to do is the job before it. */
const liveSteps = (graph) => {
  const steps = (graph?.nodes ?? []).filter((n) => n.kind !== "request" && n.kind !== "route");
  return steps.some((s) => s.status === "running" || s.status === "pending") ? steps : [];
};

/** Seconds since these jobs arrived. The server sends a job when it changes, not every
 * second, so a long read sat at "28 s" until the next step. */
function useSince(jobs) {
  const [, tick] = useState(0);
  const at = useRef({ jobs, time: Date.now() });
  if (at.current.jobs !== jobs) at.current = { jobs, time: Date.now() };
  useEffect(() => {
    if (!jobs.length) return undefined;
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [jobs.length]);
  return (Date.now() - at.current.time) / 1000;
}

function Running({ jobs, graph }) {
  const since = useSince(jobs);
  const steps = liveSteps(graph);
  const done = steps.filter((s) => s.status === "done").length;
  if (!jobs.length) return <p className="m-empty">Nothing running.</p>;
  return (
    <ul className="s-jobs">
      {jobs.map((job, i) => (
        <li key={job.task || i}>
          <b>{job.label || job.command?.tool?.replace(/_/g, " ") || "A task"}</b>
          <span>
            {[doing(job), i === 0 && steps.length ? `${done} of ${steps.length} steps` : "", minutes((job.seconds || 0) + since)].filter(Boolean).join(", ")}
          </span>
          {i === 0 && steps.length ? <progress max={steps.length} value={done} aria-label="Steps done" /> : <progress aria-label="Working" />}
        </li>
      ))}
    </ul>
  );
}

function Mission({ graph, running }) {
  const steps = liveSteps(graph);
  if (!running || steps.length === 0) return null;
  const done = steps.filter((s) => s.status === "done").length;
  return (
    <div className="m-panel m-mission" aria-label="Running now">
      <div className="hd">
        <span>{graph.title || graph.label || "Working on it"}</span>
        <span className="m-stamp solid">
          {done} of {steps.length}
        </span>
      </div>
      {steps.slice(-5).map((step) => (
        <div key={step.id} className="m-obj">
          <i className={`m-mark${step.status === "done" ? " done" : step.status === "running" ? " live" : ""}`} />
          <span>{step.label}</span>
        </div>
      ))}
    </div>
  );
}

// First run: no brain connected yet, so nothing typed or said could be answered.
function useSetupNeeded() {
  const [needed, setNeeded] = useState(false);
  useEffect(() => {
    let cancelled = false;
    getJSON("/api/connections")
      .then((d) => !cancelled && setNeeded(d.ready === false))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);
  return needed;
}

// A sentence Nova decided was not said to it, shown for a few seconds so a wrong call
// costs one tap ("that was for you") instead of saying it all again.
const UNADDRESSED_SECONDS = 8;

function Unaddressed({ heard, say }) {
  const [, tick] = useState(0);
  const age = heard?.at ? Date.now() / 1000 - heard.at : Infinity;
  useEffect(() => {
    if (age >= UNADDRESSED_SECONDS) return undefined;
    const timer = setTimeout(() => tick((n) => n + 1), (UNADDRESSED_SECONDS - age) * 1000 + 50);
    return () => clearTimeout(timer);
  }, [heard?.at, age]);
  if (!heard?.text || age >= UNADDRESSED_SECONDS) return null;
  return (
    <div className="m-unaddressed" role="status">
      <b>Not for me?</b>
      <q>{heard.text}</q>
      <button type="button" className="m-btn" onClick={() => say("that was for you")}>
        That was for you
      </button>
    </div>
  );
}

export default function Now({ snapshot, graph, say, active, onSetup }) {
  const conversation = snapshot?.conversation ?? [];
  const items = snapshot?.inbox?.items ?? [];
  const jobs = snapshot?.live?.running ?? [];
  const projects = useProjects();
  const [text, setText] = useState("");
  const [talking, setTalking] = useState(false);
  const newest = conversation.at(-1);
  const mark = newest ? `${conversation.length}|${newest.text}` : "";
  const seen = useRef(null);
  useEffect(() => {
    if (!snapshot) return;
    if (seen.current !== null && seen.current !== mark && mark) setTalking(true);
    seen.current = mark;
  }, [snapshot, mark]);
  const listRef = useStickToBottom(`${talking}${mark}`);
  const [today, now] = useToday();
  const setupNeeded = useSetupNeeded();

  const submit = (event) => {
    event.preventDefault();
    if (!text.trim()) return;
    say(text);
    setText("");
  };

  return (
    <div className="m-now">
      <div className="m-story">
        {setupNeeded ? (
          <div className="m-balloon m-setup">
            <p className="m-said">I can't answer yet, because no AI model is connected. A free Groq key takes a minute.</p>
            <button type="button" className="m-btn spot" onClick={onSetup}>
              Set up connections
            </button>
          </div>
        ) : null}
        {talking ? (
          <section className="m-convo-frame" aria-label="Conversation">
            <div className="m-head">
              <h2>Conversation</h2>
              <button type="button" className="m-btn" onClick={() => setTalking(false)}>
                Back to the map
              </button>
            </div>
            <div className="m-convo" ref={listRef}>
            {conversation.length === 0 ? (
              <p className="m-empty">Say “Nova…”, or type below. One conversation: Nova decides when to act.</p>
            ) : (
              conversation.slice(-30).map((m, i) =>
                m.role === "user" && m.source === "goal" ? (
                  <div key={i} className="m-me">
                    <div className="m-caption" title={m.text}>
                      <small>Standing goal</small>
                      <b>{goalText(m.text)}</b>
                    </div>
                  </div>
                ) : m.role === "user" ? (
                  <div key={i} className="m-me">
                    <div className="m-caption">
                      <b>{m.text}</b>
                    </div>
                  </div>
                ) : (
                  <div key={i} className="m-nova">
                    <span className="m-orb" aria-hidden="true" />
                    <div className="m-balloon">
                      <Said text={m.text} />
                    </div>
                  </div>
                ),
              )
            )}
              <Mission graph={graph} running={Boolean(snapshot?.agent_running)} />
            </div>
          </section>
        ) : (
          <section className="s-week" aria-label="Your projects this week">
            <h2>{hello(now, snapshot?.profile?.name)}</h2>
            <p>
              {briefly({ waiting: items.length, jobs: jobs.length, today, now })} {projects ? `${weekLine(projects)} ${nextLine(projects)}` : ""}
            </p>
            <Projects projects={projects} say={say} />
          </section>
        )}
        <div className="s-ask">
          <Unaddressed heard={snapshot?.unaddressed} say={say} />
          {!talking && newest ? (
            <button type="button" className="s-last" onClick={() => setTalking(true)}>
              <b>{newest.role === "user" ? "You" : "Nova"}</b>
              <span>{newest.role === "user" && newest.source === "goal" ? goalText(newest.text) : plain(newest.text)}</span>
              <em>Open conversation</em>
            </button>
          ) : null}
          <form className="m-compose" onSubmit={submit}>
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask Nova, or say its name" aria-label="Ask Nova" />
            <button type="submit" className="m-btn spot" disabled={!text.trim()}>
              Ask
            </button>
          </form>
        </div>
      </div>

      <aside className="m-rail">
        <NeedsYou items={items} active={active} />
        <section>
          <h2>Running</h2>
          <Running jobs={jobs} graph={graph} />
        </section>
        <section>
          <h2>Today</h2>
          <Today items={today} now={now} />
        </section>
      </aside>
    </div>
  );
}
