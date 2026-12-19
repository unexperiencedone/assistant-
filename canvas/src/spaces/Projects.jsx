import { useEffect, useMemo, useRef, useState } from "react";
import { getJSON } from "./api.js";
import { MAP_H, contours, placeHills, river } from "./relief.js";

// The owner's projects as a map sheet, and the same projects as a table under it. The map
// answers "where did my week go" at a glance; the table is what you read and press.

export function useProjects() {
  const [projects, setProjects] = useState(null);
  useEffect(() => {
    let cancelled = false;
    const load = () =>
      getJSON("/api/projects")
        .then((d) => !cancelled && setProjects(d.projects ?? []))
        .catch(() => !cancelled && setProjects((was) => was ?? []));
    load();
    const timer = setInterval(load, 5 * 60_000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);
  return projects;
}

export const spent = (seconds) => (seconds >= 5400 ? `${(seconds / 3600).toFixed(seconds >= 36000 ? 0 : 1)} h` : seconds >= 60 ? `${Math.round(seconds / 60)} min` : "none");

// Opened in an editor but no session or commit: there is no time to show, and "none" beside
// "Today" would read as a mistake.
const thisWeek = (p) => (p.seconds ? spent(p.seconds) : days(p.touched) < 7 ? "opened" : "none");

const days = (ts) => {
  const midnight = new Date().setHours(0, 0, 0, 0) / 1000;
  return ts >= midnight ? 0 : Math.ceil((midnight - ts) / 86400);
};
const when = (ts) => {
  const n = days(ts);
  return n === 0 ? "Today" : n === 1 ? "Yesterday" : `${n} days ago`;
};

/** One sentence about the week, from the numbers alone. */
export function weekLine(projects) {
  const total = projects.reduce((sum, p) => sum + p.seconds, 0);
  if (!total) return "No project time recorded this week.";
  const [a, b] = [...projects].sort((x, y) => y.seconds - x.seconds);
  if (a.seconds / total >= 0.5 || !b?.seconds) return `Most of your week went into ${a.name}.`;
  return `${a.name} and ${b.name} took most of your week.`;
}

export function nextLine(projects) {
  const unsaved = projects.filter((p) => days(p.touched) < 7 && p.uncommitted > 0);
  const quiet = projects.find((p) => days(p.touched) >= 2 && days(p.touched) < 7);
  const parts = [];
  if (unsaved.length) parts.push(`${unsaved[0].name} has ${unsaved[0].uncommitted} changed file${unsaved[0].uncommitted === 1 ? "" : "s"} not committed`);
  if (quiet) parts.push(`${quiet.name} has not moved for ${days(quiet.touched)} days`);
  return parts.length ? `${parts.join(", and ")}.` : "";
}

function Map({ projects, picked, onPick }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width / 20) * 20));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  const sheet = useMemo(() => {
    if (!width || !projects.length) return null;
    const hills = placeHills(projects, width);
    return { hills, lines: contours(hills, width), river: river(hills, width) };
  }, [projects, width]);
  return (
    <div className="s-map" ref={box}>
      {sheet ? (
        <svg viewBox={`0 0 ${width} ${MAP_H}`} preserveAspectRatio="none" role="img" aria-label="Your projects drawn as hills. The more time this week, the higher the hill. The table below has the same numbers.">
          <path className="river" d={sheet.river} />
          {sheet.lines.map((line, i) => (
            <path key={line.level} className={`contour${line.index ? " index" : ""}`} d={line.d} style={{ animationDelay: `${(sheet.lines.length - i) * 22}ms` }} />
          ))}
          {sheet.hills.map((h) => {
            const name = h.name.length > 22 ? `${h.name.slice(0, 21)}…` : h.name;
            const left = h.x + 14 + name.length * 9 > width;
            return (
              <g key={h.name} className={`peak${picked === h.name ? " on" : ""}`} transform={`translate(${h.x} ${h.y})`} onClick={() => onPick(picked === h.name ? "" : h.name)}>
                <rect x={left ? -14 - name.length * 9 : -12} y="-18" width={name.length * 9 + 30} height="44" fill="transparent" />
                <path d="M0 -7l7 12h-14z" />
                <text x={left ? -13 : 13} y="4" textAnchor={left ? "end" : "start"}>
                  {name}
                </text>
                <text className="h" x={left ? -13 : 13} y="21" textAnchor={left ? "end" : "start"}>
                  {thisWeek(h)}
                </text>
              </g>
            );
          })}
        </svg>
      ) : null}
    </div>
  );
}

export default function Projects({ projects, say }) {
  const [picked, setPicked] = useState("");
  if (!projects) return <div className="s-map loading" aria-busy="true" />;
  if (!projects.length) return <p className="m-empty">No projects found yet. Nova looks in the folders listed under [proactive] roots in config.toml.</p>;
  return (
    <>
      <Map projects={projects} picked={picked} onPick={setPicked} />
      <table className="s-table">
        <thead>
          <tr>
            <th>Project</th>
            <th>Where you left off</th>
            <th>Last worked</th>
            <th className="num" title="From your Claude Code sessions and commits there, pauses left out">
              This week
            </th>
          </tr>
        </thead>
        {projects.map((p) => {
          const on = picked === p.name;
          return (
            <tbody key={p.name} className={on ? "on" : ""}>
              <tr>
                <td>
                  <button type="button" className="s-link" aria-expanded={on} onClick={() => setPicked(on ? "" : p.name)}>
                    {p.name}
                  </button>
                </td>
                <td className="left">{p.left || "Nothing recorded"}</td>
                <td>{when(p.touched)}</td>
                <td className="num">{thisWeek(p)}</td>
              </tr>
              {on ? (
                <tr className="more">
                  <td colSpan={4}>
                    <div>
                      <p>
                        {p.branch ? `On ${p.branch}. ` : ""}
                        {p.uncommitted ? `${p.uncommitted} changed file${p.uncommitted === 1 ? "" : "s"} not committed. ` : "Everything is committed. "}
                        {p.unpushed ? `${p.unpushed} commit${p.unpushed === 1 ? "" : "s"} not pushed. ` : ""}
                        {p.open.length ? `To do: ${p.open.join("; ")}.` : ""}
                      </p>
                      <button type="button" className="m-btn" onClick={() => say(`What should I do next in ${p.name}?`)}>
                        Ask what's next
                      </button>
                    </div>
                  </td>
                </tr>
              ) : null}
            </tbody>
          );
        })}
      </table>
    </>
  );
}
