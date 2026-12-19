# Nova's site

The front page and the guide, live at https://unexperiencedone.github.io/assistant-/.
Next.js, exported as plain files. A push to `linux-port` that touches this folder deploys it.

```bash
npm install
npm run dev        # http://localhost:8790/assistant-/
npm run build && npm run preview   # the real export, as GitHub Pages serves it
```

| Where | What |
|---|---|
| `lib/docs.js` | The guide's pages and their order. Menu, headings, search and previous/next come from it. |
| `app/docs/<page>/page.mdx` | One page each. Start with the two `meta` lines, then the text. The heading comes from `lib/docs.js`. |
| `components/Relief.jsx` | The standing map, drawn by the app's own `relief.js` from `jobs.json` |
| `components/Journey.jsx`, `lib/routes.js` | The way three real requests went |
| `components/Reach.jsx`, `public/clips/` | The quick ways in, filmed on the demo computer |
| `lib/features.json` | Every feature, once. The front page and the guide both read it. |
| `components/Tour.jsx` | One camera over real desktop pictures. `look` is centre x, centre y and width, in a 1920 × 1080 desktop. |
| `scripts/prepare.mjs` | Copies fonts, mark and map code from the repository, and reads the pages for search. Runs before each build. |
| `public/shots/` | Pictures of Nova on a demo computer, with sample files and made-up keys. Never from a real one. |

The address people write to comes from the repository variable `NOVA_CONTACT`. Without it the
page points to GitHub issues. Times and numbers in `jobs.json` and `lib/routes.js` were measured
on the runs in the film: change them only with a new recording.
