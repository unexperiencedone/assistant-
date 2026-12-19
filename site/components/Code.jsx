"use client";
import { useRef, useState } from "react";

export default function Code({ children }) {
  const box = useRef(null);
  const [done, set] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(box.current.innerText.trimEnd()).catch(() => {});
    set(true);
    setTimeout(() => set(false), 1600);
  };
  return (
    <div className="code">
      <pre ref={box} tabIndex={0}>{children}</pre>
      <button type="button" className="quiet" onClick={copy}>{done ? "Copied" : "Copy"}</button>
    </div>
  );
}
