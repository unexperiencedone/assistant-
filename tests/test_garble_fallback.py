"""A broken server's noise is caught by code, and the request moves to a model that works.

On the day this was written for, NVIDIA's 550B model returned gibberish while
Lightning and Mistral on the same endpoint were fine: so the fallback is per model,
and a model that broke sits out for a while instead of being tried first every time.
"""

from __future__ import annotations

import io
import json
import os
import threading
import time
import unittest
import urllib.error
from unittest import mock

from assistant.agents import chat_api
from assistant.agents.chat_api import ChatApiError, GroqAgent, NvidiaAgent
from assistant.agents.garble import garbled
from assistant.agents.tools import ToolContext
from assistant.config import GroqAgentSettings, NvidiaAgentSettings

ULTRA = "nvidia/nemotron-3-ultra-550b-a55b"
LIGHTNING = "nvidia/nemotron-3.5-lightning-30b-a3b"


def text(content: str) -> dict:
    return {"role": "assistant", "content": content}


def call(name: str, arguments: str) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "function": {"name": name, "arguments": arguments}}]}


def refused(code: int, detail: str) -> urllib.error.HTTPError:
    """A refusal the way NVIDIA's gateway words it."""
    return urllib.error.HTTPError("https://x", code, "no", None, io.BytesIO(json.dumps({"status": code, "detail": detail}).encode()))


class Detector(unittest.TestCase):
    def test_noise_is_caught(self) -> None:
        cases = {
            "loop": text("the the the the the the the the the the"),
            "phrase loop": text("I will open it now. " * 6),
            "template": text("Sure<|im_end|><|im_start|>assistant"),
            "broken chars": text("Opened ��� the page"),
            "scripts": text("ขอบคุณ Привет 你好世界 ありがとう שלום مرحبا ขอบคุณ Привет 你好世界 ありがとう שלום مرحبا"),
            "no spaces": text("a" * 120),
            "empty": text(""),
            "bad json": call("web_search", '{"query": "python'),
            "bad name": call("web_search<|tool|>", "{}"),
            "unknown tool": call("hack_the_planet", "{}"),
            "call as text": text('{"name": "web_search", "arguments": {"query": "x"}}'),
            "noise in arguments": call("web_search", json.dumps({"query": "zz zz zz zz zz zz zz zz zz zz"})),
        }
        for name, message in cases.items():
            with self.subTest(name):
                self.assertTrue(garbled(message, {"web_search"}), name)

    def test_real_answers_pass(self) -> None:
        cases = {
            "plain": text("Opened BBC News in Chrome with the latest headlines."),
            "hindi": text("हाँ, मैंने क्रोम में बीबीसी न्यूज़ खोल दिया है। और कुछ चाहिए?"),
            "a url": text("It's at https://example.com/" + "a" * 120),
            "a path": text("Saved at /home/aakshant-kumar/Documents/Reports/" + "b" * 100 + ".html"),
            "numbers table": text("| Q1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |"),
            "yes no table": text("| a | yes | no | yes | no | yes | no | yes | no |"),
            "emoji": text("Done ✅ — enjoy the music 🎵"),
            "good call": call("web_search", '{"query": "latest python release"}'),
            "a report": call("write_report", json.dumps({"title": "Zen 6", "markdown": "# Zen 6\n\n" + "Venice has 16 channels [1]. " * 3})),
        }
        for name, message in cases.items():
            with self.subTest(name):
                self.assertEqual(garbled(message, {"web_search", "write_report"}), "", name)


