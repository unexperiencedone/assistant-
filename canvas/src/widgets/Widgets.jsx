import Said from "../Said.jsx";
import { useEffect, useMemo, useRef, useState } from "react";
import Update from "../spaces/Update.jsx";
import { getJSON, postJSON, typing } from "../spaces/api.js";

// Widgets mode (assistant/ui/shell.py): instead of a full dashboard, three small windows
// that float above everything, each its own frameless, transparent page.
//
//   #orb      the floating Nova button. Click: the task panel. Right-click (or M): the monitor.
//   #panel    what you asked for and how it is going, plus the facts that go with it
//   #monitor  what Nova is doing right now, with which tools and apps; folds to a strip
//
// Each one moves: drag the orb itself or a window's header, or focus it and use the arrow
// keys (Shift for bigger steps). The panel and the monitor resize from any edge or the
// corner grip. On GNOME the drag is handed to the compositor (shell.py widget_drag), since
// a Wayland window can't move itself; where each settles is remembered.
//
// Same grammar as the canvas (DESIGN.md): paper panels in square ink frames, the orb and
// balloons the only curves, one spot pink per cluster for what is live.

const LIVE = new Set(["listening", "transcribing", "thinking", "speaking"]);

function useStatus(snapshot, connected) {
  const status = snapshot?.status ?? "idle";
  const working = Boolean(snapshot?.agent_running) || (snapshot?.live?.running?.length ?? 0) > 0;
  const word = !connected ? "offline" : working ? "working" : status;
  return { word, live: connected && (working || LIVE.has(status)) };
}

function window_(name, action = "toggle") {
  return postJSON(`/api/window/${name}`, { action });
}

// -- moving and sizing (shell.py: widget_drag / widget_resize / widget_nudge / ...) ----------
const api = () => window.pywebview?.api;
// Who moves the window: Nova itself (GNOME's compositor on Linux, Nova following the mouse
// on Windows) or pywebview's own drag region. The window says so in widget_state; until it
// answers, Linux is the guess.
let NATIVE = /Linux/.test(navigator.userAgent);
const INTERACTIVE = "button, input, textarea, select, a, [data-no-drag]";

function nudgeKeys(name) {
  return (event) => {
    const step = event.shiftKey ? 64 : 16;
    const move = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key];
    if (!move) return false;
    event.preventDefault();
    api()?.widget_nudge?.(name, move[0], move[1]);
    return true;
  };
}

/** A window's header: drag it with the mouse, or focus it and press the arrow keys. */
function Handle({ name, label, className = "", children }) {
  const keys = nudgeKeys(name);
  return (
    <header
      className={`w-head w-handle ${NATIVE ? "" : "pywebview-drag-region"} ${className}`}
      tabIndex={0}
      aria-label={`${label}. Drag to move, or use the arrow keys`}
      title="Drag to move"
      onPointerDown={(event) => {
        if (event.button !== 0 || event.target.closest(INTERACTIVE)) return;
        if (NATIVE) {
          event.preventDefault();
          api()?.widget_drag?.(name);
        }
      }}
      onKeyDown={(event) => { if (event.target === event.currentTarget) keys(event); }}
    >
      {children}
    </header>
  );
}

const EDGES = ["n", "s", "e", "w", "ne", "nw", "se", "sw"];

/** Resize from any edge of the window, or the visible corner grip. */
function Edges({ name }) {
  if (!NATIVE) return null;
  const grab = (edge) => (event) => {
    if (event.button !== 0) return;
    event.preventDefault();
    api()?.widget_resize?.(name, edge);
  };
  return (
    <>
      {EDGES.map((edge) => <div key={edge} className={`w-edge ${edge}`} aria-hidden="true" onPointerDown={grab(edge)} />)}
      <span className="w-grip" title="Drag to resize" aria-hidden="true" onPointerDown={grab("se")}>
        <svg viewBox="0 0 12 12" width="12" height="12"><path d="M11 3 3 11M11 7 7 11" stroke="currentColor" strokeWidth="2" /></svg>
      </span>
    </>
  );
}

