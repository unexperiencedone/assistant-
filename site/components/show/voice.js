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
  return true;
}

const load = (name) => {
  if (!files.has(name)) files.set(name, fetch(`${BASE}/voice/${name}.mp3`).then((r) => { if (!r.ok) throw new Error(name); return r.arrayBuffer(); }).then((b) => open().decodeAudioData(b)).catch(() => { files.delete(name); return null; }));
  return files.get(name);
};

export function hush() {
  turn += 1;
  try { source?.stop(); } catch {}
  source = null;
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
  source.onended = () => { if (mine === turn) { source = null; tell({ said: "" }); } };
  source.start();
  tell({ said: lines[name].text });
  return true;
}

export function mute() { hush(); tell({ on: false }); keep("nova-sound", "off"); }

/** How loud Nova is right now, 0 to 1. */
export function loud() {
  if (!source || !meter) return 0;
  meter.getByteTimeDomainData(wave);
  let sum = 0;
  for (const v of wave) sum += ((v - 128) / 128) ** 2;
  return Math.min(1, Math.sqrt(sum / wave.length) * 4.2);
}
export const hour = (h = new Date().getHours()) => (h < 5 ? "night" : h < 12 ? "morning" : h < 17 ? "afternoon" : h < 23 ? "evening" : "night");
