"use client";
import { useEffect, useRef, useState } from "react";
import { BASE, took } from "@/lib/site";

export default function Film({ jobs }) {
  const film = useRef(null);
  const [now, setNow] = useState(-1);
  useEffect(() => {
    // Anything on the page that names a moment in the film plays it from there.
    const go = (event) => {
      const link = event.target.closest?.("[data-at]");
      if (!link || event.metaKey || event.ctrlKey) return;
      event.preventDefault();
      film.current.currentTime = +link.dataset.at;
      film.current.play().catch(() => {});
      film.current.scrollIntoView({ block: "center" });
      film.current.focus({ preventScroll: true });
    };
    document.addEventListener("click", go);
    return () => document.removeEventListener("click", go);
  }, []);
  const tell = () => {
    const t = film.current.currentTime;
    setNow(jobs.findLastIndex((j) => t >= j.at));
  };
  return (
    <div className="screening">
      <figure>
        <video ref={film} id="film" controls playsInline preload="metadata" poster={`${BASE}/media/poster.jpg`} width="1920" height="1080" onTimeUpdate={tell}>
          <source src={`${BASE}/media/nova-demo.mp4`} type="video/mp4" />
          <track kind="captions" src={`${BASE}/media/nova-demo.vtt`} srcLang="en" label="English" />
        </video>
        <figcaption>Recorded on a demo computer with sample files. Every answer is Nova’s own. Long waits are sped up, and labelled where they are.</figcaption>
      </figure>
      <ol className="chapters">
        {jobs.map((job, i) => (
          <li key={job.name}>
            <a href="#film" data-at={job.at} aria-current={i === now || undefined}>
              <b>“{job.said}”</b>
              <span>{job.did}</span>
              <i>{took(job.seconds)}</i>
            </a>
          </li>
        ))}
      </ol>
    </div>
  );
}
