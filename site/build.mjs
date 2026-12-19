// Builds the landing page into site/dist:  node site/build.mjs
// The map is drawn by the same code as the one inside Nova (canvas/src/spaces/relief.js),
// from the jobs and times in jobs.json. The contact address comes from the NOVA_CONTACT
// repository variable and is never written in the code.
import { cpSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..");
const source = readFileSync(join(root, "canvas/src/spaces/relief.js"), "utf8");
const { contours, river, MAP_H } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const { jobs, research } = JSON.parse(readFileSync(join(here, "jobs.json"), "utf8"));
const REPO = "https://github.com/unexperiencedone/assistant-";
const contact = (process.env.NOVA_CONTACT || "").trim();
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const took = (s) => (Math.round(s) === 1 ? "1 second" : s < 90 ? `${Math.round(s)} seconds` : `${Math.round(s / 60)} minutes`);

const WIDE = [1120, [[0.31, 0.46], [0.68, 0.4], [0.86, 0.72], [0.08, 0.8], [0.52, 0.86]]];
const NARROW = [380, [[0.34, 0.28], [0.6, 0.52], [0.1, 0.64], [0.62, 0.8], [0.16, 0.84]]];

function sheet([width, slots], name) {
  const top = Math.max(...jobs.map((j) => j.seconds));
  const fit = Math.max(0.5, Math.min(1, width / 900));
  const hills = [...jobs].sort((a, b) => b.seconds - a.seconds).map((job, i) => {
    const share = Math.sqrt(job.seconds / top);      // the square root, or the short jobs would be flat ground
    return { ...job, x: slots[i][0] * width, y: slots[i][1] * MAP_H, height: 12 + 82 * share, spread: (22 + 50 * share) * fit };
  });
  const lines = contours(hills, width).map((l) => `<path class="${l.index ? "index" : ""}" d="${l.d}"/>`).join("");
  const water = river(hills, width);
  const marks = hills.map((h) => {
    const left = h.x > width * 0.8;
    return `<a class="peak" href="#film" data-at="${h.at}" style="left:${((h.x / width) * 100).toFixed(2)}%;top:${((h.y / MAP_H) * 100).toFixed(2)}%"${left ? ' data-left=""' : ""}><svg viewBox="0 0 14 12" aria-hidden="true"><path d="M7 0l7 12H0z"/></svg><span><b>${esc(h.name)}</b><i>${took(h.seconds)}</i></span></a>`;
  }).join("");
  return `<div class="sheet ${name}"><svg viewBox="0 0 ${width} ${MAP_H}" preserveAspectRatio="none" aria-hidden="true"><path class="river" d="${typeof water === "string" ? water : water.d}"/><g class="lines">${lines}</g></svg>${marks}</div>`;
}

// The same ground behind the top of the page, quieter.
const ground = contours([{ x: 250, y: 60, height: 60, spread: 110 }, { x: 980, y: 250, height: 94, spread: 120 }, { x: 640, y: 330, height: 40, spread: 60 }], 1440)
  .map((l) => `<path d="${l.d}"/>`).join("");

const fill = {
  URL: "https://unexperiencedone.github.io/assistant-/",
  REPO,
  DOWNLOADS: `${REPO}/releases/latest/download`,
  RELIEF: `<svg class="ground" viewBox="0 0 1440 ${MAP_H}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">${ground}</svg>`,
  WORDMARK: readFileSync(join(root, "docs/brand/nova-wordmark-paper.svg"), "utf8").replace(/<title>.*?<\/title>/, "").replace('role="img"', 'aria-hidden="true"'),
  MAP: sheet(WIDE, "wide") + sheet(NARROW, "narrow"),
  ROWS: jobs.map((j) => `<tr><td><a href="#film" data-at="${j.at}">“${esc(j.said)}”</a></td><td>${esc(j.did)}</td><td>${took(j.seconds)}</td></tr>`).join(""),
  RESEARCH: esc(research),
  CONTACT: contact
    ? `Write to <a href="mailto:${esc(contact)}">${esc(contact)}</a>, or <a href="${REPO}/issues">open an issue</a>.`
    : `<a href="${REPO}/issues">Open an issue</a> and I'll answer there.`,
};

const out = join(here, "dist");
mkdirSync(join(out, "fonts"), { recursive: true });
let page = readFileSync(join(here, "index.html"), "utf8");
page = page.replace(/\{\{(\w+)\}\}/g, (_, key) => {
  if (!(key in fill)) throw new Error(`index.html asks for {{${key}}}`);
  return fill[key];
});
writeFileSync(join(out, "index.html"), page);
for (const file of ["style.css", "page.js"]) cpSync(join(here, file), join(out, file));
cpSync(join(here, "media"), join(out, "media"), { recursive: true });
cpSync(join(root, "docs/brand/nova-mark-ink.svg"), join(out, "media/mark.svg"));
for (const font of readdirSync(join(root, "canvas/public/fonts")).filter((f) => f.startsWith("alegreya-sans"))) cpSync(join(root, "canvas/public/fonts", font), join(out, "fonts", font));
console.log(`site/dist built${contact ? "" : " (no NOVA_CONTACT: questions go to GitHub issues)"}`);
