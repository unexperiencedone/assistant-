"""Research reports as fixed, checked steps (pipeline.py), grounded by code (grounding.py)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from .pipeline import Brain, Outcome, ResearchPipeline, StepFailed, reply_of

__all__ = ["Brain", "Outcome", "ResearchPipeline", "StepFailed", "reply_of", "researcher"]


def researcher(agent: Any, settings: Any, base_dir: Path, local_system: Any = None,
               progress: Callable[[str, str], None] | None = None,
               doing: Callable[[str], None] | None = None) -> Callable[[str], str]:
    """The research_report tool's engine: one pipeline run per request, on its own copy
    of the brain (background key lane), answered in one spoken-length line."""

    def find_file(name: str) -> str | None:
        if local_system is None:
            return None
        hits = local_system.find(Path(name).name, kind="file", limit=1)
        return str(hits[0].path) if hits else None

    def run(request: str) -> str:
        brain = agent.spawn()
        brain.key_lane = "background"
        trace_dir = Path(getattr(settings, "trace_dir", "data/research"))
        pipeline = ResearchPipeline(
            Brain(brain, threading.Event()), find_file=find_file,
            trace_dir=trace_dir if trace_dir.is_absolute() else base_dir / trace_dir,
            max_sources=int(getattr(settings, "max_sources", 8)),
            judge_batch=int(getattr(settings, "judge_batch", 10)), progress=progress, doing=doing)
        try:
            return pipeline.run(request).spoken()
        except StepFailed as exc:
            return f"Research stopped at the {exc.step} step: {exc.reason}."

    return run
