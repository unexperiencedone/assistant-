"use client";
// A screenshot. Click it to see it full size.
import { useRef } from "react";
import { BASE } from "@/lib/site";

export default function Shot({ name, alt, w = 2000, h = 1250, narrow, children }) {
  const big = useRef(null);
  const src = name.includes(".") ? `${BASE}/${name}` : `${BASE}/shots/${name}.webp`;
  return (
    <figure className={`shot ${narrow ? "narrow" : ""}`}>
      <button type="button" aria-label={`Enlarge: ${alt}`} onClick={() => big.current.showModal()}><img src={src} width={w} height={h} alt={alt} loading="lazy" /></button>
      {children ? <figcaption>{children}</figcaption> : null}
      <dialog ref={big} className="big" aria-label={alt} onClick={() => big.current.close()}>
        <img src={src} width={w} height={h} alt="" loading="lazy" />
        <button type="button" className="quiet">Close</button>
      </dialog>
    </figure>
  );
}
