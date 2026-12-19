"""Every import inside controller_capture's methods resolves.

They are written inside the methods, so nothing noticed that `from ..publish import articles`
reached outside the package until a portfolio article was asked for."""

import ast
import importlib
import unittest
from pathlib import Path

import assistant.controller_capture as module


class LazyImports(unittest.TestCase):
    def test_each_resolves(self) -> None:
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level:
                with self.subTest(line=node.lineno):
                    found = importlib.import_module("." * node.level + (node.module or ""), "assistant")
                    for name in node.names:
                        self.assertTrue(hasattr(found, name.name) or importlib.import_module(f"{found.__name__}.{name.name}"))


if __name__ == "__main__":
    unittest.main()
