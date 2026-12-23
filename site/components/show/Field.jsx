"use client";
// The drawing behind the page: Nova's round button, whose rings become hills, a screen and
// strands as you scroll. One strip of lines in WebGL; every shape is a formula in the shader.
import { useEffect, useRef, useState } from "react";
import { still } from "../motion";
import { stage } from "./stage";
import { loud } from "./voice";

const VERT = `#version 300 es
precision highp float;
in vec3 a;                      // along the line, which line, which side of it
uniform vec2 px; uniform vec4 cam; uniform vec4 form; uniform vec4 look; uniform float wide;
out float along; out float row; out float lit; out float edge;
const float PI = 3.14159265;
float swell(vec3 p, float t) { return sin(p.x*2.3+t)*sin(p.y*2.9-t*.7) + .55*sin(p.z*4.1+t*1.3+p.x*2.)*sin(p.y*3.3+t*.5); }
float hill(vec2 p, vec2 at, float h, float w) { vec2 d = (p-at)/w; return h*exp(-dot(d,d)); }
// The five jobs in the film, as high as the square root of the time each took.
float land(vec2 p) {
  return hill(p, vec2(-2.35,.55), .16, .34) + hill(p, vec2(-1.45,-.5), .22, .38) + hill(p, vec2(-.55,.5), .34, .44)
       + hill(p, vec2(.5,-.35), .72, .56) + hill(p, vec2(1.95,.1), 1.75, .82);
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
    return vec3(g.x, land(g)*(1.+v*.16)-.62+.014*sin(g.x*7.+g.y*9.+time)+v*.1*sin(g.x*5.-time*5.)*exp(-g.x*g.x*.2), g.y);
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
vec3 at(float t, float r) {
  float m = smoothstep(0., 1., clamp(form.z*1.7-r*.7, 0., 1.));
  vec3 p = m <= 0. ? make(form.x,t,r,look.x,look.y) : m >= 1. ? make(form.y,t,r,look.x,look.y) : mix(make(form.x,t,r,look.x,look.y), make(form.y,t,r,look.x,look.y), m);
  return turnp(p)*cam.z;
}
vec4 lens(vec3 p) { float f = 2.5; float asp = px.x/px.y; float fit = min(1., asp*.92); return vec4(p.x*f*fit/asp, p.y*f*fit, 0., max(.05, 4.6-p.z)); }
void main() {
  vec3 p = at(a.x, a.y), n = at(a.x+.0025, a.y);
  vec4 c = lens(p), d = lens(n);
  vec2 dir = (d.xy/d.w - c.xy/c.w)*px;
  dir = length(dir) > 1e-5 ? normalize(dir) : vec2(1.,0.);
  float w = wide*clamp(4.6/c.w, .55, 1.8);
  c.xy += vec2(-dir.y, dir.x)*a.z*w/px*c.w;
  c.xy += look.zw*c.w;
  gl_Position = c;
  along = a.x; row = a.y; edge = a.z;
  float globe = max(0., 1.-abs(mix(form.x, form.y, form.z)));
  float hills = max(0., 1.-abs(mix(form.x, form.y, form.z)-1.));
  float front = smoothstep(-.75, .95, p.z/cam.z);
  lit = mix(clamp(1.15-(c.w-3.4)*.11, .1, 1.), mix(.1, 1., front), globe);
  if (form.w >= 0. && hills > 0.) lit = mix(lit, .3+1.3*hotness(vec2((a.x-.5)*7.6, (a.y-.5)*3.9), form.w), hills);
}`;
const FRAG = `#version 300 es
precision highp float;
in float along; in float row; in float lit; in float edge;
uniform vec4 pen; uniform vec4 look;
out vec4 color;
void main() {
  float drawn = clamp(pen.x*1.8-row*.8, 0., 1.);
  if (along > drawn) discard;
  vec3 clay = vec3(.957,.663,.494), sage = vec3(.827,.902,.773);
  float every = step(.8, fract(row*pen.z/5.+.001));
  vec3 c = mix(sage, clay, clamp(lit*1.05+look.y*.4-.25, 0., 1.));
  float soft = 1.-smoothstep(.45, 1., abs(edge));
  float a = clamp(lit, 0., 1.)*pen.y*(.55+.45*every)*soft;
  color = vec4(c*a, a);
}`;

