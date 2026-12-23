"""A key, token or password said or pasted to Nova never leaves this machine.

On 2026-12-05 a brain asked the owner to "paste the integration token here", the owner
typed a Notion token into the panel, and it went to Groq, a cloud model, and into the
work history in plain text. So, before anything typed or heard is shown, stored or
sent anywhere:

- `find` recognises a secret: a known prefix (ntn_, gsk_, nvapi-, ghp_ …) or a long
  random-looking string of letters and digits;
- the transcript, the history and every brain get `scrub`bed text instead;
- Nova offers to keep it in `.env` under the name its service expects (`save_to_env`),
  the one place keys belong (AGENTS.md: keys in .env, never in config.toml).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

REMOVED = "[secret removed]"

# (pattern, the .env name Nova and its tools read, the service, said aloud)
_KNOWN: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\b(?:ntn|secret)_[A-Za-z0-9]{30,}\b"), "NOTION_TOKEN", "Notion"),
    (re.compile(r"\bgsk_[A-Za-z0-9]{30,}\b"), "GROQ_API_KEY", "Groq"),
    (re.compile(r"\bnvapi-[A-Za-z0-9_-]{30,}\b"), "NVIDIA_API_KEY", "NVIDIA"),
    (re.compile(r"\bsk-or-[A-Za-z0-9-]{30,}\b"), "OPENROUTER_API_KEY", "OpenRouter"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b"), "GITHUB_TOKEN", "GitHub"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"), "SLACK_TOKEN", "Slack"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"), "GOOGLE_API_KEY", "Google"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS_ACCESS_KEY_ID", "AWS"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{30,}\b"), "", "an API"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "", "a private"),
]
# Anything else long, unbroken and mixing letters with digits: a key in all likelihood.
_RANDOM = re.compile(r"(?<![\w/.-])(?=[A-Za-z0-9_+/=-]*\d)(?=[A-Za-z0-9_+/=-]*[A-Za-z])[A-Za-z0-9_+/=-]{32,}(?![\w/.-])")
_SAID = re.compile(r"(?i)\b(password|passcode|pin|otp)\s*(?:is|:|=)\s*\S+")


@dataclass
class Found:
    value: str
    env_name: str      # "" when the service is unknown
    service: str


def find(text: str) -> Found | None:
    text = text or ""
    for pattern, env_name, service in _KNOWN:
        match = pattern.search(text)
        if match:
            return Found(match.group(0), env_name, service)
    match = _RANDOM.search(text)
    if match and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", match.group(0)):   # a git hash is not a key
        return Found(match.group(0), "", "")
    match = _SAID.search(text)
    if match:
        return Found(match.group(0), "", "")
    return None


def scrub(text: str) -> str:
    out = text or ""
    for pattern, _name, _service in _KNOWN:
        out = pattern.sub(REMOVED, out)
    out = _RANDOM.sub(lambda m: m.group(0) if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", m.group(0)) else REMOVED, out)
    return _SAID.sub(lambda m: f"{m.group(1)} {REMOVED}", out)


def save_to_env(env_file: Path, name: str, value: str) -> None:
    """Set NAME=value in .env: the line replaced if it is there, appended if not. The file
    stays readable by the owner only."""
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name) or "\n" in value:
        raise ValueError("not a usable name or value")
    lines = env_file.read_text().splitlines() if env_file.exists() else []
    kept = [line for line in lines if not re.match(rf"^\s*(?:export\s+)?{name}\s*=", line)]
    kept.append(f"{name}={value}")
    env_file.write_text("\n".join(kept) + "\n")
    os.chmod(env_file, 0o600)
    os.environ[name] = value


ASK_RULE = ("\n- Never ask the owner to paste or say a password, token or API key, and never repeat one. If a job "
            "needs a key, say which: \"put it in .env as NOTION_TOKEN, then ask me again\". A key someone gives "
            "you anyway reaches you as " + REMOVED + ".")


def asks_for_secret(question: str) -> bool:
    return bool(re.search(r"(?i)\b(?:paste|send|give|share|type|enter|provide|tell)\b.{0,60}"
                          r"\b(?:token|api[ _-]?key|password|secret|credential|passcode)s?\b", question or "")
                or re.search(r"(?i)\b(?:token|api[ _-]?key|password|secret)s?\b.{0,40}\b(?:paste|here)\b", question or ""))


# Files no command and no brain may read or touch, whatever else it does.
SECRET_PATH = re.compile(
    r"(?:^|[/\s'\"=])(?:\.env(?:\.[\w.-]+)?|nova_token|keys\.env|\.git-credentials|credentials(?:\.json)?|"
    r"id_(?:rsa|ed25519|ecdsa|dsa)(?:\.pub)?|\.netrc|\.pgpass|[\w.-]*\.(?:pem|key|p12|pfx|kdbx)|"
    r"\.ssh(?:/|$)|\.gnupg(?:/|$)|secrets?\.(?:json|ya?ml|toml))(?=$|[\s'\";|&)])", re.I)
_SAFE_ENV_EXAMPLE = re.compile(r"\.env\.(?:example|sample|template)\b", re.I)


def mentions_secret(text: str) -> bool:
    """Does this command or path name a file that holds secrets?"""
    cleaned = _SAFE_ENV_EXAMPLE.sub(" ", text)
    return bool(SECRET_PATH.search(cleaned))
