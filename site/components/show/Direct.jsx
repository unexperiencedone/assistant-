"use client";
// The one place that ties scroll to what you see. Scenes are tall sections with a sticky
// stage inside, so nothing is pinned by script and the page still reads without it.
import { useEffect } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import Lenis from "lenis";
import { still } from "../motion";
import { took } from "@/lib/site";
import { SCENES, STANDS, stage } from "./stage";
import { note, say } from "./voice";

// These follow small text, so the drawing holds still until the text has gone up.
const LATE = ["way", "asks", "claims", "end"];
const ease = gsap.parseEase("power2.inOut");

export default function Direct() {
  useEffect(() => {
    const { form, ...first } = SCENES.open;
    Object.assign(stage, first, { a: form, b: form, m: 1, hot: -1, covered: false, name: 0, grow: [1, 1, 1, 1, 1] });
    if (still()) return;
    gsap.registerPlugin(ScrollTrigger);
    const root = document.documentElement;
    root.dataset.live = "";
    const lenis = window.matchMedia("(pointer: fine)").matches ? new Lenis({ lerp: 0.11 }) : null;
    const tick = (t) => lenis.raf(t * 1000);
    if (lenis) { lenis.on("scroll", ScrollTrigger.update); gsap.ticker.add(tick); }
    const timers = [];
    let blend;

    const ctx = gsap.context((self) => {
      const all = (q) => gsap.utils.toArray(q);
      const one = (q) => document.querySelector(q);
      const small = window.innerWidth < 860;

      // The drawing: each scene is blended over the one before it as it arrives. On the hills
      // the camera walks from job to job, and each hill comes up as its job is reached.
      const walk = { ...SCENES.jobs };
      const scenes = all("[data-scene]").map((el) => ({ to: el.dataset.scene === "jobs" ? walk : SCENES[el.dataset.scene], at: ScrollTrigger.create({ trigger: el, start: LATE.includes(el.dataset.scene) ? "top 50%" : "top 95%", end: "top 5%" }) }));
      const chapters = one(".film .chapters");
      scenes.splice(3, 0, { to: SCENES.after, at: ScrollTrigger.create({ trigger: chapters, start: "top 105%", end: "top 72%" }) });
      const steps = one(".way .journey"), upTo = scenes.findIndex((s) => s.to === SCENES.way) + 1;
      scenes.splice(upTo, 0, { to: SCENES.aloft, at: ScrollTrigger.create({ trigger: steps, start: "top 75%", end: "top 35%" }) });
      const covers = all("[data-cover]").map((el) => ScrollTrigger.create({ trigger: el, start: "top top", end: "bottom bottom" }));
      const path = ScrollTrigger.create({ trigger: ".jobs", start: "top 60%", end: "bottom bottom" });
      const between = (a, b, v) => gsap.utils.clamp(0, 1, (v - a) / (b - a));
      // Every frame, not on scroll: after a jump the scenes report their place one by one.
      blend = () => {
        const far = path.progress * 5, i = Math.min(3, Math.floor(Math.max(0, far - 0.5))), p = ease(between(0.3, 0.8, far - 0.5 - i));
        for (const k in STANDS[0]) walk[k] = STANDS[i][k] + (STANDS[i + 1][k] - STANDS[i][k]) * p;
        if (small) { walk.y += 0.12; walk.size *= 0.8; }
        for (let n = 0; n < 5; n += 1) stage.grow[n] = ease(between(n + 0.05, n + (n === 4 ? 0.9 : 0.75), far));
        const { form: open, ...next } = SCENES.open;
        let [a, b, m] = [open, open, 1];
        for (const { to, at } of scenes) if (at.progress > 0) {
          const q = ease(at.progress);
          for (const k in to) if (k !== "form") next[k] += (to[k] - next[k]) * q;
          if ("form" in to) { a = b; b = to.form; m = q; }
        }
        Object.assign(stage, next, { a, b, m, name: stage.name });
        stage.covered = covers.some((c) => c.isActive);
      };
      gsap.ticker.add(blend);

      // The opening line is set word by word while the button draws itself.
      gsap.from(".open h1 span", { yPercent: 115, duration: 1.25, ease: "expo.out", stagger: 0.09, delay: 0.15 });
      gsap.fromTo(".open h1", { fontStretch: "75%" }, { fontStretch: "125%", duration: 1.9, ease: "expo.out", delay: 0.15 });
      gsap.to(".open .pitch", { yPercent: -28, autoAlpha: 0, ease: "power1.in", scrollTrigger: { trigger: ".open", start: "top top", end: "82% top", scrub: true } });

      gsap.to(".open", { "--ground": 0, ease: "none", scrollTrigger: { trigger: ".open", start: "15% top", end: "60% top", scrub: true } });

      // Large lines widen as they arrive, the way a voice opens up.
      all("[data-wide]").forEach((el) => gsap.fromTo(el, { fontStretch: "75%", letterSpacing: "-0.035em" }, { fontStretch: "125%", letterSpacing: "-0.03em", ease: "none", scrollTrigger: { trigger: el, start: "top 100%", end: "top 45%", scrub: 0.4 } }));

      // Five jobs, one at a time.
      const jobs = all(".job");
      let shown = -1;
      // The time each job took runs up from nothing, as its hill does.
      const clocks = jobs.map((j) => j.querySelector(".did b"));
      const count = (n) => { const c = clocks[n], end = +c.dataset.s, t = { v: 0 }; self.add(() => gsap.to(t, { v: end, duration: end > 60 ? 2.2 : 0.4 + end * 0.05, ease: end > 60 ? "power2.in" : "none", overwrite: true, onUpdate: () => { c.textContent = took(t.v); }, onComplete: () => { c.textContent = took(end); } })); };
      const show = (n) => { if (n === shown) return; shown = n; stage.hot = n; jobs.forEach((j, i) => { j.dataset.on = i === n ? "now" : i < n ? "past" : "next"; }); count(n); note([0, 1, 3, 4, 6][n]); const line = { 0: "find", 4: "report" }[n]; if (line) timers.push(setTimeout(() => { if (shown === n && place.isActive) say(line, { cue: true }); }, 600)); };
      jobs.forEach((j) => { j.dataset.on = "next"; });
      const place = ScrollTrigger.create({ trigger: ".jobs", start: "top 35%", end: "bottom bottom", onUpdate: (s) => show(Math.min(4, Math.floor(s.progress * 5))), onLeaveBack: () => { shown = -1; stage.hot = -1; jobs.forEach((j) => { j.dataset.on = "next"; }); }, onLeave: () => { stage.hot = -1; } });

      // The film grows out of the frame.
      gsap.fromTo(".film .screening figure", { scale: small ? 0.7 : 0.42, rotateX: 24, z: -300 }, { scale: 1, rotateX: 0, z: 0, ease: "none", scrollTrigger: { trigger: ".film", start: "top 90%", end: "top 8%", scrub: 0.5 } });

      // The desktop: daylight opens from the button, then the windows fly in and take their places.
      const from = { bar: { y: -300, z: 500 }, main: { x: -1100, y: 260, z: 900, rotateY: 58 }, monitor: { x: 900, y: -420, z: 1100, rotateY: -50, rotateX: 20 }, panel: { x: 1100, y: 380, z: 1300, rotateY: -62 }, orb: { y: 620, z: 1600 } };
      const build = gsap.timeline({ defaults: { ease: "power3.out" }, scrollTrigger: { trigger: ".desk", start: "top top", end: "bottom bottom", scrub: 0.6 } });
      build.fromTo(".table", { rotateX: 58, rotateZ: -24, scale: 0.72 }, { rotateX: 0, rotateZ: 0, scale: 1, duration: 5, ease: "power2.inOut" }, 0)
        .from(".table .screen", { autoAlpha: 0, duration: 0.6 }, 0);
      ["bar", "main", "monitor", "panel", "orb"].forEach((n, i) => build.from(`.table .${n}`, { ...from[n], duration: 3 }, 0.5 + i * 0.75).from(`.table .${n}`, { autoAlpha: 0, duration: 0.5 }, 0.5 + i * 0.75));
      build.from(".desk .tag", { autoAlpha: 0, scale: 0.9, stagger: 0.3, duration: 0.6 }, 5.2).to({}, { duration: 1.6 });
      gsap.fromTo(".desk", { clipPath: "circle(4% at 50% 42%)" }, { clipPath: "circle(125% at 50% 42%)", ease: "power2.in", scrollTrigger: { trigger: ".desk", start: "top 62%", end: "top top", scrub: true } });

      // A clay wall goes up in columns before the question, and a sage one before the list.
      all(".wall").forEach((w) => gsap.fromTo(w.children, { yPercent: 101 }, { yPercent: 0, ease: "power2.out", stagger: { each: 0.09, from: w.dataset.from || "start" }, scrollTrigger: { trigger: w.parentElement, start: "top 98%", end: "top 18%", scrub: 0.3 } }));

      gsap.from(".asks-first .inner", { y: 160, autoAlpha: 0, ease: "power2.out", scrollTrigger: { trigger: ".asks-first", start: "top 62%", end: "top 15%", scrub: 0.3 } });

      // Sixty-two claims arrive as loose strips and settle into the count.
      const seat = gsap.utils.random(-1, 1, 0.01, true);
      const claims = all(".claims .grid i");
      gsap.timeline({ scrollTrigger: { trigger: ".claims", start: "top 20%", end: "bottom bottom", scrub: 0.6 } })
        .from(claims, { x: () => seat() * window.innerWidth * 0.6, y: () => seat() * window.innerHeight * 0.7, rotation: () => seat() * 120, scaleX: () => 1.5 + seat(), autoAlpha: 0, ease: "power3.out", duration: 2, stagger: { each: 0.03, from: "random" } }, 0)
        .to(claims.slice(0, 51), { backgroundColor: "#f4a97e", borderColor: "#f4a97e", duration: 0.3, stagger: { each: 0.03, onStart() { note(Math.floor(claims.indexOf(this.targets()[0]) / 8), 0.02); } } }, 3)
        .from(".claims .sum > *", { autoAlpha: 0, y: 40, stagger: 0.5, duration: 0.8 }, 3.2);

      // The four steps are dealt from one stack.
      const deal = all(".steps li");
      if (!small) gsap.from(deal, { x: (i) => deal[0].offsetLeft - deal[i].offsetLeft + i * 10, y: (i) => 120 - i * 12, rotation: (i) => (i - 1.5) * 5, ease: "power3.out", stagger: 0.12, scrollTrigger: { trigger: ".steps", start: "top 96%", end: "top 38%", scrub: 0.4 } });

      // What Nova says on arrival: only if you stay, and only once.
      all("[data-say]").forEach((el) => ScrollTrigger.create({ trigger: el, start: "top 40%", end: "bottom 45%", onToggle: (s) => { if (s.isActive) timers.push(setTimeout(() => { if (s.isActive) say(el.dataset.say, { cue: true }); }, 500)); } }));
      self.add("fresh", () => ScrollTrigger.refresh());
    });
    ScrollTrigger.refresh();
    document.fonts?.ready.then(() => ScrollTrigger.refresh());
    const got = (e) => {
      if (e.target.closest?.(".get")) say("download");
      const link = e.target.closest?.('.head a[href^="#"]');
      if (link && lenis) { e.preventDefault(); history.pushState(null, "", link.hash); lenis.scrollTo(link.hash, { duration: 1.6 }); }
    };
    document.addEventListener("click", got);
    if (window.location.hash) requestAnimationFrame(() => document.querySelector(window.location.hash)?.scrollIntoView());
    return () => {
      timers.forEach(clearTimeout);
      document.removeEventListener("click", got);
      gsap.ticker.remove(blend);
      ctx.revert();
      if (lenis) { gsap.ticker.remove(tick); lenis.destroy(); }
      delete root.dataset.live;
    };
  }, []);
  return null;
}
