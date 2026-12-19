// Copies what the site shares with Nova itself (fonts, the mark, the map's own drawing code),
// and reads the guide's pages for the "on this page" lists and the search.
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { PAGES } from "../lib/docs.js";
import { slug } from "../lib/slug.js";

const site = join(dirname(fileURLToPath(import.meta.url)), "..");
const root = join(site, "..");
for (const dir of ["public/fonts", "lib/made"]) mkdirSync(join(site, dir), { recursive: true });
for (const font of readdirSync(join(root, "canvas/public/fonts")).filter((f) => f.startsWith("alegreya-sans"))) cpSync(join(root, "canvas/public/fonts", font), join(site, "public/fonts", font));
cpSync(join(root, "docs/brand/nova-mark-ink.svg"), join(site, "public/mark.svg"));
cpSync(join(root, "canvas/src/spaces/relief.js"), join(site, "lib/made/relief.js"));
const word = readFileSync(join(root, "docs/brand/nova-wordmark-paper.svg"), "utf8").replace(/<title>.*?<\/title>/, "").replace('role="img"', 'aria-hidden="true"');
writeFileSync(join(site, "lib/made/wordmark.js"), `export default ${JSON.stringify(word)};\n`);

const plain = (s) => s.replace(/```[\s\S]*?```/g, (m) => m.replace(/```\w*/g, " ")).replace(/<[^>]+>/g, " ").replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/[`*_|#>]/g, " ").replace(/:?-{3,}:?/g, " ").replace(/\s+/g, " ").trim();
const toc = {};
const search = [];
for (const page of PAGES) {
  const file = join(site, "app/docs", page.slug, "page.mdx");
  if (!existsSync(file)) throw new Error(`The guide lists "${page.title}" but ${file} isn't there.`);
  const text = readFileSync(file, "utf8").replace(/^(?:import|export) .*$/gm, "");
  const parts = text.replace(/```[\s\S]*?```/g, (m) => m.replace(/^#/gm, "\u0000")).split(/^## /m);
  toc[page.href] = parts.slice(1).map((p) => { const name = plain(p.split("\n", 1)[0]); return { id: slug(name), name }; });
  search.push({ href: page.href, page: page.title, name: "", text: plain(`${page.lead} ${parts[0]}`).replaceAll("\u0000", "#") });
  for (const part of parts.slice(1)) {
    const name = plain(part.split("\n", 1)[0]);
    search.push({ href: `${page.href}#${slug(name)}`, page: page.title, name, text: plain(part.slice(part.indexOf("\n") + 1)).replaceAll("\u0000", "#") });
  }
}
writeFileSync(join(site, "lib/made/toc.js"), `export default ${JSON.stringify(toc)};\n`);
writeFileSync(join(site, "public/search.json"), JSON.stringify(search));
console.log(`prepared ${PAGES.length} pages, ${search.length} searchable parts`);
