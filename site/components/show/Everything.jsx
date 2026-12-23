"use client";
// Every feature, by name. One group open at a time; lib/features.json is the only list.
import Link from "next/link";
import { useState } from "react";
import groups from "@/lib/features.json";
import { BASE } from "@/lib/site";

export default function Everything() {
  const [open, set] = useState(groups[0].id);
  return (
    <div className="names">
      {groups.map((g) => (
        <section key={g.id} data-on={g.id === open || undefined}>
          <h3><button type="button" aria-expanded={g.id === open} aria-controls={`g-${g.id}`} onClick={() => set(g.id === open ? "" : g.id)}>{g.name}<span>{g.items.length}</span></button></h3>
          <div className="fold" id={`g-${g.id}`}>
            <div>
              <dl>
                {g.items.map((f) => (
                  <div key={f.name}>
                    <dt><Link href={`/docs/${f.page}/`} transitionTypes={["forward"]}>{f.name}</Link></dt>
                    <dd>{f.text}</dd>
                  </div>
                ))}
              </dl>
              {g.pic ? <img src={g.pic.startsWith("media/") ? `${BASE}/${g.pic}.png` : `${BASE}/shots/${g.pic}.webp`} alt="" loading="lazy" /> : null}
            </div>
          </div>
        </section>
      ))}
    </div>
  );
}