class Chain(unittest.TestCase):
    def setUp(self) -> None:
        if not os.environ.get("NVIDIA_API_KEY"):   # set-but-empty counts as unset
            os.environ["NVIDIA_API_KEY"] = "stub"
        chat_api._DEGRADED.clear()
        self.sent: list[str] = []

    def brain(self, answers: dict[str, dict]) -> NvidiaAgent:
        made = NvidiaAgent(NvidiaAgentSettings(), workspace=None, continue_session=False, assistant_name="Nova")
        made.context = ToolContext()

        def post(data, cancel):
            model = json.loads(data)["model"]
            self.sent.append(model)
            return {"choices": [{"message": answers[model], "finish_reason": "stop"}]}

        made._post_pooled = post
        return made

    def test_garbled_ultra_goes_to_lightning(self) -> None:
        brain = self.brain({ULTRA: text("and and and and and and and and and and"), LIGHTNING: text("Opened it.")})
        self.assertEqual(brain._chat([{"role": "user", "content": "open it"}], with_tools=False)["content"], "Opened it.")
        self.assertEqual(self.sent, [ULTRA, LIGHTNING])
        self.assertEqual(brain._usage["model_used"], LIGHTNING)

    def test_a_broken_model_sits_out(self) -> None:
        brain = self.brain({ULTRA: text("<|im_start|><|im_start|>"), LIGHTNING: text("Fine.")})
        brain._chat([{"role": "user", "content": "a"}], with_tools=False)
        brain._chat([{"role": "user", "content": "b"}], with_tools=False)
        self.assertEqual(self.sent, [ULTRA, LIGHTNING, LIGHTNING])     # not Ultra first again

    def test_it_comes_back_after_the_break(self) -> None:
        brain = self.brain({ULTRA: text("Back to normal."), LIGHTNING: text("Fine.")})
        chat_api._DEGRADED[ULTRA] = time.time() - 1                     # its ten minutes are up
        brain._chat([{"role": "user", "content": "a"}], with_tools=False)
        self.assertEqual(self.sent, [ULTRA])

    def test_all_garbled_raises_so_groq_takes_the_turn(self) -> None:
        noise = text("zz zz zz zz zz zz zz zz zz zz zz zz")
        brain = self.brain({ULTRA: noise, LIGHTNING: noise})
        with self.assertRaises(ChatApiError) as raised:
            brain._chat([{"role": "user", "content": "a"}], with_tools=False)
        self.assertTrue(raised.exception.garbled)

        groq = GroqAgent(GroqAgentSettings(), workspace=None, continue_session=False, assistant_name="Nova")
        groq.context = brain.context
        groq._chat = lambda *a, **k: text("Groq answered.")
        brain.fallback_agent = groq
        with mock.patch.object(GroqAgent, "spawn", lambda self: self), \
                mock.patch.dict(os.environ, {"GROQ_API_KEY": "stub"}):
            result = brain.run("open it", lambda e: None, threading.Event())
        self.assertEqual(result.summary, "Groq answered.")

    def test_a_model_out_of_service_goes_to_the_next(self) -> None:
        """NVIDIA answered 400 "DEGRADED function cannot be invoked" for Ultra all evening
        (2026-12-19) while Lightning on the same key was fine; every turn went to Groq."""
        brain = self.brain({LIGHTNING: text("Here.")})
        answer = brain._post_pooled

        def post(data, cancel):
            if json.loads(data)["model"] != ULTRA:
                return answer(data, cancel)
            self.sent.append(ULTRA)
            raise brain._http_error(refused(400, "Function id 'x': DEGRADED function cannot be invoked"))

        brain._post_pooled = post
        for _ in range(2):
            self.assertEqual(brain._chat([{"role": "user", "content": "a"}], with_tools=False)["content"], "Here.")
        self.assertEqual(self.sent, [ULTRA, LIGHTNING, LIGHTNING])

    def test_our_own_bad_request_is_not_the_models_fault(self) -> None:
        brain = self.brain({})
        self.assertTrue(brain._http_error(refused(410, "reached its end of life")).model_down)
        for code, why in ((400, "messages: field required"), (401, ""), (429, "slow down")):
            self.assertFalse(brain._http_error(refused(code, why)).model_down, code)

    def test_a_brain_without_fallbacks_is_unchanged(self) -> None:
        """Groq has no fallback models: its replies are passed on as before."""
        groq = GroqAgent(GroqAgentSettings(), workspace=None, continue_session=False, assistant_name="Nova")
        groq.context = ToolContext()
        groq._post_pooled = lambda data, cancel: {"choices": [{"message": text("the the the the the the the the the")}]}
        self.assertIn("the the", groq._chat([{"role": "user", "content": "a"}], with_tools=False)["content"])


if __name__ == "__main__":
    unittest.main()
