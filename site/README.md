# The landing page

`node site/build.mjs` builds it into `site/dist`; `.github/workflows/site.yml` puts that on GitHub Pages.

- `index.html`, `style.css`, `page.js`: the page. `{{NAMES}}` are filled by `build.mjs`.
- `jobs.json`: the jobs in the video, how long each really took, and where it starts in the film. The map is drawn from it with the app's own code.
- `media/`: the film, its captions, the poster and the pictures, all recorded from Nova on a demo computer.
- The contact address is the repository variable `NOVA_CONTACT`. Without it, the page points to GitHub issues.
