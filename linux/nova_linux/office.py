"""Word documents without Word: python-docx, with real Word styles, opened in the default
.docx app (LibreOffice Writer on Ubuntu)."""

from __future__ import annotations

from pathlib import Path

from assistant.automation.controls import OfficeError


def write(blocks: list[tuple[str, str]], out: Path, visible: bool = True) -> Path:
    try:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Inches
    except ImportError as exc:
        raise OfficeError("python-docx is required to write .docx files (pip install python-docx)") from exc

    doc = Document()
    styles = {"title": "Title", "h1": "Heading 1", "h2": "Heading 2", "h3": "Heading 3",
              "bullet": "List Bullet", "number": "List Number", "normal": "Normal"}
    for style, text in blocks:
        if style == "image":
            caption, img_path = text.split("|", 1) if "|" in text else ("", text)
            picture = Path(img_path.strip()).expanduser().resolve()
            if picture.is_file():
                doc.add_picture(str(picture), width=Inches(6))
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                if caption.strip():
                    para = doc.add_paragraph()
                    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    para.add_run(caption.strip()).italic = True
            continue
        if style == "table":
            lines = [row.split("\t") for row in text.split("\n")]
            table = doc.add_table(rows=0, cols=max(len(row) for row in lines), style="Table Grid")
            for n, row in enumerate(lines):
                for cell, value in zip(table.add_row().cells, row):
                    cell.text = value
                    for run in cell.paragraphs[0].runs:
                        run.bold = n == 0
            doc.add_paragraph()
            continue
        if style == "quote":
            doc.add_paragraph().add_run(f"“{text}”").italic = True
            continue
        doc.add_paragraph(text, style=styles.get(style, "Normal"))
    doc.save(str(out))
    if visible:
        from .apps import launch

        launch(str(out))
    return out
