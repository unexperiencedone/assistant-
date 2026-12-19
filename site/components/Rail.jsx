"use client";
// The guide's side menu, with search over every page.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, ViewTransition } from "react";
import { at, GROUPS, PAGES } from "@/lib/docs";
import { BASE } from "@/lib/site";
import Word from "./Word";

const way = (from, to) => [to >= from ? "forward" : "back"];

function find(index, words) {
  const terms = words.toLowerCase().split(/\s+/).filter(Boolean);
  return index.map((part) => {
    const [head, body] = [`${part.page} ${part.name}`.toLowerCase(), part.text.toLowerCase()];
    if (!terms.every((t) => head.includes(t) || body.includes(t))) return null;
    const score = terms.reduce((s, t) => s + (head.includes(t) ? 10 : 0) + Math.min(4, body.split(t).length - 1), 0);
    const hit = Math.max(0, body.indexOf(terms.find((t) => body.includes(t)) ?? "") - 30);
    const where = hit ? part.text.indexOf(" ", hit) + 1 : 0;
    return { ...part, score, bit: `${where ? "…" : ""}${part.text.slice(where, where + 110).replace(/\s+\S*$/, "")}…` };
  }).filter(Boolean).sort((a, b) => b.score - a.score).slice(0, 8);
}

export default function Rail() {
  const here = at(usePathname());
  const [words, setWords] = useState("");
  const [index, setIndex] = useState(null);
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const load = () => { if (!index) fetch(`${BASE}/search.json`).then((r) => r.json()).then(setIndex).catch(() => {}); };
  useEffect(() => {
    const key = (e) => {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || /INPUT|TEXTAREA/.test(document.activeElement.tagName)) return;
      e.preventDefault(); setOpen(true); requestAnimationFrame(() => box.current.focus());
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const leave = () => { setWords(""); setOpen(false); };
  const hits = words.trim() && index ? find(index, words) : null;
  return (
    <div className="rail" data-open={open || undefined}>
      <ViewTransition name="shell" share="shell" default="none"><div className="shell" /></ViewTransition>
      <ViewTransition enter="late" default="none">
        <div className="inside">
          <div className="brand">
            <Word />
            <button type="button" className="menu" aria-expanded={open} aria-controls="contents" onClick={() => setOpen(!open)}>{open ? "Close" : PAGES[here].title}</button>
          </div>
          <div id="contents" className="contents">
            <form role="search" onSubmit={(e) => e.preventDefault()}>
              <input ref={box} type="search" aria-label="Search the guide" placeholder="Search the guide ( / )" value={words} onFocus={load} onChange={(e) => setWords(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setWords("")} />
            </form>
            {hits ? (
              <ul className="hits" aria-live="polite">
                {hits.map((h) => <li key={h.href}><Link href={h.href} onClick={leave} transitionTypes={way(here, at(h.href.split("#")[0]))}><b>{h.name || h.page}</b>{h.name ? <i>{h.page}</i> : null}<span>{h.bit}</span></Link></li>)}
                {hits.length ? null : <li className="none">Nothing in the guide matches that. Try one word, like “key” or “tray”.</li>}
              </ul>
            ) : (
              <nav aria-label="Guide">
                {GROUPS.map((g) => (
                  <section key={g.name}>
                    <h2>{g.name}</h2>
                    <ul>{g.pages.map((p) => {
                      const n = PAGES.findIndex((q) => q.slug === p.slug);
                      return <li key={p.slug}><Link href={PAGES[n].href} aria-current={n === here ? "page" : undefined} onClick={leave} transitionTypes={way(here, n)}>{p.title}</Link></li>;
                    })}</ul>
                  </section>
                ))}
              </nav>
            )}
          </div>
        </div>
      </ViewTransition>
    </div>
  );
}
