"use client";
// The drawing behind the page: Nova's round button, whose rings become hills, a screen and
// strands as you scroll. Lines and dust in WebGL; every shape is a formula in the shader.
import { useEffect, useRef, useState } from "react";
import { BASE } from "@/lib/site";
import { still } from "../motion";
import { stage } from "./stage";
import { loud } from "./voice";

const SHAPES = `#version 300 es
precision highp float;
uniform vec2 px; uniform vec4 cam; uniform vec4 form; uniform vec4 look; uniform vec2 eye; uniform float grow[5];
const float PI = 3.14159265;
float swell(vec3 p, float t) { return sin(p.x*2.3+t)*sin(p.y*2.9-t*.7) + .55*sin(p.z*4.1+t*1.3+p.x*2.)*sin(p.y*3.3+t*.5); }
float hill(vec2 p, vec2 at, float h, float w) { vec2 d = (p-at)/w; return h*exp(-dot(d,d)); }
// The five jobs in the film, as high as the square root of the time each took.
float land(vec2 p) {
  return hill(p, vec2(-2.35,.55), .16, .34)*grow[0] + hill(p, vec2(-1.45,-.5), .22, .38)*grow[1] + hill(p, vec2(-.55,.5), .34, .44)*grow[2]
       + hill(p, vec2(.5,-.35), .72, .56)*grow[3] + hill(p, vec2(1.95,.1), 1.75, .82)*grow[4];
}
float hotness(vec2 p, float k) {
  vec2 at = k<.5 ? vec2(-2.35,.55) : k<1.5 ? vec2(-1.45,-.5) : k<2.5 ? vec2(-.55,.5) : k<3.5 ? vec2(.5,-.35) : vec2(1.95,.1);
  vec2 d = (p-at)/(k>3.5 ? .9 : .5); return exp(-dot(d,d));
}
vec3 make(float k, float t, float r, float time, float v) {
  float q = t*2.*PI;
  if (k < .5) {
    float f = (r-.5)*PI*.985;
    vec3 p = vec3(cos(f)*cos(q), sin(f), cos(f)*sin(q));
    return p*(1.+swell(p, time)*(.055+v*.2)+v*.07);
  }
  if (k < 1.5) {
    vec2 g = vec2((t-.5)*7.6, (r-.5)*3.9);
    return vec3(g.x-eye.x, land(g)*(1.+v*.16)-.62+.014*sin(g.x*7.+g.y*9.+time)+v*.1*sin(g.x*5.-time*5.)*exp(-g.x*g.x*.2), g.y-eye.y);
  }
  if (k < 2.5) {
    vec2 c = vec2(cos(q), sin(q));
    c = sign(c)*pow(max(abs(c)-1e-4, 0.), vec2(.16));
    float z = r*r*9.;
    return vec3(c.x*1.62, c.y*.94, 1.2-z) * vec3(1.+.02*sin(time+r*9.), 1.+.02*sin(time+r*9.), 1.);
  }
  float x = (t-.5)*8.4, s = r-.5;
  float open = .05+.95*smoothstep(.0,1.,abs(x)/4.2);
  return vec3(x, s*2.6*open + .16*sin(x*1.3+time*.6+s*2.)*(1.+v*2.), s*1.6*cos(x*.7+time*.2));
}
vec3 turnp(vec3 p) {
  float cy=cos(cam.x), sy=sin(cam.x), cx=cos(cam.y), sx=sin(cam.y);
  p = vec3(p.x*cy+p.z*sy, p.y, p.z*cy-p.x*sy);
  return vec3(p.x, p.y*cx-p.z*sx, p.y*sx+p.z*cx);
}
float part(float r) { return smoothstep(0., 1., clamp(form.z*1.7-r*.7, 0., 1.)); }
vec3 at(float t, float r) {
  float m = part(r);
  return m <= 0. ? make(form.x,t,r,look.x,look.y) : m >= 1. ? make(form.y,t,r,look.x,look.y) : mix(make(form.x,t,r,look.x,look.y), make(form.y,t,r,look.x,look.y), m);
}
vec4 lens(vec3 p) { float f = 2.5; float asp = px.x/px.y; float fit = min(1., asp*.92); return vec4(p.x*f*fit/asp, p.y*f*fit, 0., max(.05, 4.6-p.z)); }
// How much of what's drawn is the given form.
float share(float k) { return (abs(form.x-k)<.5 ? 1.-form.z : 0.) + (abs(form.y-k)<.5 ? form.z : 0.); }
float light(vec3 p, float w, float t, float r) {
  float l = mix(clamp(1.15-(w-3.4)*.11, .1, 1.), mix(.1, 1., smoothstep(-.75, .95, p.z/cam.z)), share(0.));
  if (form.w >= 0.) l = mix(l, .42+1.3*hotness(vec2((t-.5)*7.6, (r-.5)*3.9), form.w), share(1.));
  return l;
}`;
const VERT = `${SHAPES}
in vec3 a;                      // along the line, which line, which side of it
uniform float wide;
out float along; out float row; out float lit; out float edge;
void main() {
  vec3 p = turnp(at(a.x, a.y))*cam.z, n = turnp(at(a.x+.0025, a.y))*cam.z;
  vec4 c = lens(p), d = lens(n);
  vec2 dir = (d.xy/d.w - c.xy/c.w)*px;
  dir = length(dir) > 1e-5 ? normalize(dir) : vec2(1.,0.);
  float w = wide*clamp(4.6/c.w, .55, 1.8);
  c.xy += vec2(-dir.y, dir.x)*a.z*w/px*c.w;
  c.xy += look.zw*c.w;
  gl_Position = c;
  along = a.x; row = a.y; edge = a.z;
  lit = light(p, c.w, a.x, a.y);
}`;
// The same shapes in dust. Grains fly off while one shape turns into the next, shake loose
// with the voice, and can gather into Nova's own handwriting.
const DUST = `${SHAPES}
in vec4 g; in vec2 spot;        // along, which line, two dice; where it sits in the name
uniform vec4 word; uniform float fat;
out float lit; out float hue;
void main() {
  float m = part(g.y), burst = m*(1.-m)*4.;
  vec3 way = normalize(vec3(sin(g.z*911.), cos(g.w*577.), sin(g.z*331.+g.w*71.))+1e-4);
  float loose = g.w*g.w;
  vec3 p = at(g.x, g.y) + way*(loose*loose*.16 + burst*loose*.8 + look.y*loose*.45);
  p = turnp(p)*cam.z;
  vec4 c = lens(p);
  vec2 here = c.xy/c.w + look.zw;
  float n = smoothstep(0., 1., clamp(word.x*1.7-g.z*.7, 0., 1.)), fly = n*(1.-n)*4.;
  float asp = px.x/px.y;
  vec2 there = word.yz + spot*word.w*vec2(1., asp) + .006*look.y*way.xy + .0012*sin(look.x*3.+g.z*40.);
  vec2 q = mix(here, there, n);
  q += vec2(sin(g.z*20.+look.x), cos(g.w*20.+look.x)*asp)*.07*fly;
  gl_Position = vec4(q, 0., 1.);
  gl_PointSize = fat*mix((.8+1.5*g.z*g.z)*clamp(4.6/c.w, .5, 2.2), 1.15+.6*g.z, n);
  float pole = mix(1., cos((g.y-.5)*PI), share(0.));
  lit = mix(clamp(light(p, c.w, g.x, g.y), 0., 1.3)*pole*(.35+.65*loose), 1., n) + burst*.25 + fly*.2;
  hue = mix(g.z, .8, n);
}`;
// Daylight and clay open over the page in eight columns. The drawing goes on across them,
// and changes ink exactly where they start.
const INK = `
uniform float tops[24]; uniform vec3 ends; uniform vec2 px;
bool day() {
  int col = int(clamp(gl_FragCoord.x/px.x*8., 0., 7.));
  for (int b = 0; b < 3; b++) if (gl_FragCoord.y < tops[b*8+col] && gl_FragCoord.y > ends[b]) return true;
  return false;
}`;
const FRAG = `#version 300 es
precision highp float;
in float along; in float row; in float lit; in float edge;
uniform vec4 pen; uniform vec4 look;
out vec4 color;${INK}
void main() {
  float drawn = clamp(pen.x*1.8-row*.8, 0., 1.);
  if (along > drawn) discard;
  bool d = day();
  vec3 clay = d ? vec3(.56,.27,.16) : vec3(.957,.663,.494), sage = d ? vec3(.09,.27,.23) : vec3(.827,.902,.773);
  float every = step(.8, fract(row*pen.z/5.+.001));
  vec3 c = d ? mix(sage, clay, every) : mix(sage, clay, clamp(lit*1.05+look.y*.4-.25, 0., 1.));
  float soft = 1.-smoothstep(.45, 1., abs(edge));
  float a = clamp(lit, 0., 1.)*pen.y*(.55+.45*every)*soft;
  color = vec4(c*a, a);
}`;
const GRAIN = `#version 300 es
precision highp float;
in float lit; in float hue;
uniform vec4 pen;
out vec4 color;${INK}
void main() {
  vec2 q = gl_PointCoord*2.-1.;
  float soft = 1.-smoothstep(.3, 1., dot(q,q));
  vec3 c = day() ? vec3(.09,.27,.23) : mix(vec3(.827,.902,.773), vec3(.98,.70,.53), step(.35, hue));
  float a = clamp(lit, 0., 1.)*pen.w*soft;
  color = vec4(c*a, a);
}`;
const EASED = ["x", "y", "size", "yaw", "pitch", "ink", "dust", "ex", "ey", "name"];

