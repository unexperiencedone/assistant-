"""Commands by meaning: the catalogue (commands.toml), the parsers, and the executors.

    frame = commands.parse("arijit singh laga do")
    # Frame(action="media.play", slots={"query": "arijit singh", "service": "spotify"})

`parse` is the rules alone, instant and offline. `model.parse_by_model` asks a free model
when the rules return None. `run.FrameRunner` hands a frame to the code that does it.
"""

from __future__ import annotations

from .catalogue import Action, Catalogue, CatalogueError, Slot, load
from .parse import Frame, finish
from .parse import parse as _parse


def parse(text: str, catalogue: Catalogue | None = None, sites: dict[str, str] | None = None) -> Frame | None:
    return _parse(text, catalogue if catalogue is not None else load(), sites)


__all__ = ["Action", "Catalogue", "CatalogueError", "Frame", "Slot", "finish", "load", "parse"]
