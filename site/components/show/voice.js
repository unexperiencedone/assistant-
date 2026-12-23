// Nova's voice on this page. Every line was recorded beforehand (public/voice) and played
// through one analyser, so the drawing moves with the sound itself.
import lines from "@/lib/voice.json";
import { BASE } from "@/lib/site";

const listeners = new Set();
let state = { on: false, said: "", ready: false };
let ctx, meter, wave, source, turn = 0;
const files = new Map();
const said = new Set();

const tell = (next) => { state = { ...state, ...next }; listeners.forEach((f) => f()); };
export const watch = (f) => { listeners.add(f); return () => listeners.delete(f); };
export const now = () => state;
const off = { on: false, said: "", ready: false };
export const server = () => off;

export const keep = (key, value) => { try { localStorage.setItem(key, value); } catch {} };
export const kept = (key) => { try { return localStorage.getItem(key); } catch { return null; } };

function open() {
  if (ctx) return ctx;
  ctx = new AudioContext();
  meter = ctx.createAnalyser();
  meter.fftSize = 512;
  wave = new Uint8Array(meter.fftSize);
  meter.connect(ctx.destination);
  return ctx;
}

/** Turns sound on. False when the browser is still waiting for a click or a key. */
export async function wake() {
  const c = open();
  if (c.state !== "running") await Promise.race([c.resume().catch(() => {}), new Promise((r) => setTimeout(r, 250))]);
  if (c.state !== "running") return false;
  tell({ on: true });
  bed(true);
  return true;
}

const load = (name) => {
  if (!files.has(name)) files.set(name, fetch(`${BASE}/voice/${name}.mp3`).then((r) => { if (!r.ok) throw new Error(name); return r.arrayBuffer(); }).then((b) => open().decodeAudioData(b)).catch(() => { files.delete(name); return null; }));
  return files.get(name);
};

/** Fetches lines ahead, so an answer comes at once. */
export const ready = (...names) => names.forEach(load);

export function hush() {
  turn += 1;
  try { source?.stop(); } catch {}
  source = null;
  duck(false);
  if (state.said) tell({ said: "" });
}

/** Says a line. A cue gives way to whatever is being said; an answer to a press doesn't. */
export async function say(name, { cue = false } = {}) {
  if (!state.on || document.hidden || !lines[name]) return false;
  if (cue && (said.has(name) || source || [...document.querySelectorAll("video")].some((v) => !v.paused && !v.muted))) return false;
  hush();
  const mine = turn;
  const sound = await load(name);
  if (!sound || mine !== turn || !state.on) return false;
  said.add(name);
  source = ctx.createBufferSource();
  source.buffer = sound;
  source.connect(meter);
  source.onended = () => { if (mine === turn) { source = null; duck(false); tell({ said: "" }); } };
  source.start();
  duck(true);
  tell({ said: lines[name].text });
  return true;
}

export function mute() { hush(); bed(false); tell({ on: false }); keep("nova-sound", "off"); }

const level = (node, into) => {
  node.getByteTimeDomainData(into);
  let sum = 0;
  for (const v of into) sum += ((v - 128) / 128) ** 2;
  return Math.sqrt(sum / into.length);
};
let ear = null;
/** How loud Nova is right now, or the visitor while the page listens, 0 to 1. */
export function loud() {
  if (ear) return Math.min(1, level(ear, wave) * 6);
  return source && meter ? Math.min(1, level(meter, wave) * 4.2) : 0;
}

/** Listens for a voice and calls back once. Only the level is read; nothing is kept. Null when there's no microphone. */
export async function listen(heard) {
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); } catch { return null; }
  const c = open(), from = c.createMediaStreamSource(stream), node = c.createAnalyser();
  node.fftSize = 512; from.connect(node); ear = node;
  duck(true);
  const into = new Uint8Array(512);
  let floor = 0.02, talking = 0, since = performance.now();
  const timer = setInterval(() => {
    const now = level(node, into), start = performance.now() - since < 500;
    if (start) { floor = Math.max(0.02, Math.min(0.08, now * 1.6)); return; }
    if (now > floor) talking += 1;
    else if (talking >= 4) { stop(); heard(); } else talking = 0;
    if (talking > 40) { stop(); heard(); }
  }, 50);
  const stop = () => { clearInterval(timer); if (ear === node) ear = null; from.disconnect(); stream.getTracks().forEach((t) => t.stop()); duck(false); };
  return stop;
}

// The room Nova speaks in: a low chord made here, not a recording. It drops under every line
// and under the film, and stops with the same switch.
const LOW = 0.028;
let room;
const quiet = () => document.hidden || [...document.querySelectorAll("video")].some((v) => !v.paused && !v.muted);
function bed(on) {
  if (!room) {
    if (!on) return;
    const gain = ctx.createGain(), soft = ctx.createBiquadFilter(), sway = ctx.createOscillator(), depth = ctx.createGain();
    gain.gain.value = 0; soft.type = "lowpass"; soft.frequency.value = 420; sway.frequency.value = 0.07; depth.gain.value = 160;
    sway.connect(depth).connect(soft.frequency); sway.start();
    for (const [f, d, g] of [[98, 0, 1], [146.83, 4, 0.7], [196, -5, 0.45], [246.94, 3, 0.25]]) {
      const o = ctx.createOscillator(), v = ctx.createGain();
      o.type = "triangle"; o.frequency.value = f; o.detune.value = d; v.gain.value = g; o.connect(v).connect(soft); o.start();
    }
    soft.connect(gain).connect(ctx.destination);
    room = { gain, soft, on: false };
    for (const kind of ["visibilitychange", "play", "pause", "volumechange"]) document.addEventListener(kind, () => duck(Boolean(source || ear)), true);
  }
  room.on = on; duck(false);
}
function duck(under) {
  if (room) room.gain.gain.setTargetAtTime(!room.on || quiet() ? 0 : under ? LOW * 0.25 : LOW, ctx.currentTime, under ? 0.12 : 0.9);
}

/** A small struck note, for something landing in its place. Step 0 is the lowest. */
const SCALE = [392, 440, 493.88, 587.33, 659.25, 783.99, 880, 987.77];
let struck = 0;
export function note(step, volume = 0.05) {
  if (!room?.on || quiet() || source || ctx.currentTime - struck < 0.05) return;
  struck = ctx.currentTime;
  const f = SCALE[step % 8];
  for (const [m, g] of [[1, 1], [2.76, 0.18]]) {
    const o = ctx.createOscillator(), v = ctx.createGain();
    o.frequency.value = f * m; v.gain.setValueAtTime(0, struck); v.gain.linearRampToValueAtTime(volume * g, struck + 0.006); v.gain.exponentialRampToValueAtTime(0.0001, struck + 0.9 / m);
    o.connect(v).connect(ctx.destination); o.start(struck); o.stop(struck + 1);
  }
}
export function chime() { [0, 2, 4, 7].forEach((n, i) => setTimeout(() => note(n, 0.045), i * 110)); }
export const hour = (h = new Date().getHours()) => (h < 5 ? "night" : h < 12 ? "morning" : h < 17 ? "afternoon" : h < 23 ? "evening" : "night");
