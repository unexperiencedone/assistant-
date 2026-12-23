"use client";
// One page of the guide: its heading, the text, "on this page", and the way on.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, ViewTransition } from "react";
import { at, PAGES } from "@/lib/docs";
import { guide } from "@/lib/facts";
import toc from "@/lib/made/toc";
import Facts from "./Facts";

const turn = { forward: "forward", back: "back", default: "none" };

export default function Sheet({ children }) {
  const n = at(usePathname());
  const page = PAGES[n];
  const parts = toc[page.href] || [];
  const [now, setNow] = useState(0);
  useEffect(() => {
    const heads = parts.map((p) => document.getElementById(p.id)).filter(Boolean);
    const look = () => {
      const end = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4;
      setNow(end ? heads.length - 1 : Math.max(0, heads.findLastIndex((h) => h.getBoundingClientRect().top < 160)));
    };
    look();
    window.addEventListener("scroll", look, { passive: true });
    return () => window.removeEventListener("scroll", look);
  }, [parts]);
  return (
    <ViewTransition key={page.href} enter={turn} exit={turn} default="none">
      <div className="sheet">
        <Facts of={guide(page.slug)} />
        <main id="main" className="prose">
          <h1>{page.title}</h1>
          <p className="lead">{page.lead}</p>
          {children}
          <nav className="onward" aria-label="Next and previous page">
            {PAGES[n + 1] ? <Link className="next" href={PAGES[n + 1].href} transitionTypes={["forward"]}><span>Next</span><b>{PAGES[n + 1].title}</b></Link> : null}
            {n ? <Link className="prev" href={PAGES[n - 1].href} transitionTypes={["back"]}><span>Before this</span><b>{PAGES[n - 1].title}</b></Link> : null}
          </nav>
        </main>
        {parts.length > 1 ? (
          <aside className="here" aria-label="On this page" style={{ "--now": now, "--of": parts.length }}>
            <ol>{parts.map((p, i) => <li key={p.id}><a href={`#${p.id}`} aria-current={i === now || undefined}>{p.name}</a></li>)}</ol>
          </aside>
        ) : null}
      </div>
    </ViewTransition>
  );
}
