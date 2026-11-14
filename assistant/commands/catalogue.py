"""The command catalogue: what Nova can be asked to do, by meaning (commands.toml).

A phrase list grows by one entry per new wording; an action does not. "Put Arijit on
Spotify", "spotify play arijit" and "arijit singh laga do" are three phrases and one
action, `media.play`, with one slot filled two ways. The catalogue is the list of those
actions, each pointing at code that already exists (an automation, an intent handler, a
local command, or an agent turn), so adding a wording never needs a new automation.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..paths import APP_DIR

DEFAULT_PATH = APP_DIR / "commands.toml"
RUN_KINDS = ("automation", "intent", "local", "agent")
# Slot types whose value is the rest of the words; the resolvers (resolve.py) give them
# meaning. A choice, a number or a site is constrained by what it may be.
FREE_TYPES = {"text", "app", "person", "path", "when", "duration"}
CONSTRAINED_TYPES = {"choice", "number", "site"}
SLOT_TYPES = FREE_TYPES | CONSTRAINED_TYPES


class CatalogueError(ValueError):
    pass


@dataclass
class Slot:
    name: str
    type: str = "text"
    required: bool = False
    values: list[str] = field(default_factory=list)
    synonyms: dict[str, list[str]] = field(default_factory=dict)
    default: str = ""
    ignore: list[str] = field(default_factory=list)
    # A free value longer than this is a sentence, not a value: "you haven't told me
    # proper news" ends in "news" and is a complaint, not a news topic. 0 = no limit.
    max_words: int = 0

    def spellings(self) -> dict[str, str]:
        """Every way a choice may be said -> the value it means."""
        said = {v.lower(): v for v in self.values}
        for value, words in self.synonyms.items():
            for word in words:
                said.setdefault(word.lower(), value)
        return said

    def canonical(self, said: str) -> str | None:
        """The value a choice was said as, or None when it is not one of them."""
        return self.spellings().get(" ".join(said.lower().replace("-", " ").split()))

    def clean(self, value: str) -> str:
        """Drop the words that carry no value ("play some music" -> "")."""
        drop = {w.lower() for w in self.ignore}
        return " ".join(w for w in value.split() if w.lower() not in drop)


@dataclass
class Action:
    name: str
    say: str = ""
    verbs: list[str] = field(default_factory=list)
    verbs_after: list[str] = field(default_factory=list)
    objects: list[str] = field(default_factory=list)
    forms: list[Any] = field(default_factory=list)          # str, or {"form": str, <slot>: fixed value}
    slots: dict[str, Slot] = field(default_factory=dict)
    when_missing: dict[str, str] = field(default_factory=dict)
    run: str = "agent"
    run_by: dict[str, dict[str, str]] = field(default_factory=dict)
    risky: bool = False
    aliases: list[str] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)
    # Words that name the action but none of its required values ("loop", "volume"):
    # read as the action with the slot missing, which resolve.py asks about with options.
    bare: list[str] = field(default_factory=list)
    asks: dict[str, str] = field(default_factory=dict)    # the question for a missing slot

    @property
    def family(self) -> str:
        return self.name.split(".", 1)[0]

    @property
    def task_type(self) -> str:
        return self.name.replace(".", "_")

    def text_slot(self) -> Slot | None:
        """The slot that takes "the rest of the sentence" after a verb, if any."""
        for slot in self.slots.values():
            if slot.type in FREE_TYPES or slot.type == "site":
                return slot
        return None

    def entity_kinds(self) -> dict[str, str]:
        """Which slots name a thing a follow-up can point back to with "it"."""
        kinds = {}
        for name, slot in self.slots.items():
            if slot.type in ("app", "site", "path", "person"):
                kinds[name] = slot.type
            elif self.family == "media" and name == "query":
                kinds[name] = "track"
        return kinds

    def choice_slot(self) -> Slot | None:
        for slot in self.slots.values():
            if slot.type == "choice":
                return slot
        return None

    def executor(self, slots: dict[str, str]) -> str:
        """Where this frame runs, given its values: a choice may pick another executor."""
        for slot_name, table in self.run_by.items():
            value = slots.get(slot_name, "")
            if value in table:
                return table[value]
        return self.run

    def describe(self, slots: dict[str, str] | None = None) -> str:
        """The command named back to the owner: "Play tum hi ho"."""
        values = {name: (slots or {}).get(name) or slot.default or "" for name, slot in self.slots.items()}
        text = re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), ""), self.say or self.name)
        text = re.sub(r"\s+(?:for|on|in|about|from)\s*$", "", " ".join(text.split()))
        return text.strip() or self.name


@dataclass
class Catalogue:
    actions: dict[str, Action]
    path: Path | None = None

    def get(self, name: str) -> Action | None:
        return self.actions.get(name)

    def canonical_task(self, task_type: str) -> str:
        """A [[TASK: x]] name -> the action it means, in task-type spelling ("media_play"),
        so three names for one job are counted as one. Unknown names are kept as they are.
        Underscores, not dots: the name becomes a file, automations/pending/<name>.toml."""
        task_type = (task_type or "").strip().lower()
        for action in self.actions.values():
            if task_type in (action.name, action.task_type) or task_type in action.aliases:
                return action.task_type
        return task_type

    def by_executor(self, target: str) -> Action | None:
        """The action a strict phrase's automation or intent stands for, so a follow-up
        ("play it again") also works after a command that never went through frames."""
        for action in self.actions.values():
            if action.run == target or target in (t for table in action.run_by.values() for t in table.values()):
                return action
        return None

    def implied(self, target: str) -> dict[str, str]:
        """The values a choice-specific executor stands for: play_on_youtube means
        service = youtube, spotify_repeat_one means mode = one."""
        action = self.by_executor(target)
        if action is None:
            return {}
        return {slot: value for slot, table in action.run_by.items() for value, t in table.items() if t == target}

    def families(self) -> dict[str, list[Action]]:
        out: dict[str, list[Action]] = {}
        for action in self.actions.values():
            out.setdefault(action.family, []).append(action)
        return out


def _slot(name: str, raw: dict[str, Any], action: str) -> Slot:
    kind = raw.get("type", "text")
    if kind not in SLOT_TYPES:
        raise CatalogueError(f"{action}: slot {name} has unknown type {kind!r}")
    slot = Slot(name, kind, bool(raw.get("required", False)), [str(v) for v in raw.get("values", [])],
                {str(k): [str(w) for w in v] for k, v in (raw.get("synonyms") or {}).items()},
                str(raw.get("default", "")), [str(w) for w in raw.get("ignore", [])],
                int(raw.get("max_words", 0)))
    if kind == "choice" and not slot.values:
        raise CatalogueError(f"{action}: choice slot {name} lists no values")
    for value in slot.synonyms:
        if value not in slot.values:
            raise CatalogueError(f"{action}: synonyms for {value!r}, which is not a value of {name}")
    return slot


def _check_run(target: str, action: str) -> None:
    kind = target.split(":", 1)[0]
    if kind not in RUN_KINDS or (kind != "agent" and ":" not in target):
        raise CatalogueError(f"{action}: run {target!r} must be automation:, intent:, local: or agent")


def parse_catalogue(data: dict[str, Any], path: Path | None = None) -> Catalogue:
    actions: dict[str, Action] = {}
    for family, table in data.items():
        if not isinstance(table, dict):
            continue
        for verb, raw in table.items():
            if not isinstance(raw, dict):
                continue
            name = f"{family}.{verb}"
            slots = {n: _slot(n, s, name) for n, s in (raw.get("slots") or {}).items()}
            action = Action(
                name=name, say=str(raw.get("say", "")), verbs=[str(v) for v in raw.get("verbs", [])],
                verbs_after=[str(v) for v in raw.get("verbs_after", [])],
                objects=[str(v) for v in raw.get("objects", [])], forms=list(raw.get("forms", [])),
                slots=slots, when_missing={str(k): str(v) for k, v in (raw.get("when_missing") or {}).items()},
                run=str(raw.get("run", "agent")),
                run_by={str(k): {str(a): str(b) for a, b in v.items()} for k, v in (raw.get("run_by") or {}).items()},
                risky=bool(raw.get("risky", False)), aliases=[str(a) for a in raw.get("aliases", [])],
                examples=[str(e) for e in raw.get("examples", [])],
                bare=[str(b) for b in raw.get("bare", [])],
                asks={str(k): str(v) for k, v in (raw.get("asks") or {}).items()})
            _check_run(action.run, name)
            for table_ in action.run_by.values():
                for target in table_.values():
                    _check_run(target, name)
            for form in action.forms:
                text = form.get("form") if isinstance(form, dict) else form
                if not isinstance(text, str):
                    raise CatalogueError(f"{name}: a form must be a string or have a 'form' key")
                for slot_name in re.findall(r"\{(\w+)\}", text):
                    if slot_name not in slots:
                        raise CatalogueError(f"{name}: form {text!r} uses undeclared slot {slot_name}")
            actions[name] = action
    for action in actions.values():
        for target in action.when_missing.values():
            if target not in actions:
                raise CatalogueError(f"{action.name}: when_missing names unknown action {target}")
    return Catalogue(actions, path)


_cache: dict[Path, tuple[float, Catalogue]] = {}


def load(path: Path | None = None) -> Catalogue:
    """The catalogue at `path` (default: commands.toml at the repo root), re-read when it changes."""
    path = Path(path or DEFAULT_PATH)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return Catalogue({}, path)
    cached = _cache.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    with path.open("rb") as f:
        catalogue = parse_catalogue(tomllib.load(f), path)
    _cache[path] = (mtime, catalogue)
    return catalogue
