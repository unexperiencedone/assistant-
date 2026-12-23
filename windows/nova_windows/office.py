"""Word documents through Word's own automation (COM) API.

Much more reliable than clicking through Word's window: the text, headings and bullets go
straight into the document, and it works the same whatever state the Word UI is in."""

from __future__ import annotations

from pathlib import Path

from assistant.automation.controls import OfficeError

WD_STYLE = {"title": -63, "h1": -2, "h2": -3, "h3": -4, "normal": -1, "bullet": -49, "number": -50, "quote": -1, "image": -1}
WD_FORMAT_DOCX = 16  # wdFormatDocumentDefault


def write(blocks: list[tuple[str, str]], out: Path, visible: bool = True) -> Path:
    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:
        raise OfficeError("pywin32 is required for Word automation") from exc

    pythoncom.CoInitialize()
    try:
        word = win32com.client.Dispatch("Word.Application")
    except Exception as exc:
        raise OfficeError(f"couldn't start Word: {exc}") from exc
    word.Visible = visible
    doc = word.Documents.Add()
    selection = word.Selection
    for i, (style, text) in enumerate(blocks):
        if style == "image":
            caption, img_path = text.split("|", 1) if "|" in text else ("", text)
            p = Path(img_path.strip()).expanduser().resolve()
            if p.is_file():
                selection.InlineShapes.AddPicture(FileName=str(p), LinkToFile=False, SaveWithDocument=True)
                selection.TypeParagraph()
                if caption.strip():
                    selection.Style = doc.Styles(WD_STYLE["normal"])
                    selection.Font.Italic = True
                    selection.TypeText(caption.strip())
                    selection.Font.Italic = False
                    if i < len(blocks) - 1:
                        selection.TypeParagraph()
            continue
        elif style == "quote":
            selection.Style = doc.Styles(WD_STYLE["normal"])
            selection.Font.Italic = True
            selection.TypeText(f"“{text}”")
            selection.Font.Italic = False
        else:
            if style == "table":      # Word by COM: one line a row, cells between bars
                text = text.replace("\t", " | ").replace("\n", "\v")
            selection.Style = doc.Styles(WD_STYLE.get(style, WD_STYLE["normal"]))
            selection.TypeText(text)
        if i < len(blocks) - 1:
            selection.TypeParagraph()
    doc.SaveAs2(str(out), FileFormat=WD_FORMAT_DOCX)
    if visible:
        doc.Activate()
        selection.HomeKey(Unit=6)  # wdStory: scroll back to the top
    else:
        doc.Close(SaveChanges=False)
        if word.Documents.Count == 0:
            word.Quit()
    return out
