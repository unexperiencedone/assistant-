// Everything Nova does, in one list. lib/features.json is the only place it is written.
import Link from "next/link";
import groups from "@/lib/features.json";
import Shot from "./Shot";

export default function Features({ pictures }) {
  return (
    <div className="features">
      {groups.map((g) => (
        <section key={g.id} aria-labelledby={`f-${g.id}`}>
          <div>
            <h3 id={`f-${g.id}`}>{g.name}</h3>
            {pictures && g.pic ? <Shot name={g.pic.startsWith("media/") ? `${g.pic}.png` : g.pic} w={1600} h={1000} alt={`Nova: ${g.name.toLowerCase()}`} /> : null}
          </div>
          <dl>
            {g.items.map((f) => (
              <div key={f.name}>
                <dt><Link href={`/docs/${f.page}/`} transitionTypes={["forward"]}>{f.name}</Link></dt>
                <dd>{f.text}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
    </div>
  );
}
