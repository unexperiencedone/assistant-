"""Local documents as text: PDF (pdftotext), Word (.docx), or plain text.

One reader with one guard, shared by the read_file tool and the research pipeline:
inside the home folder only, never a secret file (section 9 of the system's AGENTS.md), never a binary
dumped as text. `text_of` raises DocumentError with a sentence a model can act on.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

SECRET_NAMES = {".env", "nova_token", "id_rsa", "id_ed25519", "credentials.json", "token.json", ".netrc"}
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".kdbx", ".gpg", ".asc")
MAX_TEXT_BYTES = 20_000_000


class DocumentError(ValueError):
    pass


def resolve(path: str) -> Path:
    """The real path, if it is one a model may read; DocumentError otherwise."""
    target = Path(os.path.expandvars(path or "")).expanduser()
    try:
        target = target.resolve(strict=True)
    except OSError:
        raise DocumentError(f"No such file: {path}. find_items can locate it by name.") from None
    if Path.home().resolve() not in target.parents:
        raise DocumentError("Only files inside the home folder can be read.")
    name = target.name.lower()
    if name in SECRET_NAMES or name.startswith(".env") or name.endswith(SECRET_SUFFIXES) \
            or ".ssh" in target.parts or ".gnupg" in target.parts:
        raise DocumentError("That file holds secrets; it can't be read out to a model.")
    if not target.is_file():
        raise DocumentError(f"{target} is a folder, not a file.")
    return target


def text_of(path: str | Path) -> tuple[Path, str]:
    target = resolve(str(path))
    suffix = target.suffix.lower()
    try:
        if suffix == ".pdf":
            done = subprocess.run(["pdftotext", "-layout", "-q", str(target), "-"],
                                  capture_output=True, text=True, timeout=60)
            if not done.stdout.strip():
                raise DocumentError("That PDF has no text layer (a scan); it can't be read as text.")
            return target, done.stdout
        if suffix == ".docx":
            import docx

            document = docx.Document(str(target))
            parts = [p.text for p in document.paragraphs]
            for table in document.tables:
                parts.extend(" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows)
            return target, "\n".join(parts)
        if target.stat().st_size > MAX_TEXT_BYTES:
            raise DocumentError("That file is too large to read as text.")
        raw = target.read_bytes()
        if b"\x00" in raw[:4096]:
            raise DocumentError(f"{target.name} is a binary file, not text.")
        return target, raw.decode("utf-8", "replace")
    except FileNotFoundError:
        raise DocumentError("pdftotext isn't installed, so PDFs can't be read.") from None
    except DocumentError:
        raise
    except Exception as exc:
        raise DocumentError(f"Couldn't read {target.name}: {exc}") from exc
