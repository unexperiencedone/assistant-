// Serves site/out the way GitHub Pages does:  npm run build && npm run preview
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const out = fileURLToPath(new URL("../out", import.meta.url));
const types = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg", ".woff2": "font/woff2", ".mp4": "video/mp4", ".mp3": "audio/mpeg", ".xml": "application/xml", ".webmanifest": "application/manifest+json", ".vtt": "text/vtt", ".txt": "text/plain" };
createServer((req, res) => {
  const path = decodeURIComponent(new URL(req.url, "http://x").pathname).replace(/^\/assistant-/, "");
  let file = join(out, normalize(path));
  if (!file.startsWith(out)) return res.writeHead(403).end();
  if (existsSync(file) && statSync(file).isDirectory()) file = join(file, "index.html");
  const found = existsSync(file);
  if (!found) file = join(out, "404.html");
  const size = statSync(file).size;
  const range = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
  const head = { "Content-Type": types[extname(file)] || "application/octet-stream", "Accept-Ranges": "bytes" };
  if (req.method === "HEAD") return res.writeHead(found ? 200 : 404, { ...head, "Content-Length": size }).end();
  if (range) {
    const start = +range[1];
    const end = range[2] ? +range[2] : size - 1;
    res.writeHead(206, { ...head, "Content-Range": `bytes ${start}-${end}/${size}`, "Content-Length": end - start + 1 });
    return createReadStream(file, { start, end }).pipe(res);
  }
  res.writeHead(found ? 200 : 404, { ...head, "Content-Length": size });
  createReadStream(file).pipe(res);
}).listen(8791, "127.0.0.1", () => console.log("http://127.0.0.1:8791/assistant-/"));
