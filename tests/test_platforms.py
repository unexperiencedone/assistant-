"""The split between Windows and Linux (assistant/host.py), and the feature list."""

import ast
import importlib
import os
import pkgutil
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import assistant
from assistant import host, platforms

ROOT = Path(assistant.__file__).parent
REPO = ROOT.parent
BACKENDS = ("windows", "linux")
ALLOWED = {ROOT / "host.py"}
CHECKS = re.compile(r"\bsys\.platform\b|\bos\.name\b|\bplatform\.system\(|\bos\.startfile\b|\bctypes\.windll\b|\bIS_(?:LINUX|WINDOWS)\b")


def shared_files():
    return [p for p in ROOT.rglob("*.py") if p not in ALLOWED] + [REPO / "main.py"]


def public(module) -> set[str]:
    """Functions, classes and constants a module defines itself."""
    names = set()
    for node in ast.parse(Path(module.__file__).read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                names |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
    return {n for n in names if not n.startswith("_")}


class TheSplit(unittest.TestCase):
    def test_only_host_looks_at_the_platform(self):
        for path in shared_files():
            with self.subTest(path.relative_to(REPO)):
                self.assertIsNone(CHECKS.search(path.read_text(encoding="utf-8")))

    def test_shared_code_never_imports_a_system_directly(self):
        for path in shared_files():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                elif isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                for name in names:
                    self.assertNotIn(name.split(".")[0], ("nova_windows", "nova_linux"), f"{path.relative_to(REPO)}:{node.lineno}")

    def test_the_folders_match_and_nothing_of_them_is_left_in_the_shared_ones(self):
        for system in BACKENDS:
            for part in (f"nova_{system}", "automations", "packaging", "tests", "requirements.txt", "README.md", "AGENTS.md",
                         "ladders.toml"):
                self.assertTrue((REPO / system / part).exists(), f"{system}/{part}")
            self.assertFalse(list((ROOT / system).glob("*.py")), f"assistant/{system}")
        both = [{p.name for p in (REPO / s / "automations").glob("*.toml")} for s in BACKENDS]
        shared = {p.name for p in (REPO / "automations").glob("*.toml")}
        self.assertEqual(both[0], both[1])
        self.assertFalse(both[0] & shared)

    def test_nova_starts_from_a_copy_without_the_other_systems_folder(self):
        """What a download is. In a process of its own, so nothing is already imported."""
        other = "windows" if host.NAME == "linux" else "linux"
        code = ("import sys; sys.path.insert(0, '.'); from assistant import host, platforms, app, controller; "
                f"[host.module(m) for m in host.SHARED]; print(host.installed({other!r}), platforms.table()[:20])")
        with tempfile.TemporaryDirectory() as folder:
            for part in ("assistant", host.NAME):
                shutil.copytree(REPO / part, Path(folder, part),
                                ignore=shutil.ignore_patterns("__pycache__", "canvas_dist", "tests"))
            for name in ("config.toml", "commands.toml", "AGENTS.md"):
                shutil.copy(REPO / name, folder)
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            ran = subprocess.run([sys.executable, "-c", code], cwd=folder, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr[-800:])
        self.assertTrue(ran.stdout.startswith("False"), ran.stdout)
        self.assertNotIn(host.NAMES[other], ran.stdout)

    def test_no_shared_text_names_one_systems_commands(self):
        """What a brain is told, and what Nova says, comes from the system's own folder."""
        commands = re.compile(r"xdg-open|gtk-launch|gio trash|playerctl|wpctl|nmcli|apt install|setsid|"
                              r"Get-ChildItem|Start-Process|winget|nova-cli\.exe|GNOME's password")
        for path in shared_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = {id(n.body[0].value) for n in ast.walk(tree)
                    if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
                    and n.body and isinstance(n.body[0], ast.Expr)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    self.assertNotRegex(node.value, commands, f"{path.relative_to(REPO)}:{node.lineno}")

    def test_each_systems_agent_notes_are_its_own(self):
        from assistant.agents import rules

        self.assertEqual(rules.AGENTS_FILE, REPO / host.NAME / "AGENTS.md")
        for system, foreign in (("linux", r"Get-ChildItem|winget"), ("windows", r"xdg-open|gio trash|nmcli|/home/")):
            text = (REPO / system / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIsNotNone(rules._QUICKREF.search(text), system)
            self.assertNotRegex(text, foreign)
        self.assertNotRegex((REPO / "AGENTS.md").read_text(encoding="utf-8"), r"xdg-open|gtk-launch|Get-ChildItem")

    def test_neither_system_imports_the_other(self):
        for system, other in (("windows", "linux"), ("linux", "windows")):
            for path in (REPO / system).rglob("*.py"):
                self.assertNotRegex(path.read_text(encoding="utf-8"), rf"(?:from|import) nova_{other}\b", path.name)

    def test_every_windows_module_can_be_read_on_any_system(self):
        for info in pkgutil.iter_modules([str(REPO / "windows" / "nova_windows")]):
            importlib.import_module(f"nova_windows.{info.name}")

    def test_both_systems_have_everything_the_shared_code_asks_for(self):
        """host.<module>.<name> anywhere in the shared code exists on both, unless only one has the module."""
        used = set()
        for path in shared_files():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
                        and isinstance(node.value.value, ast.Name) and node.value.value.id == "host"
                        and node.value.attr in host.SHARED):
                    used.add((node.value.attr, node.attr))
        self.assertGreater(len(used), 50)
        for system in BACKENDS:
            for module, name in sorted(used):
                with self.subTest(system=system, module=module, name=name):
                    self.assertTrue(hasattr(host.module(module, system), name))

    def test_nothing_named_host_hides_the_module(self):
        """`def port_free(port, host)` calling host.process: Nova wouldn't start, and no other test noticed."""
        for path in shared_files():
            for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    continue
                inside = list(ast.walk(function))
                hidden = any(isinstance(n, ast.arg) and n.arg == "host" for n in inside) or any(
                    isinstance(n, ast.Name) and n.id == "host" and isinstance(n.ctx, ast.Store) for n in inside)
                asks = any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "host"
                           and n.attr in (*host.SHARED, *host.LINUX_ONLY, "has", "NAME", "NAMES") for n in inside)
                self.assertFalse(hidden and asks, f"{path.relative_to(REPO)}:{function.lineno}")

    def test_the_same_calls_take_the_same_arguments(self):
        import inspect

        for module in host.SHARED:
            ours, theirs = host.module(module, "linux"), host.module(module, "windows")
            for name in sorted(public(ours) & public(theirs)):
                one, two = getattr(ours, name), getattr(theirs, name)
                if inspect.isfunction(one) and inspect.isfunction(two):
                    with self.subTest(f"{module}.{name}"):
                        a, b = (list(inspect.signature(f).parameters.values()) for f in (one, two))
                        self.assertEqual([p.name for p, _ in zip(a, b)], [p.name for _, p in zip(a, b)])
                        for extra in (a[len(b):] or b[len(a):]):      # one may take more, if it needn't be given
                            self.assertIsNot(extra.default, inspect.Parameter.empty, extra.name)


class TheFeatureList(unittest.TestCase):
    def test_both_systems_answer_for_every_feature(self):
        named = [key for titles in platforms.TITLES.values() for key in titles]
        self.assertEqual(len(named), len(set(named)))
        for system in BACKENDS:
            features = host.module("features", system).FEATURES
            self.assertEqual(set(features), set(named), system)
            for key, feature in features.items():
                self.assertIn(feature.status, ("yes", "partly", "no"), key)
                self.assertTrue(feature.how, key)

    def test_every_feature_asked_about_exists(self):
        for path in shared_files():
            for key in re.findall(r"host\.has\(\"(\w+)\"\)", path.read_text(encoding="utf-8")):
                self.assertIn(key, host.module("features").FEATURES, path.name)

    def test_a_linux_only_module_is_a_no_on_windows(self):
        for module, feature in host.LINUX_ONLY.items():
            self.assertFalse(host.module("features", "windows").FEATURES[feature].works, module)
            self.assertTrue(host.module("features", "linux").FEATURES[feature].works, module)

    def test_asking_windows_for_a_linux_only_module_says_what_to_check(self):
        with mock.patch.object(host, "NAME", "windows"),                 mock.patch.dict(host.LINUX_ONLY, {"radar": "pointing"}, clear=True),                 self.assertRaisesRegex(AttributeError, "pointing"):
            host.radar

    def test_the_windows_guide_covers_everything_windows_lacks(self):
        guide = (REPO / "windows" / "README.md").read_text(encoding="utf-8")
        linux, windows = (host.module("features", s).FEATURES for s in ("linux", "windows"))
        rank = ("no", "partly", "yes").index
        for key in windows:
            if rank(windows[key].status) < rank(linux[key].status):
                self.assertIn(f"`{key}`", guide)

    def test_the_page_is_the_list(self):
        page = (REPO / "docs" / "platforms.md").read_text(encoding="utf-8")
        self.assertIn(platforms.markdown().strip(), page, "run `nova features --markdown` and paste it into docs/platforms.md")


if __name__ == "__main__":
    unittest.main()
