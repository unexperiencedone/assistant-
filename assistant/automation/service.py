"""Automations for the running assistant: matching spoken phrases, reloading
edited files, and running them in the background."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..events import EventBus
from ..paths import system_automations
from .macros import Macro, MacroRunner, load_all


def best_match(macros: list[Macro], utterance: str) -> tuple[Macro, dict[str, str]] | None:
    """The automation whose phrase says the most of the sentence in its own words; the
    earlier file on a tie. Filename order alone decided before, so "play in order" went to
    play_song's "play {query}" and searched for a song called "in order" instead of
    turning shuffle off (golden set, 2026-11-14)."""
    best: tuple[int, Macro, dict[str, str]] | None = None
    for macro in macros:
        params = macro.match(utterance)
        if params is None:
            continue
        literal = len(utterance.split()) - sum(len(v.split()) for v in params.values())
        if best is None or literal > best[0]:
            best = (literal, macro, params)
    return (best[1], best[2]) if best else None


class AutomationService:
    def __init__(self, folder: Path, bus: EventBus, open_app: Callable[[str], bool], say: Callable[[str], None],
                 phone: Any = None, watches: Any = None) -> None:
        self.folder = folder
        self.bus = bus
        self.runner = MacroRunner(bus, open_app, say, phone=phone, watches=watches)
        self._macros: list[Macro] = []
        self._stamp: tuple = ()
        self.reload_if_changed()

    def reload_if_changed(self) -> None:
        """Pick up new or edited automation files without restarting Nova."""
        if not self.folder.is_dir():
            return
        stamp = tuple(sorted((p.name, p.stat().st_mtime) for folder in (self.folder, system_automations()) for p in folder.glob("*.toml")))
        if stamp != self._stamp:
            self._macros = load_all(self.folder)
            self._stamp = stamp

    @property
    def macros(self) -> list[Macro]:
        self.reload_if_changed()
        return self._macros

    def match(self, utterance: str) -> tuple[Macro, dict[str, str]] | None:
        return best_match(self.macros, utterance)

    def corpus(self) -> list[tuple[str, str, str]]:
        """Every phrase every automation answers to, for the loose matcher."""
        return [("automation", macro.name, phrase)
                for macro in self.macros for phrase in macro.phrases]

    def by_name(self, name: str) -> Macro | None:
        return next((macro for macro in self.macros if macro.name == name), None)

    def start(self, macro: Macro, params: dict[str, str], utterance: str) -> bool:
        return self.runner.start(macro, params, utterance)
