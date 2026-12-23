"""Create Word documents from simple Markdown:

    # Title / heading 1      ## Heading 2      ### Heading 3
    - bullet or * bullet     blank line = new paragraph     **bold** markers are removed

    nova word write --file article.md [--title "AirGated"] [--out article.docx] [--hidden]

This reads the Markdown and chooses the file; host.office writes it (Word itself on
Windows, python-docx on Linux).
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from .. import host
from .controls import OfficeError  # noqa: F401  (re-exported)


def default_documents_dir() -> Path:
    return host.session.folder("DOCUMENTS")


def parse_markdown(text: str) -> list[tuple[str, str]]:
    """-> [(style, text)], merging wrapped lines into paragraphs."""
    blocks: list[tuple[str, str]] = []
    paragraph: list[str] = []

    rows: list[str] = []            # a table's rows, cells joined by tabs

    def flush() -> None:
        if paragraph:
            blocks.append(("normal", " ".join(paragraph)))
            paragraph.clear()
        if rows:
            blocks.append(("table", "\n".join(rows)))
            rows.clear()

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        if line.startswith("|") and line.count("|") > 1:
            if paragraph:
                flush()
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                rows.append("\t".join(cells))
            continue
        if rows:
            flush()
        if re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", line):      # a rule: headings already divide a document
            flush()
        elif m := re.match(r"^(#{1,6})\s+(.*)", line):
            flush()
            blocks.append(({1: "h1", 2: "h2"}.get(len(m.group(1)), "h3"), m.group(2)))
        elif m := re.match(r"^[-*•]\s+(.*)", line):
            flush()
            blocks.append(("bullet", m.group(1)))
        elif m := re.match(r"^\d+[.)]\s+(.*)", line):
            flush()
            blocks.append(("number", m.group(1)))
        elif m := re.match(r"^!\[(.*?)\]\((.*?)\)", line):
            flush()
            blocks.append(("image", f"{m.group(1)}|{m.group(2)}"))
        elif m := re.match(r"^>\s*(.*)", line):
            flush()
            blocks.append(("quote", m.group(1)))
        else:
            paragraph.append(line)
    flush()
    return [(style, re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), body)) for style, body in blocks]


def _prepare(content: str, title: str, out: Path | None) -> tuple[list[tuple[str, str]], Path]:
    blocks = parse_markdown(content)
    if title and not (blocks and blocks[0][0] in ("h1", "title") and blocks[0][1].strip() == title.strip()):
        blocks.insert(0, ("title", title))
    elif blocks and blocks[0][0] == "h1":
        blocks[0] = ("title", blocks[0][1])  # first heading becomes the document title
    if not blocks:
        raise OfficeError("nothing to write")
    name = re.sub(r'[<>:"/\\|?*]+', "", (title or blocks[0][1]))[:80].strip() or "Document"
    out = out or default_documents_dir() / f"{name}.docx"
    out = Path(out).expanduser().resolve()
    if out.exists():
        out = out.with_name(f"{out.stem} {time.strftime('%Y-%m-%d %H%M%S')}{out.suffix}")  # never overwrite
    out.parent.mkdir(parents=True, exist_ok=True)
    return blocks, out


def write_document(content: str, title: str = "", out: Path | None = None, visible: bool = True) -> Path:
    blocks, out = _prepare(content, title, out)
    return host.office.write(blocks, out, visible)