// Where each grain sits when they write the name: points inside the wordmark, one wide.
function name(count) {
  const svg = document.querySelector(".word svg");
  const out = new Float32Array(count * 2);
  if (!svg) return out;
  const box = svg.viewBox.baseVal, W = 900, H = Math.round(W * box.height / box.width);
  const c = document.createElement("canvas"); c.width = W; c.height = H;
  const ink = c.getContext("2d", { willReadFrequently: true });
  ink.scale(W / box.width, W / box.width); ink.translate(-box.x, -box.y);
  for (const path of svg.querySelectorAll("path")) {
    ink.save();
    const m = path.getCTM(), base = svg.getCTM();
    if (m && base) { const t = base.inverse().multiply(m); ink.transform(t.a, t.b, t.c, t.d, t.e, t.f); }
    ink.fill(new Path2D(path.getAttribute("d")), path.getAttribute("fill-rule") || "nonzero");
    ink.restore();
  }
  const bits = ink.getImageData(0, 0, W, H).data, inside = [];
  for (let i = 0; i < W * H; i += 1) if (bits[i * 4 + 3] > 120) inside.push(i);
  if (!inside.length) return out;
  for (let i = 0; i < count; i += 1) {
    const at = inside[(Math.random() * inside.length) | 0];
    out[i * 2] = ((at % W) + Math.random()) / W * 2 - 1;
    out[i * 2 + 1] = (H / 2 - Math.floor(at / W) - Math.random()) / W * 2;
  }
  return out;
}

