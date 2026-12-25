"use client";
import { useEffect, useState } from "react";
import { DOWNLOADS, RELEASE, REPO } from "@/lib/site";
import { FILES, mine } from "./Downloads";

const KEY = "nova-release-seen";

/** A small note that a new stable version is out. Closing it once is enough. */
export default function Release() {
  const [os, setOs] = useState("");
  useEffect(() => {
    let seen = "";
    try { seen = localStorage.getItem(KEY); } catch {}
    if (seen === RELEASE.version) return;
    // After the page has had its opening, never over it.
    const timer = setTimeout(() => setOs(/Android|iPhone|iPad|Mobile/.test(navigator.userAgent) ? "phone" : mine()), 6000);
    return () => clearTimeout(timer);
  }, []);
  if (!os) return null;
  const close = () => {
    try { localStorage.setItem(KEY, RELEASE.version); } catch {}
    setOs("");
  };
  return (
    <aside className="release" aria-label="New version">
      <p><b>Nova {RELEASE.version} is out</b>{RELEASE.line}</p>
      <div>
        {os === "phone" ? null : <a className="now" href={`${DOWNLOADS}/${FILES[os][1]}`} onClick={close}>{FILES[os][0]}</a>}
        <a href={`${REPO}/releases/tag/v${RELEASE.version}`}>What’s new</a>
        <button type="button" onClick={close}>Close</button>
      </div>
    </aside>
  );
}