/** The widget windows' own state (is the monitor shown, folded), asked when it matters. */
function useWidgetState() {
  const [state, setState] = useState({ monitor: true, folded: false });
  const refresh = () => {
    const ask = api()?.widget_state;
    if (ask) ask().then((s) => {
      if (!s) return;
      if ("native_drag" in s) NATIVE = Boolean(s.native_drag);
      setState(s);
    }).catch(() => {});
  };
  useEffect(() => {
    window.addEventListener("pywebviewready", refresh);
    document.addEventListener("visibilitychange", refresh);
    refresh();
    return () => {
      window.removeEventListener("pywebviewready", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);
  return [state, refresh, setState];
}

function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function seconds(n) {
  const s = Math.round(n || 0);
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}

function toolWord(tool) {
  return (tool || "").replace(/^mcp__[^_]+__/, "").replace(/_/g, " ");
}

/** Everything the monitor and panel show about work in flight, from the live slice. */
function useWork(snapshot) {
  const live = snapshot?.live ?? { running: [], recent: [], macro: "" };
  return useMemo(() => {
    const running = live.running ?? [];
    const recent = live.recent ?? [];
    // The tools and apps in use: the tools the running jobs use,
    // and whatever app or page those commands name.
    const tools = new Map();
    for (const c of [...running.map((j) => j.command).filter(Boolean), ...recent].slice(0, 10)) {
      if (c.tool) tools.set(`tool:${c.tool}`, { kind: "tool", name: toolWord(c.tool), ok: c.ok });
    }
    if (live.macro) tools.set(`auto:${live.macro}`, { kind: "automation", name: live.macro });
    return { running, recent, macro: live.macro, tools: [...tools.values()].slice(0, 8) };
  }, [live]);
}

// -- the floating button -------------------------------------------------------------------
export function OrbWindow({ snapshot, connected }) {
  useWidgetState();   // only for native_drag: who moves this window
  const { word, live } = useStatus(snapshot, connected);
  const count = snapshot?.inbox?.count ?? 0;
  // Press and move: GNOME drags the orb. Press and let go: it was a click.
  const press = useRef(null);
  const dragged = useRef(false);
  const keys = nudgeKeys("orb");
  useEffect(() => document.documentElement.classList.add("w-root"), []);
  return (
    <div className={`w-orb-window ${NATIVE ? "" : "pywebview-drag-region"}`}>
      <button
        type="button"
        className="w-orb-btn"
        aria-label={`Nova, ${word}. Enter opens your tasks, M shows or hides the monitor, arrow keys move the button`}
        aria-keyshortcuts="Enter M ArrowUp ArrowDown ArrowLeft ArrowRight"
        title={`Nova: ${word}. Click: your tasks · right-click: monitor · drag to move`}
        onPointerDown={(event) => {
          dragged.current = false;
          press.current = event.button === 0 ? { x: event.clientX, y: event.clientY } : null;
          // Keep the moves coming once the pointer leaves the 60-pixel window.
          if (press.current) event.currentTarget.setPointerCapture?.(event.pointerId);
        }}
        onPointerMove={(event) => {
          const start = press.current;
          if (!start || !(event.buttons & 1) || dragged.current) return;
          if (Math.hypot(event.clientX - start.x, event.clientY - start.y) > 4 && NATIVE) {
            dragged.current = true;
            press.current = null;
            api()?.widget_drag?.("orb");
          }
        }}
        onPointerUp={() => { press.current = null; }}
        onClick={() => { if (!dragged.current) window_("panel"); dragged.current = false; }}
        onContextMenu={(event) => {
          event.preventDefault();
          window_("monitor");
        }}
        onKeyDown={(event) => {
          if (keys(event)) return;
          if (event.key === "m" || event.key === "M") window_("monitor");
        }}
      >
        <span className={`m-orb${live ? " live" : ""}`} aria-hidden="true" />
      </button>
      {count > 0 && <span className="w-badge" aria-label={`${count} waiting on you`}>{count}</span>}
    </div>
  );
}

// -- the mini monitor ----------------------------------------------------------------------
export function MonitorWindow({ snapshot, connected }) {
  const { word, live } = useStatus(snapshot, connected);
  const work = useWork(snapshot);
  const [, tick] = useState(0);
  const [state, , setState] = useWidgetState();
  const folded = Boolean(state.folded);
  // The slice says how long a job had run when it was sent; count on from that moment.
  const received = useRef({ at: Date.now() / 1000, slice: null });
  if (received.current.slice !== snapshot?.live) received.current = { at: Date.now() / 1000, slice: snapshot?.live };
  useEffect(() => {
    document.documentElement.classList.add("w-root");
    const timer = setInterval(() => tick((n) => n + 1), 1000);   // the seconds keep counting
    return () => clearInterval(timer);
  }, []);
  const fold = () => {
    const next = !folded;
    setState((s) => ({ ...s, folded: next }));
    const call = api()?.widget_fold;
    if (call) call("monitor", next).catch(() => {});
  };
  const job = work.running[0];
  const headline = job ? job.label || "Working" : work.macro ? `Running ${work.macro}` : "";
  return (
    <section className={`w-frame w-monitor${folded ? " folded" : ""}`} aria-label="What Nova is doing">
      <Handle name="monitor" label="Nova's monitor">
        <span className={`m-orb${live ? " live" : ""}`} style={{ width: 16, height: 16 }} aria-hidden="true" />
        <span className="w-title">{folded && headline ? headline : "Monitor"}</span>
        <span className="w-state">{word}</span>
        <span className="w-tools">
          <button type="button" className="w-x" aria-label={folded ? "Unfold the monitor" : "Fold the monitor to a strip"}
                  aria-expanded={!folded} title={folded ? "Unfold" : "Fold to a strip"} onClick={fold}>
            {folded ? "+" : "−"}
          </button>
          <button type="button" className="w-x" aria-label="Hide the monitor (Ctrl+Alt+M brings it back)"
                  title="Hide (Ctrl+Alt+M or right-click the orb brings it back)" onClick={() => window_("monitor", "hide")}>×</button>
        </span>
      </Handle>
      {/* Read out by screen readers when what Nova is doing changes. */}
      <p className="w-sr" aria-live="polite">{headline ? `Nova: ${headline}` : `Nova is ${word}`}</p>
      {!folded && (
        <div className="w-body">
          {job ? (
            <div className="w-now">
              <div className="w-job">
                <i className="m-mark live" />
                <div>
                  <strong>{headline}</strong>
                  <small>
                    {[job.phase, seconds(job.seconds + (Date.now() / 1000 - received.current.at))]
                      .filter(Boolean).join(" · ")}
                  </small>
                </div>
              </div>
              {job.command && (
                <p className="w-cmd">
                  <b>{toolWord(job.command.tool)}</b> {job.command.target}
                </p>
              )}
              {work.running.length > 1 && <p className="w-more">+ {work.running.length - 1} more running</p>}
            </div>
          ) : work.macro ? (
            <div className="w-now"><div className="w-job"><i className="m-mark live" /><strong>{headline}</strong></div></div>
          ) : (
            <p className="w-idle">{connected ? "Nothing running. Say “Nova, …” or click the button." : "Nova isn't connected."}</p>
          )}
          {work.tools.length > 0 && (
            <ul className="w-chips" aria-label="Tools and apps in use">
              {work.tools.map((t) => (
                <li key={`${t.kind}:${t.name}`} className={`w-chip ${t.kind}${t.ok === false ? " failed" : ""}`}>{t.name}</li>
              ))}
            </ul>
          )}
          {work.recent.length > 0 && (
            <ol className="w-recent" aria-label="Just done">
              {work.recent.slice(0, 4).map((c, i) => (
                <li key={i}>
                  <i className={`m-mark${c.ok === false ? "" : c.ok ? " done" : " live"}`} />
                  <span><b>{toolWord(c.tool)}</b> {c.target}</span>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
      {!folded && <Edges name="monitor" />}
    </section>
  );
}

// -- the task panel ------------------------------------------------------------------------
function pairs(conversation) {
  // Each request you made, with the reply that followed it, newest first.
  const out = [];
  let current = null;
  for (const m of conversation ?? []) {
    if (m.role === "user" && m.source === "goal") {
      current = null;   // a standing goal firing is Nova's request, not yours: not listed
    } else if (m.role === "user") {
      current = { asked: m.text, at: m.ts, source: m.source, answer: "" };
      out.push(current);
    } else if (m.role === "assistant" && current && !current.answer) {
      current.answer = m.text;
    }
  }
  return out.reverse();
}

function Facts({ facts }) {
  if (!facts) return null;
  const laptop = facts.laptop;
  const playing = facts.playing;
  const came = facts.came_in;
  return (
    <div className="w-facts">
      {facts.today && (
        <article className="w-card">
          <h4>Today</h4>
          <p>{facts.today}</p>
        </article>
      )}
      {laptop && (
        <article className="w-card">
          <h4>This laptop</h4>
          <dl className="w-stats">
            <div><dt>CPU</dt><dd>{laptop.cpu ?? "–"}%</dd></div>
            <div><dt>Memory</dt><dd>{laptop.memory ?? "–"}%</dd></div>
            {laptop.battery && <div><dt>Battery</dt><dd>{laptop.battery.percent}%</dd></div>}
            {laptop.temp != null && <div><dt>Temp</dt><dd>{laptop.temp}°</dd></div>}
          </dl>
          <p className="w-said">{laptop.said}</p>
        </article>
      )}
      {playing && (
        <article className="w-card">
          <h4>Playing</h4>
          <p><strong>{playing.title}</strong>{playing.artist ? ` — ${playing.artist}` : ""}</p>
          <small>{playing.status} · {playing.player}</small>
        </article>
      )}
      {came && (
        <article className="w-card">
          <h4>Came in <small>{came.count}</small></h4>
          {came.items.length ? (
            <ul className="w-came">
              {came.items.slice(0, 3).map((n, i) => (
                <li key={i}><b>{n.app}</b> {n.title}</li>
              ))}
            </ul>
          ) : <p>Nothing new.</p>}
        </article>
      )}
    </div>
  );
}

// -- a question a job is waiting on (assistant/clarify) ------------------------------------
// Keys 1-4 pick, R reads it again, Esc in the box clears it. The same answer by voice
// ("the second one", "say the options again") takes the same path on the server.
function QuestionCard({ question, queued }) {
  const [other, setOther] = useState("");
  const [picked, setPicked] = useState([]);
  const [said, setSaid] = useState("");
  const [now, setNow] = useState(Date.now() / 1000);
  const id = question.id;
  const options = question.options || [];

  useEffect(() => { setOther(""); setPicked([]); setSaid(""); }, [id]);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(timer);
  }, []);

  const answer = (body) => postJSON("/api/clarify/answer", { id, ...body })
    .then((r) => setSaid(r?.said || "")).catch(() => setSaid("Couldn't send that."));
  const choose = (n) => {
    if (question.multi) setPicked((p) => (p.includes(n) ? p.filter((x) => x !== n) : [...p, n]));
    else answer({ choice: [n], how: "key" });
  };

  useEffect(() => {
    const keys = (event) => {
      if (typing(event)) return;
      const n = Number(event.key);
      if (n >= 1 && n <= options.length) { event.preventDefault(); choose(n); }
      else if (event.key === "r" || event.key === "R") postJSON("/api/clarify/repeat", {});
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  });

  const left = Math.max(0, Math.round(question.deadline - now));
  const clock = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  const fallback = question.risky || !options.length
    ? `Waits for you · ${clock}`
    : `Takes “${options[0].label}” in ${clock}`;

  return (
    <section className="w-question" aria-label="Nova needs an answer" role="dialog">
      <p className="m-balloon w-q-text">{question.text}</p>
      <ol className="w-q-options">
        {options.map((option, i) => (
          <li key={option.label}>
            <button type="button" className={`w-q-option${i === 0 ? " recommended" : ""}${picked.includes(i + 1) ? " picked" : ""}`}
                    onClick={() => choose(i + 1)} aria-pressed={question.multi ? picked.includes(i + 1) : undefined}>
              <kbd>{i + 1}</kbd>
              <span>
                <strong>{option.label}{i === 0 && <em> recommended</em>}</strong>
                {option.description && <small>{option.description}</small>}
              </span>
            </button>
          </li>
        ))}
      </ol>
      {question.multi && (
        <button type="button" className="m-btn spot w-q-done" disabled={!picked.length}
                onClick={() => answer({ choice: picked, how: "click" })}>Done</button>
      )}
      {question.allow_other && (
        <form className="w-q-other" onSubmit={(e) => { e.preventDefault(); if (other.trim()) answer({ other, how: "typed" }); }}>
          <input value={other} onChange={(e) => setOther(e.target.value)} placeholder="Or say it in your own words…"
                 aria-label="Your own answer" onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setOther(""); } }} />
          <button type="submit" className="m-btn" disabled={!other.trim()}>Send</button>
        </form>
      )}
      <div className="w-q-foot">
        <span className={question.risky ? "w-q-risky" : ""}>{fallback}</span>
        {queued > 0 && <span>{queued} more after this</span>}
        <button type="button" className="w-link" onClick={() => postJSON("/api/clarify/repeat", {})} title="Read it again (R)">Read again</button>
        <button type="button" className="w-link" onClick={() => postJSON("/api/clarify/cancel", { id })}>Don't ask</button>
      </div>
      {said && <p className="w-q-said" role="status">{said}</p>}
    </section>
  );
}

export function PanelWindow({ snapshot, connected, say }) {
  const { word, live } = useStatus(snapshot, connected);
  const work = useWork(snapshot);
  const [text, setText] = useState("");
  const [facts, setFacts] = useState(null);
  const [open, setOpen] = useState(0);
  const requests = useMemo(() => pairs(snapshot?.conversation).slice(0, 4), [snapshot?.conversation]);
  const plan = snapshot?.plan;
  const waiting = snapshot?.inbox?.count ?? 0;
  const [widgets, refreshWidgets] = useWidgetState();

  useEffect(() => {
    document.documentElement.classList.add("w-root");
    let stop = false;
    const load = () => document.visibilityState === "visible" &&
      getJSON("/api/widgets").then((d) => !stop && setFacts(d)).catch(() => {});
    load();
    const timer = setInterval(load, 20000);
    const keys = (event) => {
      if (event.key === "Escape" && !typing(event)) window_("panel", "hide");
    };
    window.addEventListener("keydown", keys);
    document.addEventListener("visibilitychange", load);
    return () => {
      stop = true;
      clearInterval(timer);
      window.removeEventListener("keydown", keys);
      document.removeEventListener("visibilitychange", load);
    };
  }, []);

  const send = (event) => {
    event.preventDefault();
    if (!text.trim()) return;
    say(text);
    setText("");
  };

  return (
    <section className="w-frame w-panel" aria-label="Your tasks">
      <Handle name="panel" label="Nova's task panel">
        <span className={`m-orb${live ? " live" : ""}`} style={{ width: 18, height: 18 }} aria-hidden="true" />
        <span className="w-title">Nova</span>
        <span className="w-state">{word}</span>
        <span className="w-tools">
          <button type="button" className={`w-toggle${widgets.monitor ? " on" : ""}`} aria-pressed={Boolean(widgets.monitor)}
                  title="Show or hide the monitor (Ctrl+Alt+M)"
                  onClick={() => window_("monitor").then(() => setTimeout(refreshWidgets, 250))}>Monitor</button>
          <button type="button" className="w-link" title="Open the full canvas" onClick={() => window_("canvas", "show")}>Canvas</button>
          <button type="button" className="w-x" aria-label="Close the panel (Esc)" title="Close (Esc)" onClick={() => window_("panel", "hide")}>×</button>
        </span>
      </Handle>

      <Update release={snapshot?.update} />

      {snapshot?.clarify?.question && (
        <QuestionCard question={snapshot.clarify.question} queued={snapshot.clarify.queued ?? 0} />
      )}

      <form className="w-ask" onSubmit={send}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask Nova to do something…" aria-label="Ask Nova"
               autoFocus={!snapshot?.clarify?.question} />
        <button type="submit" className="m-btn spot" disabled={!text.trim() || !connected}>Send</button>
      </form>

      <div className="w-scroll">
        {(work.running.length > 0 || plan?.steps?.length > 0) && (
          <section className="w-section">
            <h3>Working on</h3>
            {work.running.map((job) => (
              <div key={job.task} className="w-job">
                <i className="m-mark live" />
                <div>
                  <strong>{job.label || "A task"}</strong>
                  <small>{[job.phase, job.command && `${toolWord(job.command.tool)} ${job.command.target ?? ""}`].filter(Boolean).join(" · ")}</small>
                </div>
              </div>
            ))}
            {plan?.steps?.length > 0 && (
              <ol className="w-steps" aria-label={plan.title || "Plan"}>
                {plan.steps.slice(0, 6).map((step, i) => (
                  <li key={i} className={step.status}>
                    <i className={`m-mark${step.status === "done" ? " done" : step.status === "running" ? " live" : ""}`} />
                    <span>{step.text}</span>
                  </li>
                ))}
              </ol>
            )}
          </section>
        )}

        <section className="w-section">
          <h3>You asked</h3>
          {requests.length === 0 && <p className="w-idle">Nothing yet today. Ask above, or say “Nova, …”.</p>}
          {requests.map((r, i) => (
            <article key={`${r.at}-${i}`} className={`w-request${open === i ? " open" : ""}`}>
              <button type="button" className="w-asked" onClick={() => setOpen(open === i ? -1 : i)} aria-expanded={open === i}>
                <span>{r.asked}</span>
                <small>{ago(r.at)}</small>
              </button>
              {open === i && (
                r.answer
                  ? <Said text={r.answer} className="m-balloon w-answer" />
                  : <p className="w-idle">{work.running.length ? "Working on it…" : "No reply yet."}</p>
              )}
            </article>
          ))}
        </section>

        {waiting > 0 && (
          <button type="button" className="m-btn w-needs" onClick={() => window_("canvas", "show")}>
            {waiting} waiting on you
          </button>
        )}

        <section className="w-section">
          <h3>Facts</h3>
          <Facts facts={facts} />
        </section>
      </div>
      <Edges name="panel" />
    </section>
  );
}