/** When a computer can't draw in WebGL, or its graphics driver gave up: two still pictures. */
function Stills() {
  const [form, set] = useState(0);
  useEffect(() => {
    const t = setInterval(() => set(stage.m > 0.5 ? stage.b : stage.a), 200);
    return () => clearInterval(t);
  }, []);
  return ["globe", "hills"].map((n, i) => <img key={n} src={`${BASE}/shots/still-${n}.webp`} alt="" aria-hidden="true" className="field flat" data-on={form === i || undefined} />);
}

export default function Field() {
  const canvas = useRef(null);
  const [life, again] = useState(0);       // the graphics driver can restart and take the drawing with it
  const [flat, setFlat] = useState(false);
  useEffect(() => {
    const el = canvas.current;
    let frame, retry;
    const fail = () => { cancelAnimationFrame(frame); setFlat(true); if (life < 4) retry = setTimeout(() => again((n) => n + 1), 1500 * 2 ** life); };
    const lost = (e) => { e.preventDefault(); fail(); };
    el.addEventListener("webglcontextlost", lost);
    const deaf = () => { clearTimeout(retry); el.removeEventListener("webglcontextlost", lost); };
    const gl = el.getContext("webgl2", { antialias: true, alpha: true, powerPreference: "high-performance" });
    if (!gl || gl.isContextLost()) { fail(); return deaf; }
    const small = window.innerWidth < 800;
    const [ROWS, STEPS, GRAINS] = small ? [64, 150, 26000] : [104, 260, 90000];
    const shader = (kind, text) => { const s = gl.createShader(kind); gl.shaderSource(s, text); gl.compileShader(s); return s; };
    const program = (v, f) => {
      const p = gl.createProgram();
      gl.attachShader(p, shader(gl.VERTEX_SHADER, v)); gl.attachShader(p, shader(gl.FRAGMENT_SHADER, f)); gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) { if (!gl.isContextLost()) console.error(gl.getProgramInfoLog(p) || gl.getAttachedShaders(p).map((s) => gl.getShaderInfoLog(s)).join("\n")); return null; }
      const at = {};
      for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i += 1) { const n = gl.getActiveUniform(p, i).name.replace("[0]", ""); at[n] = gl.getUniformLocation(p, n); }
      return { p, at };
    };
    const lines = program(VERT, FRAG), dust = program(DUST, GRAIN);
    if (!lines || !dust) { fail(); return deaf; }
    setFlat(false);
    // One long strip; each line starts and ends on a doubled point, so nothing shows between them.
    const data = [];
    for (let r = 0; r < ROWS; r += 1) for (let s = 0; s <= STEPS; s += 1) {
      const [t, y] = [s / STEPS, r / (ROWS - 1)];
      if (!s) data.push(t, y, -1);
      data.push(t, y, -1, t, y, 1);
      if (s === STEPS) data.push(t, y, 1);
    }
    const buffers = [];
    const feed = (prog, attr, array, size) => {
      const b = gl.createBuffer(); buffers.push(b);
      gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, array, gl.STATIC_DRAW);
      const spot = gl.getAttribLocation(prog.p, attr);
      gl.enableVertexAttribArray(spot); gl.vertexAttribPointer(spot, size, gl.FLOAT, false, 0, 0);
    };
    const strip = gl.createVertexArray(); gl.bindVertexArray(strip); feed(lines, "a", new Float32Array(data), 3);
    const cloud = gl.createVertexArray(); gl.bindVertexArray(cloud);
    feed(dust, "g", Float32Array.from({ length: GRAINS * 4 }, Math.random), 4); feed(dust, "spot", name(GRAINS), 2);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    const quiet = still();
    const live = { ...stage, voice: 0, mx: 0, my: 0 };
    const mouse = { x: 0, y: 0 };
    const skip = quiet || life > 0 || window.scrollY > 80;
    const days = [...document.querySelectorAll("[data-day]")].map((d) => [d, d.querySelector(".wall")]);
    const tops = new Float32Array(24), ends = new Float32Array(3);
    let last = 0, time = 4, age = 0, dpr = 1;
    const size = () => {
      dpr = Math.min(small ? 2 : 1.6, window.devicePixelRatio || 1);
      el.width = Math.round(el.clientWidth * dpr); el.height = Math.round(el.clientHeight * dpr);
      gl.viewport(0, 0, el.width, el.height);
    };
    const daylight = () => {
      let n = 0;
      tops.fill(-1); ends.fill(0);
      for (const [d, wall] of days) {
        const r = d.getBoundingClientRect();
        if (n > 2 || r.bottom <= 0 || r.top >= window.innerHeight) continue;
        for (let i = 0; i < 8; i += 1) tops[n * 8 + i] = el.height - (wall ? wall.children[i].getBoundingClientRect().top : r.top) * dpr;
        ends[n] = el.height - r.bottom * dpr; n += 1;
      }
    };
    const draw = (stamp) => {
      frame = quiet ? 0 : requestAnimationFrame(draw);
      const dt = Math.min(0.05, (stamp - last) / 1000 || 0.016);
      last = stamp;
      if (stage.covered && !quiet) return;
      time += dt * 0.55; age += dt;
      // The opening: dust writes the name, holds it, then lets go and becomes the globe.
      const step = (a, b) => { const p = Math.min(1, Math.max(0, (age - a) / (b - a))); return p * p * (3 - 2 * p); };
      const intro = skip ? 0 : step(0.1, 1.2) * (1 - step(1.9, 3.1));
      const drawn = skip ? 1 : step(1.9, 4.4);
      const near = quiet ? 1 : 1 - Math.exp(-dt * 7);
      if (live.a !== stage.a || live.b !== stage.b) { live.m = live.b === stage.a ? 0 : live.a === stage.b ? 1 : stage.m; live.a = stage.a; live.b = stage.b; }
      live.m += (stage.m - live.m) * near;
      for (const k of EASED) live[k] += (stage[k] - live[k]) * (k === "name" ? near * 0.35 : near);
      live.voice += (loud() - live.voice) * (quiet ? 0 : 1 - Math.exp(-dt * 16));
      live.mx += (mouse.x - live.mx) * near * 0.4; live.my += (mouse.y - live.my) * near * 0.4;
      const phone = el.width < el.height;
      const globe = (live.a === 0 ? 1 - live.m : 0) + (live.b === 0 ? live.m : 0);
      const x = phone ? live.x * 0.25 : live.x, y = phone && live.y > 0 && globe > 0.5 ? live.y + 0.3 : live.y;
      const word = Math.max(intro, live.name);
      daylight();
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      for (const { p, at } of [lines, dust]) {
        gl.useProgram(p);
        gl.uniform2f(at.px, el.width, el.height);
        gl.uniform4f(at.cam, live.yaw + 0.5 * Math.sin(time * 0.22) * globe + live.mx * 0.22, live.pitch + live.my * 0.14, live.size * (phone && globe > 0.5 ? 0.72 : 1), 0);
        gl.uniform4f(at.form, live.a, live.b, live.m, stage.hot);
        gl.uniform4f(at.look, time, live.voice, x, y);
        gl.uniform2f(at.eye, live.ex, live.ey);
        gl.uniform1fv(at.grow, stage.grow);
        gl.uniform1fv(at.tops, tops); gl.uniform3fv(at.ends, ends);
        gl.uniform4f(at.pen, drawn, live.ink * (1 - live.name * 0.92), ROWS - 1, live.dust + (1 - live.dust) * word);
      }
      gl.useProgram(lines.p); gl.uniform1f(lines.at.wide, 1.5 * dpr);
      gl.bindVertexArray(strip); gl.drawArrays(gl.TRIANGLE_STRIP, 0, data.length / 3);
      gl.useProgram(dust.p); gl.uniform1f(dust.at.fat, (small ? 1.25 : 1.35) * dpr);
      const own = live.name > intro;
      gl.uniform4f(dust.at.word, word, own ? 0 : x, own ? 0.09 : y, own ? (phone ? 0.84 : 0.42) : phone ? 0.7 : 0.34);
      gl.bindVertexArray(cloud); gl.drawArrays(gl.POINTS, 0, GRAINS);
    };
    const move = (e) => { mouse.x = e.clientX / window.innerWidth - 0.5; mouse.y = e.clientY / window.innerHeight - 0.5; };
    const watch = new ResizeObserver(() => { size(); if (quiet) draw(0); });
    size();
    frame = requestAnimationFrame(draw);
    watch.observe(el);
    if (!quiet && window.matchMedia("(pointer: fine)").matches) window.addEventListener("pointermove", move, { passive: true });
    return () => { deaf(); cancelAnimationFrame(frame); watch.disconnect(); window.removeEventListener("pointermove", move); if (!gl.isContextLost()) { buffers.forEach((b) => gl.deleteBuffer(b)); gl.deleteProgram(lines.p); gl.deleteProgram(dust.p); } };
  }, [life]);
  return <>{flat ? <Stills /> : null}<canvas key={life} ref={canvas} className="field" style={flat ? { visibility: "hidden" } : undefined} aria-hidden="true" /></>;
}
