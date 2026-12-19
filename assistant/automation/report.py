"""Research reports: Markdown in, a saved .md and a rendered page out.

The Word writer (office.py) knows headings, bullets and images, which is right for an
article and wrong for a report: docs/document_standards.md asks for tables, callouts and
Mermaid diagrams, and python-docx would print all three as literal pipes and fences. So a
report is kept as what it was written in -- Markdown, readable in any editor and on
GitHub -- and beside it an HTML page that renders the tables and draws the diagrams,
opened in the user's browser.

`check` reads the draft against the standard's mechanical rules (captions with
takeaways, figures introduced before they appear, a visual every 300-500 words). Its
notes go back to the model with the saved paths; it never blocks the save, because a
report with one weak caption is still worth having.
"""

from __future__ import annotations

import html
import re
import subprocess
import time
from pathlib import Path

# Pinned: an unpinned CDN script changes under the page without anyone deciding it should.
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.min.js"
WORDS_PER_VISUAL = 500

_CAPTION = re.compile(r"^\*?_?Figure\s+(\d+)\s*:\s*(.+?)\s+[—–-]\s+(.+?)\*?_?\s*$", re.I)
_FIGURE_LINE = re.compile(r"^\*?_?Figure\s+\d+", re.I)
_FENCE = re.compile(r"^```(\w*)")


# docs/document_standards.md, the parts a model can follow without reading the whole file.
STANDARD = (
    "\n\nReport standard for write_report (Markdown):"
    "\n- Structure: '# Title'; a metadata line (today's date, {today}, and the number of sources); '> **Executive summary:** ...' as "
    "a callout; '## Scope and method'; '## Findings' with '### Finding 1: ...' and so on, each citing "
    "sources inline as [1], [2]; '## Risks and opportunities' as a table (item, likelihood, impact, note); "
    "'## Action plan' as numbered steps; '## Sources' as a numbered list of titles with links."
    "\n- Diagrams are fenced ```mermaid blocks: flowchart LR or TD for a process or architecture, "
    "sequenceDiagram for interactions, stateDiagram-v2 for states. Comparisons are Markdown tables."
    "\n- Introduce every diagram and table in the sentence just before it ('As Figure 1 below shows, ...'), "
    "and put its caption on the line right after it as '*Figure N: Title — one-sentence takeaway.*'."
    "\n- A diagram, table or callout at least every 400 words."
    "\n- Every number and specification comes from a page you read, cited. Where sources disagree, say "
    "so; where only a leak or rumour says it, label it as one.")


def reports_dir() -> Path:
    from .office import default_documents_dir

    return default_documents_dir() / "Reports"


def _blocks(markdown: str) -> list[tuple[str, str]]:
    """(kind, text) per block: 'diagram', 'code', 'table', 'callout', 'caption', 'heading', 'text'."""
    out: list[tuple[str, str]] = []
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = _FENCE.match(line.strip())
        if fence:
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            out.append(("diagram" if fence.group(1).lower() == "mermaid" else "code", "\n".join(body)))
        elif line.lstrip().startswith("|"):
            body = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                body.append(lines[i])
                i += 1
            out.append(("table", "\n".join(body)))
            continue
        elif line.lstrip().startswith(">"):
            out.append(("callout", line))
        elif _FIGURE_LINE.match(line.strip()):
            out.append(("caption", line.strip()))
        elif line.lstrip().startswith("#"):
            out.append(("heading", line))
        elif line.strip():
            out.append(("text", line))
        i += 1
    return out


def check(markdown: str) -> list[str]:
    """What the draft misses of the standard's mechanical rules, one note per problem."""
    notes: list[str] = []
    blocks = _blocks(markdown)
    figures = 0
    words_since_visual = 0
    for index, (kind, text) in enumerate(blocks):
        if kind in ("diagram", "table"):
            figures += 1
            words_since_visual = 0
            before = " ".join(t for k, t in blocks[max(0, index - 2):index] if k == "text")
            if not re.search(r"\b(figure|table)\s+\d+\b|\bbelow\b", before, re.I):
                notes.append(f"Visual {figures} ({kind}) isn't introduced in the text just before it.")
            after = next((t for k, t in blocks[index + 1:index + 3] if k == "caption"), "")
            if not after:
                notes.append(f"Visual {figures} ({kind}) has no 'Figure N: Title — takeaway' caption after it.")
            elif not _CAPTION.match(after):
                notes.append(f"Caption '{after[:60]}' needs a takeaway: 'Figure N: Title — one-sentence takeaway'.")
        elif kind == "callout":
            words_since_visual = 0
        elif kind == "text":
            words_since_visual += len(text.split())
            if words_since_visual > WORDS_PER_VISUAL:
                notes.append(f"Over {WORDS_PER_VISUAL} words in a row without a diagram, table or callout "
                             f"(near: '{text[:50]}').")
                words_since_visual = 0
    if figures == 0:
        notes.append("No diagram or table at all; a report needs at least one.")
    return notes


_LABEL = re.compile(r'(?<=\w)(\[|\{|\()(?![\[({"/\\])([^\[\]{}"\n]+?)(\]|\}|\))(?=\s|$|;|-|:::)')
_ARROW_TEXT = re.compile(r'\|([^|"\n]*[()\[\]{}][^|"\n]*)\|')
_PAIR = {"[": "]", "{": "}", "(": ")"}


