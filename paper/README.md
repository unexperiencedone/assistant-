# The Nova paper

*Writing Itself Out of the Job: Design and Autobiographical Deployment of a Cost-Ordered,
Self-Automating Desktop Voice Assistant.* LaTeX, about 25 pages in a neutral preprint
layout that arXiv and most journals accept for a first submission.

## Build

```bash
cd paper
latexmk -pdf nova.tex          # nova.pdf
```

## Numbers

Every measured value in the paper is a macro (`\nvPctNoPaid`, `\nvCostWin`, ...) from
`generated/numbers.tex`, and every chart reads a table in `generated/`. Both are written by
one script from Nova's own logs, so no number is typed by hand:

```bash
cd ~/DATA/Projects/Own-Products/Assistant
.venv/bin/python paper/analysis/extract.py   # then rebuild the PDF
```

The script writes aggregates only, never request text. Re-running it after more use
changes the numbers, and some sentences describe the current values in words (for example,
which week was lowest in Section 6.4). Re-read Sections 6.4 and 6.5 after a re-run.

## Layout

| File | Holds |
|---|---|
| `nova.tex` | preamble, title, the order of sections |
| `sections/*.tex` | the text, one file per section; class-independent |
| `references.bib` | the bibliography (natbib, numeric) |
| `figures/` | the two pointing screenshots (headless GNOME test session) |
| `analysis/extract.py` | computes every number and chart table |
| `generated/` | the script's output: macros and plot tables |

## Moving to a publisher's template

The sections don't depend on the document class, so only `nova.tex` changes. The
publisher classes come with Ubuntu's `texlive-publishers` package, which isn't installed.
ACM's class also needs `texlive-fonts-extra`. Install them (this asks for your password)
with:

```bash
nova linux root apt-install texlive-publishers
nova linux root apt-install texlive-fonts-extra
```

- **ACM** (TiiS, PACM HCI): `\documentclass[acmsmall,review,anonymous]{acmart}`. Delete the
  "type" block, the natbib and hyperref lines, and `\bibliographystyle{abbrvnat}`. acmart
  loads its own fonts, natbib and hyperref, and uses `ACM-Reference-Format`. Move the
  abstract inside the preamble and add `\ccsdesc` and `\keywords`.
- **Elsevier** (IJHCS, JSS): `\documentclass[review]{elsarticle}`, the `frontmatter` block
  for the title and author, and `elsarticle-num` as the bibliography style.

## Before submitting

- [ ] Read it all once, as the author; change anything that doesn't sound like you.
- [ ] Confirm the Funding and Use of generative AI statements in `sections/10-declarations.tex`.
- [x] Repo made private (2026-11-07); the Data and code availability statement now says
      the code is not public and the analysis script is available on request.
- [ ] Choose the venue, then switch the template as above if it requires one.
- [ ] For arXiv: upload `nova.tex`, `nova.bbl`, `sections/`, `generated/` and `figures/`.
      A first submission to a category may need an endorsement from an existing author.
