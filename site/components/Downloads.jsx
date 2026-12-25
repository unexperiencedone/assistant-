"use client";
import { useSyncExternalStore } from "react";
import { DOWNLOADS } from "@/lib/site";

export const FILES = { windows: ["Download for Windows", "Nova-Setup.exe"], linux: ["Download for Ubuntu", "Nova-Setup.deb"] };
export const mine = () => (/Linux/.test(navigator.userAgent) && !/Android/.test(navigator.userAgent) ? "linux" : "windows");

export default function Downloads() {
  const first = useSyncExternalStore(() => () => {}, mine, () => "windows");
  const order = first === "linux" ? ["linux", "windows"] : ["windows", "linux"];
  return (
    <div className="gets">
      {order.map((os) => <a key={os} className={`get ${os === first ? "spot" : ""}`} href={`${DOWNLOADS}/${FILES[os][1]}`}>{FILES[os][0]}</a>)}
    </div>
  );
}
