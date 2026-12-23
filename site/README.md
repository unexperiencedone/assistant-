# Nova's site

The front page and the guide, live at https://unexperiencedone.github.io/assistant-/.
Next.js, exported as plain files. A push to `main` that touches this folder deploys it
to GitHub Pages. The same folder builds on Vercel, at the top of its own domain.

## On Vercel

1. New project from this repository, **Root Directory** `site`. Everything else is detected.
2. Environment variables, all optional: `NOVA_CONTACT` (the address people write to),
   `SITE_URL` (your own domain, as `https://...`; without it Vercel's production address is
   used), `GOOGLE_VERIFICATION` (another Search Console code; the current one is in `app/layout.jsx`).
3. Once that address is the main one, set the repository variable `SITE_URL` to it too. The
   GitHub Pages copy then names it as the original, so the two don't compete in search.
4. In Search Console, add the address and submit `sitemap.xml`.

```bash
npm install
npm run dev        # http://localhost:8790/assistant-/
npm run build && npm run preview   # the real export, as GitHub Pages serves it
```

| Where | What |
|---|---|
| `lib/docs.js` | The guide's pages and their order. Menu, headings, search and previous/next come from it. |
| `app/docs/<page>/page.mdx` | One page each. Start with the two `meta` lines, then the text. The heading comes from `lib/docs.js`. |
| `app/home.css`, `components/show/` | The front page |
| `components/show/Field.jsx` | The drawing behind it, in WebGL: globe, hills, screen, strands. `stage.js` says which scene looks how |
| `components/show/Direct.jsx` | All scroll motion (GSAP). Scenes are CSS sticky, never pinned by script |
| `components/show/voice.js`, `Sound.jsx` | Nova's voice: the welcome, the cues, captions and the switch |
| `public/voice/`, `lib/voice.json` | The recorded lines and their captions. Change both together |
| `lib/facts.js` | What search engines are told (schema.org). True and visible on the page, or not there |
| `public/og.png` | The picture shown when a link is shared: the opening scene at 1200 × 630 |
| `components/Journey.jsx`, `lib/routes.js` | The way three real requests went |
| `components/Reach.jsx`, `public/clips/` | The quick ways in, filmed on the demo computer |
| `lib/features.json` | Every feature, once. The front page and the guide both read it. |
| `components/Tour.jsx` | One camera over real desktop pictures. `look` is centre x, centre y and width, in a 1920 × 1080 desktop. |
| `scripts/prepare.mjs` | Reads the pages for search and turns the wordmark into a module. Runs before each build. Nothing outside `site/` is needed. |
| `public/shots/` | Pictures of Nova on a demo computer, with sample files and made-up keys. Never from a real one. |

The address people write to comes from the repository variable `NOVA_CONTACT`. Without it the
page points to GitHub issues. Times and numbers in `jobs.json` and `lib/routes.js` were measured
on the runs in the film: change them only with a new recording.
