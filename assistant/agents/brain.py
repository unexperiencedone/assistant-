"""One of Nova's online models as a plain "messages in, message out" brain, with the tools the
caller gives it instead of its own. The proactive worker and the terminal driver run on it."""

from __future__ import annotations

import threading
from typing import Any, Protocol


class Brain(Protocol):
    label: str

    def chat(self, messages: list[dict[str, Any]], tools: list[dict]) -> dict[str, Any]: ...


class ChatBrain:
    """One of Nova's online brains, driven with the caller's tools instead of its own."""

    def __init__(self, name: str, settings: Any = None) -> None:
        from .chat_api import GroqAgent, NvidiaAgent, OpenRouterAgent
        from ..config import load_settings

        kinds = {"groq": GroqAgent, "nvidia": NvidiaAgent, "openrouter": OpenRouterAgent}
        if name not in kinds:
            raise ValueError(f"unknown brain {name!r}; one of: {', '.join(kinds)}")
        settings = settings or load_settings()
        self.agent = kinds[name](getattr(settings.agents, name), workspace=None, continue_session=False,
                                 assistant_name=settings.assistant.name)
        self.label = self.agent.label
        if not self.agent.api_key:
            raise RuntimeError(f"No {self.label} key: set {self.agent.settings.api_key_env} in .env")
        self.cancel = threading.Event()

    def chat(self, messages: list[dict[str, Any]], tools: list[dict]) -> dict[str, Any]:
        self.agent._offered = tools
        message = self.agent._chat(messages, self.cancel, with_tools=bool(tools))
        return self.agent._clean(message)