def drawable(source: str) -> str:
    """A flowchart with its labels quoted. Models write `A[Coil\\n(Evaporator)]`; unquoted
    brackets stop Mermaid, and the reader got a bomb and "Syntax error in text"
    (2026-12-19). Other kinds of diagram are left as they are."""
    if not re.match(r"\s*(?:flowchart|graph)\b", source):
        return source

    def quoted(match: re.Match[str]) -> str:
        opening, label, closing = match.groups()
        if _PAIR[opening] != closing:
            return match.group(0)
        return f'{opening}"{label.strip()}"{closing}'

    lines = []
    for line in source.replace("\\n", "<br/>").splitlines():
        if not re.match(r"\s*(?:%%|style|classDef|class|linkStyle|click|subgraph|direction)\b", line):
            line = _ARROW_TEXT.sub(lambda m: f'|"{m.group(1).strip()}"|', _LABEL.sub(quoted, line))
        lines.append(line)
    return "\n".join(lines) + "\n"


def to_html(markdown: str, title: str) -> str:
    from markdown_it import MarkdownIt  # ships with rich, already a dependency

    md = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")
    default_fence = md.renderer.rules.get("fence")

    def fence(tokens, idx, options, env):
        token = tokens[idx]
        if token.info.strip().lower() == "mermaid":
            return f'<pre class="mermaid">{html.escape(drawable(token.content))}</pre>\n'
        return default_fence(tokens, idx, options, env)

    md.renderer.rules["fence"] = fence
    body = md.render(markdown)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root {{ --bg:#f5f5f2; --ink:#0d0d0d; --rule:#a9c8e8; --muted:#4a4a4a; --spot:#ff1f6f; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#141414; --ink:#ececec; --rule:#3d5a78; --muted:#b0b0b0; }} }}
body {{ background:var(--bg); color:var(--ink); font:17px/1.65 system-ui, sans-serif; margin:0; }}
main {{ max-width:860px; margin:0 auto; padding:40px 16px 80px; }}
h1 {{ font-size:2rem; line-height:1.2; border-bottom:3px solid var(--ink); padding-bottom:.4em; }}
h2 {{ margin-top:2.2em; border-bottom:1px solid var(--rule); padding-bottom:.2em; }}
blockquote {{ margin:1.4em 0; padding:.8em 1.1em; border-left:5px solid var(--spot); background:color-mix(in srgb, var(--rule) 18%, transparent); }}
table {{ border-collapse:collapse; width:100%; margin:1.2em 0; font-size:.95rem; display:block; overflow-x:auto; }}
th, td {{ border:1px solid var(--rule); padding:.45em .7em; text-align:left; vertical-align:top; }}
th {{ background:color-mix(in srgb, var(--rule) 30%, transparent); }}
pre {{ overflow-x:auto; padding:1em; border:2px solid var(--ink); }}
pre.mermaid {{ border:none; text-align:center; background:transparent; }}
em {{ color:var(--muted); }}
a {{ color:inherit; }}
</style></head>
<body><main>
{body}
</main>
<script src="{MERMAID}"></script>
<script>
mermaid.initialize({{ startOnLoad: false, theme: matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'neutral' }});
(async () => {{
  for (const pre of document.querySelectorAll('pre.mermaid')) {{
    const source = pre.textContent;
    if (await mermaid.parse(source, {{ suppressErrors: true }})) await mermaid.run({{ nodes: [pre] }});
    else {{ pre.className = 'undrawn'; pre.textContent = 'This diagram could not be drawn. Its source:\\n\\n' + source; }}
  }}
}})();
</script>
</body></html>
"""


def write_report(markdown: str, title: str, open_it: bool = True, folder: Path | None = None,
                 replace: Path | None = None) -> tuple[Path, Path, list[str]]:
    """Save `<title>.md` and `<title>.html` under Documents/Reports.

    Never overwrites, except `replace`: the .md this same job saved minutes ago, which a
    revision should update in place rather than leave a near-copy beside.
    """
    if not markdown.strip():
        raise ValueError("the report is empty")
    if not markdown.lstrip().startswith("# "):
        markdown = f"# {title}\n\n{markdown}"
    name = re.sub(r'[<>:"/\\|?*\n\r]+', "", title)[:80].strip() or "Report"
    target = Path(folder or reports_dir()).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    md_path = Path(replace) if replace else target / f"{name}.md"
    if not replace and (md_path.exists() or md_path.with_suffix(".html").exists()):
        md_path = target / f"{name} {time.strftime('%Y-%m-%d %H%M%S')}.md"
    html_path = md_path.with_suffix(".html")
    md_path.write_text(markdown, encoding="utf-8")
    html_path.write_text(to_html(markdown, title), encoding="utf-8")
    if open_it and not replace:
        try:
            from ..paths import child_env

            subprocess.Popen(["xdg-open", str(html_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=child_env(),
                             start_new_session=True)
        except OSError:
            pass        # saved is what matters; the path goes back to the user either way
    return md_path, html_path, check(markdown)