export default function Field() {
  const canvas = useRef(null);
  const [life, again] = useState(0);   // the graphics driver can restart and take the drawing with it
  useEffect(() => {
    const el = canvas.current;
    let frame;
    const lost = (e) => { e.preventDefault(); cancelAnimationFrame(frame); el.style.visibility = "hidden"; };
    const back = () => { el.style.visibility = ""; again((n) => n + 1); };
    el.addEventListener("webglcontextlost", lost);
    el.addEventListener("webglcontextrestored", back);
    const deaf = () => { el.removeEventListener("webglcontextlost", lost); el.removeEventListener("webglcontextrestored", back); };
    const gl = el.getContext("webgl2", { antialias: true, alpha: true, powerPreference: "high-performance" });
    if (!gl || gl.isContextLost()) return deaf;
    const small = window.innerWidth < 800;
    const [ROWS, STEPS] = small ? [64, 150] : [104, 260];
    const shader = (kind, text) => { const s = gl.createShader(kind); gl.shaderSource(s, text); gl.compileShader(s); return s; };
    const prog = gl.createProgram();
    gl.attachShader(prog, shader(gl.VERTEX_SHADER, VERT));
    gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { if (!gl.isContextLost()) console.error(gl.getProgramInfoLog(prog)); return deaf; }
    gl.useProgram(prog);
    // One long strip; each line starts and ends on a doubled point, so nothing shows between them.
    const data = [];
    for (let r = 0; r < ROWS; r += 1) for (let s = 0; s <= STEPS; s += 1) {
      const [t, y] = [s / STEPS, r / (ROWS - 1)];
      if (!s) data.push(t, y, -1);
      data.push(t, y, -1, t, y, 1);
      if (s === STEPS) data.push(t, y, 1);
    }
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW);
    const spot = gl.getAttribLocation(prog, "a");
    gl.enableVertexAttribArray(spot);
    gl.vertexAttribPointer(spot, 3, gl.FLOAT, false, 0, 0);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    const u = Object.fromEntries(["px", "cam", "form", "look", "wide", "pen"].map((n) => [n, gl.getUniformLocation(prog, n)]));
    const quiet = still();
    const live = { ...stage, voice: 0, mx: 0, my: 0 };
    const mouse = { x: 0, y: 0 };
    let last = 0, time = 4, drawn = quiet || life ? 1 : 0, dpr = 1;
    const size = () => {
      dpr = Math.min(small ? 2 : 1.75, window.devicePixelRatio || 1);
      el.width = Math.round(el.clientWidth * dpr); el.height = Math.round(el.clientHeight * dpr);
      gl.viewport(0, 0, el.width, el.height);
    };
    const draw = (stamp) => {
      frame = quiet ? 0 : requestAnimationFrame(draw);
      const dt = Math.min(0.05, (stamp - last) / 1000 || 0.016);
      last = stamp;
      if (stage.covered && !quiet) return;
      time += dt * 0.55;
      drawn = Math.min(1, drawn + dt / 2.6);
      const near = quiet ? 1 : 1 - Math.exp(-dt * 7);
      for (const k of ["form", "x", "y", "size", "yaw", "pitch", "ink"]) live[k] += (stage[k] - live[k]) * near;
      live.voice += (loud() - live.voice) * (quiet ? 0 : 1 - Math.exp(-dt * 16));
      live.mx += (mouse.x - live.mx) * near * 0.4; live.my += (mouse.y - live.my) * near * 0.4;
      const from = Math.min(2, Math.floor(live.form));
      const phone = el.width < el.height;
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform2f(u.px, el.width, el.height);
      gl.uniform4f(u.cam, live.yaw + time * (live.form < 1 ? 0.12 * (1 - live.form) : 0) + live.mx * 0.16, live.pitch + live.my * 0.1, live.size, 0);
      gl.uniform4f(u.form, from, from + 1, live.form - from, stage.hot);
      gl.uniform4f(u.look, time, live.voice, phone ? live.x * 0.25 : live.x, phone && live.y > 0 && live.form < 0.5 ? live.y + 0.36 : live.y);
      gl.uniform1f(u.wide, 1.5 * dpr);
      gl.uniform4f(u.pen, 1 - (1 - drawn) ** 3, live.ink, ROWS - 1, 0);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, data.length / 3);
      el.dataset.drawn = "";
    };
    const move = (e) => { mouse.x = e.clientX / window.innerWidth - 0.5; mouse.y = e.clientY / window.innerHeight - 0.5; };
    const watch = new ResizeObserver(() => { size(); if (quiet) draw(0); });
    size();
    Object.assign(live, stage);
    frame = requestAnimationFrame(draw);
    watch.observe(el);
    if (!quiet && window.matchMedia("(pointer: fine)").matches) window.addEventListener("pointermove", move, { passive: true });
    return () => { deaf(); cancelAnimationFrame(frame); watch.disconnect(); window.removeEventListener("pointermove", move); if (gl.isBuffer(buffer)) { gl.deleteBuffer(buffer); gl.deleteProgram(prog); } };
  }, [life]);
  return <canvas ref={canvas} className="field" aria-hidden="true" />;
}
