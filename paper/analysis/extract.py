"""Every number in the paper, computed from Nova's own logs.

Run from the repository root with Nova's virtualenv:

    .venv/bin/python paper/analysis/extract.py

It writes paper/generated/numbers.tex (one LaTeX macro per number) and the plot tables
paper/generated/*.dat, then prints a summary. The paper never types a measured number by
hand, so re-running this after more use updates the paper.

Only aggregates leave this script: no request text, no names, nothing a reader could tie
to a person. Request text is read for one purpose only, to tell Nova's own background jobs
(the hourly mail check, the nightly journal, self-teaching and self-repair turns) from
requests the owner made; the prefixes that decide it are listed in BACKGROUND below.

Definitions (Section 5 of the paper):

  window      the 30 days in which the usage ledger recorded every turn live
              (usage.db meta `live_since`, to the last recorded turn). Before it, the
              ledger holds a 14-day backfill from session logs that cannot be linked.
  answer      one row: a scripted answer, or one agent turn.
  request     one thing asked. A free-model turn that handed the job to Claude or
              Antigravity is ONE request with two answers; the handoff row carries the
              same timestamp as the free-model row it came from, which is how they are
              linked (within +/- 2 s).
  paid        a turn on a subscription agent (Claude Code, Antigravity). Free: the
              scripted tiers and the free hosted models (Groq, OpenRouter).
"""

from __future__ import annotations

import bisect
import collections
import datetime as dt
import json
import re
import sqlite3
import statistics
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "paper" / "generated"
DATA = ROOT / "data"
sys.path.insert(0, str(ROOT))

BACKGROUND = ("go through my gmail", "go through gmail",   # the hourly standing goal
              "learning:", "fixing:",                     # promotion and self-repair turns
              "this is your own record",                  # the nightly journal
              "today's facts",                            # the morning greeting's facts
              "you are ghostwriting")                     # drafting posts for publishing
SCRIPTED = ("intent", "automation", "local", "loose", "loose-ask", "classifier")
PAID = ("claude", "antigravity")
LINK_SECONDS = 2


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def is_background(text: str | None) -> bool:
    return (text or "").strip().lower().startswith(BACKGROUND)


def q(values: list[float], p: float) -> float:
    """Quantile by linear interpolation (p in 0..1)."""
    if not values:
        return float("nan")
    v = sorted(values)
    k = (len(v) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def pct(a: float, b: float) -> float:
    return 100.0 * a / b if b else float("nan")


# -- the ledger ----------------------------------------------------------------------------
usage = ro(DATA / "usage.db")
meta = dict(usage.execute("select k, v from meta").fetchall())
START = float(meta["live_since"])
COLS = ("ts", "backend", "model", "task_type", "request", "ok", "seconds", "input", "output",
        "cache_read", "cache_write", "thinking", "cost_usd", "rounds", "delegated", "escalated", "source")


def turns(since: float = 0.0) -> list[dict]:
    rows = usage.execute(f"select {', '.join(COLS)} from turns where ts >= ? order by ts", (since,)).fetchall()
    return [dict(zip(COLS, r)) for r in rows]


ALL = turns()
WIN = turns(START)
END = max(t["ts"] for t in WIN)
scripted_rows = usage.execute("select ts, route, count from free where ts >= ?", (START,)).fetchall()

# -- requests: link every handoff to the free-model turn it came from ---------------------
free_rows = [t for t in WIN if t["backend"] not in PAID]
paid_rows = [t for t in WIN if t["backend"] in PAID]
by_second = collections.defaultdict(list)
for t in free_rows:
    by_second[round(t["ts"])].append(t)
children: dict[int, list[dict]] = collections.defaultdict(list)
orphans: list[dict] = []
for p in paid_rows:
    if not p["delegated"]:
        continue
    # Exact second first, then outward: the earliest neighbour could be the request before.
    offsets = sorted(range(-LINK_SECONDS, LINK_SECONDS + 1), key=lambda d: (abs(d), d))
    parent = next((f for d in offsets for f in by_second.get(round(p["ts"]) + d, [])), None)
    if parent is None:
        orphans.append(p)
    else:
        children[id(parent)].append(p)

requests = []   # one dict per request: who, class, paid cost, seconds, week
for ts, route, count in scripted_rows:
    for _ in range(int(count or 1)):
        requests.append({"ts": ts, "who": "user", "cls": "scripted", "route": route, "cost": 0.0, "seconds": None,
                         "backend": ""})
for f in free_rows:
    kids = children.get(id(f), [])
    requests.append({"ts": f["ts"], "who": "background" if is_background(f["request"]) else "user",
                     "cls": "handoff" if kids else "free", "route": "", "cost": sum(k["cost_usd"] for k in kids),
                     "seconds": f["seconds"], "backend": kids[0]["backend"] if kids else f["backend"],
                     "ok": bool(f["ok"]) and all(k["ok"] for k in kids), "kids": kids})
for p in paid_rows:
    if p["delegated"] and p not in orphans:
        continue
    requests.append({"ts": p["ts"], "who": "background" if is_background(p["request"]) else "user",
                     "cls": "paid", "route": "", "cost": p["cost_usd"], "seconds": p["seconds"],
                     "backend": p["backend"], "ok": bool(p["ok"]), "kids": [p]})

user = [r for r in requests if r["who"] == "user"]
background = [r for r in requests if r["who"] == "background"]
cls = collections.Counter(r["cls"] for r in user)
n_user = len(user)
no_paid = cls["scripted"] + cls["free"]

# The same window counted the ledger report's way: answers, not requests.
answers = sum(int(c or 1) for _, _, c in scripted_rows) + len(WIN)
answers_free = sum(int(c or 1) for _, _, c in scripted_rows) + len(free_rows)

# -- money and tokens ----------------------------------------------------------------------
claude_win = [t for t in WIN if t["backend"] == "claude"]
claude_all = [t for t in ALL if t["backend"] == "claude"]
priced = [t["cost_usd"] for t in claude_win if t["ok"] and t["cost_usd"] > 0]
med_cost, p25_cost = statistics.median(priced), q(priced, 0.25)
user_cost = sum(r["cost"] for r in user)
bg_cost = sum(r["cost"] for r in background)


def cache_share(rows: list[dict]) -> float:
    fresh = sum(t["input"] for t in rows)
    read = sum(t["cache_read"] for t in rows)
    write = sum(t["cache_write"] for t in rows)
    return pct(read, fresh + read + write)


def tokens(t: dict) -> int:
    return t["input"] + t["output"] + t["cache_read"] + t["cache_write"]


# The hourly standing goal: runs that went to a free model first, and runs straight to Claude.
goal_runs = 0
goal_cost = 0.0
for f in free_rows:
    if (f["request"] or "").lower().startswith(("go through my gmail", "go through gmail")):
        goal_runs += 1
        goal_cost += sum(k["cost_usd"] for k in children.get(id(f), []))
for p in orphans:
    if (p["request"] or "").lower().startswith(("go through my gmail", "go through gmail")):
        goal_runs += 1
        goal_cost += p["cost_usd"]

failed_win = [t for t in WIN if not t["ok"]]
failed_all = [t for t in ALL if not t["ok"]]

# -- latency -------------------------------------------------------------------------------
lat_free = [r["seconds"] for r in user if r["cls"] == "free" and r["seconds"] is not None]
lat_hand = [r["seconds"] for r in user if r["cls"] == "handoff" and r["seconds"] is not None]
lat_paid = [r["seconds"] for r in user if r["cls"] == "paid" and r["seconds"] is not None]


def bench() -> tuple[float, float]:
    """Median microseconds for the two scripted routing decisions, on this machine."""
    from assistant import matching
    from assistant.intents import EXAMPLES, match_intent

    phrases = [re.sub(r"\{[^}]+\}", "something", p) for _, p in EXAMPLES][:200]
    corpus = [("intent", n, p) for n, p in EXAMPLES]
    regex, loose = [], []
    for phrase in phrases * 3:
        t0 = time.perf_counter(); match_intent(phrase); regex.append((time.perf_counter() - t0) * 1e6)
        t0 = time.perf_counter(); matching.best_guess(phrase, corpus); loose.append((time.perf_counter() - t0) * 1e6)
    return statistics.median(regex), statistics.median(loose)


us_regex, us_loose = bench()

# -- weeks -----------------------------------------------------------------------------------
weeks = collections.OrderedDict()
for r in sorted(user, key=lambda r: r["ts"]):
    d = dt.date.fromtimestamp(r["ts"])
    y, w, _ = d.isocalendar()
    key = f"W{w:02d}"
    row = weeks.setdefault(key, {"from": d, "to": d, **{c: 0 for c in ("scripted", "free", "handoff", "paid")}})
    row["to"] = d
    row[r["cls"]] += 1
active_days = len({dt.date.fromtimestamp(r["ts"]) for r in user})

# -- the promotion loop ------------------------------------------------------------------------
freq = json.loads((DATA / "task_frequency.json").read_text(encoding="utf-8"))
counts = collections.Counter(int(v.get("count", 0)) for v in freq.values())
promoted = {k: v for k, v in freq.items() if v.get("promoted")}
live_automations = sorted(p.stem for p in (ROOT / "automations").glob("*.toml"))
pending_automations = sorted(p.stem for p in (ROOT / "automations" / "pending").glob("*.toml"))
history = ro(DATA / "history.db")


def jload(s: str | None) -> dict:
    try:
        return json.loads(s or "{}")
    except ValueError:
        return {}


macro_runs = collections.Counter()
route_requests = collections.Counter()
for (data,) in history.execute("select data from events where kind='request'"):
    j = jload(data)
    if j.get("route") == "macro":
        macro_runs[j.get("name", "")] += 1
    elif j.get("route") in SCRIPTED:
        route_requests[j.get("route")] += 1
fallbacks = history.execute("select count(*) from events where kind='log' and text like '%failed; letting % finish it%'").fetchone()[0]
repairs = history.execute("select count(*) from events where kind='request' and lower(text) like 'fixing:%'").fetchone()[0]
lessons = history.execute("select count(*) from events where kind='request' and lower(text) like 'learning:%'").fetchone()[0]
hist_from = history.execute("select min(ts) from events").fetchone()[0]

# The error log, sorted into kinds by its own wording (nothing of the text is written out).
ERROR_KINDS = (("ErrSession", r"session limit"), ("ErrRate", r"rate limit"), ("ErrProtocol", r"error 400|tool choice"),
               ("ErrDrift", r"stopped at step"), ("ErrPermission", r"needed permission|blocked"))
errors = collections.Counter()
for (text,) in history.execute("select text from events where kind='error'"):
    kind = next((k for k, pattern in ERROR_KINDS if re.search(pattern, text or "", re.I)), "ErrOther")
    errors[kind] += 1
drift_kinds = collections.Counter()
for (text,) in history.execute("select text from events where kind='error' and text like '%stopped at step%'"):
    t = (text or "").lower()
    drift_kinds["window" if "no window" in t else "control" if ("no control" in t or "nothing in" in t)
                else "browser" if "could be found" in t else "timeout" if "timeout" in t else "other"] += 1

# -- the browser extension -----------------------------------------------------------------------
browser = usage.execute("select method, count(*), sum(sent), sum(page) from browser group by method order by count(*) desc").fetchall()
b_calls = sum(r[1] for r in browser)
# The table stores characters; the ledger converts to tokens at four characters each.
b_sent = sum(r[2] for r in browser) / 4
b_page = sum(r[3] for r in browser) / 4

# -- the code --------------------------------------------------------------------------------------


def lines(paths) -> int:
    return sum(len(p.read_text(encoding="utf-8", errors="replace").splitlines()) for p in paths)


py = sorted((ROOT / "assistant").rglob("*.py"))
linux = sorted((ROOT / "assistant" / "linux").glob("*.py"))
canvas = [p for p in (ROOT / "canvas" / "src").rglob("*") if p.suffix in (".js", ".jsx", ".css")]
n_tests = unittest.TestLoader().discover(str(ROOT / "tests")).countTestCases()

# -- write ----------------------------------------------------------------------------------------
OUT.mkdir(parents=True, exist_ok=True)
macros: list[tuple[str, str]] = []


def m(name: str, value) -> None:
    if isinstance(value, float):
        raise TypeError(f"{name}: format floats explicitly")
    macros.append((name, str(value)))


def n(v: int) -> str:
    return f"{v:,}"


def date(d: float) -> str:
    x = dt.date.fromtimestamp(d)
    return f"{x.day} {x.strftime('%B %Y')}"


m("WinStart", date(START)); m("WinEnd", date(END)); m("WinDays", round((END - START) / 86400))
m("ActiveDays", active_days); m("HistFrom", date(hist_from))
m("NUser", n(n_user)); m("NScripted", cls["scripted"]); m("NFree", cls["free"]); m("NHandoff", cls["handoff"])
m("NPaidDirect", cls["paid"]); m("NNoPaid", no_paid)
m("PctNoPaid", f"{pct(no_paid, n_user):.0f}"); m("PctScripted", f"{pct(cls['scripted'], n_user):.0f}")
m("PctFree", f"{pct(cls['free'], n_user):.0f}"); m("PctHandoff", f"{pct(cls['handoff'], n_user):.0f}")
m("PctPaidDirect", f"{pct(cls['paid'], n_user):.1f}"); m("PctReachedPaid", f"{pct(cls['handoff'] + cls['paid'], n_user):.0f}")
by_route = collections.Counter(r["route"] for r in user if r["cls"] == "scripted")
for route, macro in (("intent", "NIntent"), ("automation", "NAutomation"), ("local", "NLocal"), ("loose", "NLoose"),
                     ("loose-ask", "NLooseAsk"), ("classifier", "NClassifier")):
    m(macro, by_route[route])
tiers = {"One": by_route["intent"] + by_route["local"], "Two": by_route["automation"],
         "Three": by_route["loose"] + by_route["loose-ask"], "Four": by_route["classifier"],
         "Five": cls["free"], "Six": cls["handoff"] + cls["paid"]}
for word, count in tiers.items():
    m(f"Tier{word}N", count); m(f"Tier{word}Pct", f"{pct(count, n_user):.0f}")
hand_claude = sum(1 for r in user if r["cls"] == "handoff" and r["backend"] == "claude")
m("NHandoffClaude", hand_claude); m("NHandoffAgy", cls["handoff"] - hand_claude)
m("NBackground", len(background)); m("NBgPaid", sum(1 for r in background if r["cls"] in ("handoff", "paid")))
bg_cls = collections.Counter(r["cls"] for r in background)
m("NBgFree", bg_cls["free"]); m("NBgHandoff", bg_cls["handoff"]); m("NBgPaidDirect", bg_cls["paid"])
m("PctBgNoPaid", f"{pct(bg_cls['free'], len(background)):.0f}")
week_rows = list(weeks.values())
for word, r in zip(("One", "Two", "Three", "Four", "Five", "Six"), week_rows):
    total = r["scripted"] + r["free"] + r["handoff"] + r["paid"]
    m(f"Week{word}Pct", f"{pct(r['scripted'] + r['free'], total):.0f}"); m(f"Week{word}N", total)
week_totals = [r["scripted"] + r["free"] + r["handoff"] + r["paid"] for r in week_rows]
m("WeekRatio", round(max(week_totals) / min(week_totals)))
everyone = n_user + len(background)
m("NEveryone", everyone); m("PctNoPaidEveryone", f"{pct(no_paid + bg_cls['free'], everyone):.0f}")
m("NClaudeDelegatedWin", sum(1 for t in claude_win if t["delegated"]))
m("PctClaudeDelegatedWin", f"{pct(sum(1 for t in claude_win if t['delegated']), len(claude_win)):.0f}")
m("PctGoalCost", f"{pct(goal_cost, sum(t['cost_usd'] for t in claude_win)):.0f}")
m("CostRatioMed", f"{(user_cost + no_paid * med_cost) / user_cost:.1f}")
m("CostRatioFloor", f"{(user_cost + no_paid * p25_cost) / user_cost:.1f}")
m("NAnswers", answers); m("PctAnswersFree", f"{pct(answers_free, answers):.0f}")
m("NAllAnswers", sum(int(c or 1) for (c,) in usage.execute("select count from free")) + len(ALL))
m("NLinked", len(children)); m("NOrphans", len(orphans)); m("NDelegatedRows", sum(1 for p in paid_rows if p["delegated"]))
m("NLinkedChildren", sum(len(v) for v in children.values()))
for backend, word in (("claude", "Claude"), ("antigravity", "Agy"), ("groq", "Groq")):
    rows = [t for t in WIN if t["backend"] == backend]
    ok_rows = [t for t in rows if t["ok"]]
    m(f"NFailed{word}Win", sum(1 for t in rows if not t["ok"]))
    m(f"MedSec{word}", f"{statistics.median(t['seconds'] for t in ok_rows):.0f}")
    m(f"MedTokens{word}", n(round(statistics.median(tokens(t) for t in ok_rows if tokens(t)))))
quick = [t for t in failed_win if (t["seconds"] or 0) <= 10 and not t["output"]]
m("NFailedQuick", len(quick))
for kind, _ in ERROR_KINDS + (("ErrOther", ""),):
    m(kind, errors[kind])
m("NErrors", sum(errors.values()))
for kind in ("window", "control", "browser", "timeout", "other"):
    m(f"Drift{kind.title()}", drift_kinds[kind])

m("CostWin", f"{sum(t['cost_usd'] for t in claude_win):.2f}"); m("CostAll", f"{sum(t['cost_usd'] for t in claude_all):.2f}")
m("CostUser", f"{user_cost:.2f}"); m("CostBg", f"{bg_cost:.2f}")
m("PctCostBg", f"{pct(bg_cost, user_cost + bg_cost):.0f}")
m("GoalRuns", goal_runs); m("GoalCost", f"{goal_cost:.2f}")
m("NClaudeWin", len(claude_win)); m("NClaudeAll", len(claude_all))
m("MedCost", f"{med_cost:.3f}"); m("PtfCost", f"{p25_cost:.3f}"); m("PninetyCost", f"{q(priced, 0.9):.2f}")
m("MaxCost", f"{max(priced):.2f}")
m("MedClaudeTokens", n(round(statistics.median(tokens(t) for t in claude_win))))
m("CacheWin", f"{cache_share(claude_win):.1f}"); m("CacheAll", f"{cache_share(claude_all):.1f}")
m("CostPerUserRequest", f"{user_cost / n_user:.3f}")
m("CounterfactualMed", f"{no_paid * med_cost:.2f}"); m("CounterfactualFloor", f"{no_paid * p25_cost:.2f}")
groq_win = [t for t in WIN if t["backend"] == "groq"]
m("NGroqWin", len(groq_win)); m("MedGroqTokens", n(round(statistics.median(tokens(t) for t in groq_win if tokens(t)))))
agy_win = [t for t in WIN if t["backend"] == "antigravity"]
m("NAgyWin", len(agy_win)); m("AgyTokensM", f"{sum(tokens(t) for t in agy_win) / 1e6:.1f}")
m("ClaudeTokensWinM", f"{sum(tokens(t) for t in claude_win) / 1e6:.1f}")
m("GroqTokensWinK", f"{sum(tokens(t) for t in groq_win) / 1e3:.0f}")
m("NFailedWin", len(failed_win)); m("CostFailedWin", f"{sum(t['cost_usd'] for t in failed_win):.2f}")
m("NFailedAll", len(failed_all)); m("CostFailedAll", f"{sum(t['cost_usd'] for t in failed_all):.2f}")
m("PctClaudeFailedWin", f"{pct(sum(1 for t in claude_win if not t['ok']), len(claude_win)):.0f}")

m("LatFreeMed", f"{statistics.median(lat_free):.0f}"); m("LatFreeQ", f"{q(lat_free, 0.25):.0f}--{q(lat_free, 0.75):.0f}")
m("LatFreeNinety", f"{q(lat_free, 0.9):.0f}")
m("LatHandMed", f"{statistics.median(lat_hand):.0f}"); m("LatHandQ", f"{q(lat_hand, 0.25):.0f}--{q(lat_hand, 0.75):.0f}")
m("LatHandNinety", f"{q(lat_hand, 0.9):.0f}")
m("LatPaidMed", f"{statistics.median(lat_paid):.0f}" if lat_paid else "--")
m("UsRegex", f"{us_regex:.0f}"); m("UsLoose", f"{us_loose:.0f}")

m("NTaskTypes", len(freq)); m("NTaskOnce", counts[1]); m("NTaskTwice", counts[2]); m("NTaskThrice", counts[3])
m("NPromoted", len(promoted)); m("NLiveAutomations", len(live_automations)); m("NPendingAutomations", len(pending_automations))
m("NMacroRuns", sum(macro_runs.values())); m("NFallbacks", fallbacks); m("NRepairs", repairs); m("NLessons", lessons)
m("PctFallbacks", f"{pct(fallbacks, sum(macro_runs.values())):.0f}")
scripted_history = sum(route_requests.values())
m("NScriptedHistory", scripted_history)
m("PctMacroInflation", f"{pct(sum(macro_runs.values()), scripted_history):.0f}")
m("BrowserCalls", b_calls); m("BrowserSentK", f"{b_sent / 1e3:.1f}"); m("BrowserPageK", f"{b_page / 1e3:.1f}")
m("PctBrowserSaved", f"{pct(b_page - b_sent, b_page):.0f}")

m("PyModules", len(py)); m("PyLines", n(lines(py))); m("LinuxModules", len(linux)); m("LinuxLines", n(lines(linux)))
m("ShellExtLines", n(lines([ROOT / "gnome-shell" / "nova-shell@kaiketsu.tech" / "extension.js"])))
m("ChromeExtLines", n(lines((ROOT / "extension").glob("*.js")))); m("CanvasFiles", len(canvas)); m("CanvasLines", n(lines(canvas)))
m("NTests", n(n_tests)); m("NTestFiles", len(list((ROOT / "tests").glob("test_*.py"))))

(OUT / "numbers.tex").write_text(
    "% Generated by paper/analysis/extract.py -- do not edit by hand.\n"
    + "".join(f"\\newcommand{{\\nv{name}}}{{{value}\\xspace}}\n" for name, value in macros), encoding="utf-8")

def label(value: float, at_least: float = 5.0) -> str:
    return f"{{{value:.0f}\\%}}" if value >= at_least else "{}"


with open(OUT / "routes_stack.dat", "w", encoding="utf-8") as fh:
    fh.write("idx pop scripted free handoff paid ls lf lh lp\n")
    for i, (name, counter, total) in enumerate((("{Background jobs}", bg_cls, len(background)),
                                                 ("{Owner's requests}", cls, n_user))):
        shares = [pct(counter[c], total) for c in ("scripted", "free", "handoff", "paid")]
        fh.write(f"{i} {name} " + " ".join(f"{v:.1f}" for v in shares) + " "
                 + " ".join(label(v) for v in shares) + "\n")

with open(OUT / "routes.dat", "w", encoding="utf-8") as fh:
    fh.write("idx label user background userpct bgpct\n")
    for i, (c, label) in enumerate((("scripted", "{Scripted (no model)}"), ("free", "{Free model only}"),
                                    ("handoff", "{Free model, then paid agent}"), ("paid", "{Paid agent directly}"))):
        fh.write(f"{i} {label} {cls[c]} {bg_cls[c]} {pct(cls[c], n_user):.1f} {pct(bg_cls[c], len(background)):.1f}\n")

with open(OUT / "weekly.dat", "w", encoding="utf-8") as fh:
    # The label goes on the topmost segment that has any height, so a week with no
    # direct paid requests still shows its share over the bar.
    fh.write("idx week tick n scripted free handoff paid pctnopaid top ts tf th tp\n")
    for i, (wk, r) in enumerate(weeks.items()):
        total = r["scripted"] + r["free"] + r["handoff"] + r["paid"]
        monday = r["from"] - dt.timedelta(days=r["from"].weekday())
        tick = f"{{{monday.day} {monday.strftime('%b')}\\\\$n={total}$}}"
        share = pct(r["scripted"] + r["free"], total)
        order = ("scripted", "free", "handoff", "paid")
        top_series = max((k for k in order if r[k] > 0), key=order.index)
        tops = " ".join(f"{{{share:.0f}\\%}}" if k == top_series else "{}" for k in order)
        fh.write(f"{i} {wk} {tick} {total} {r['scripted']} {r['free']} {r['handoff']} {r['paid']} "
                 f"{share:.1f} {{{share:.0f}\\%}} {tops}\n")

with open(OUT / "costhist.dat", "w", encoding="utf-8") as fh:
    edges = [0, 0.05, 0.10, 0.20, 0.40, 0.80, 10]
    labels = ["<0.05", "0.05--0.10", "0.10--0.20", "0.20--0.40", "0.40--0.80", ">0.80"]
    fh.write("idx label user background\n")
    user_kids = [k["cost_usd"] for r in user for k in r.get("kids", []) if k["backend"] == "claude" and k["cost_usd"] > 0]
    bg_kids = [k["cost_usd"] for r in background for k in r.get("kids", []) if k["backend"] == "claude" and k["cost_usd"] > 0]
    for i, (lo, hi) in enumerate(zip(edges, edges[1:])):
        fh.write(f"{i} {{{labels[i]}}} {sum(lo <= c < hi for c in user_kids)} {sum(lo <= c < hi for c in bg_kids)}\n")

with open(OUT / "browser.dat", "w", encoding="utf-8") as fh:
    fh.write("idx method calls sent page saved lab\n")
    for i, (method, calls, sent, page) in enumerate(r for r in browser if r[1] >= 5):
        fh.write(f"{i} {{{method} ({calls})}} {calls} {sent / 4e3:.2f} {page / 4e3:.2f} {pct(page - sent, page):.0f} "
                 f"{{$-${pct(page - sent, page):.0f}\\%}}\n")

with open(OUT / "tasks.dat", "w", encoding="utf-8") as fh:
    fh.write("seen types promoted\n")
    for k in sorted(counts):
        fh.write(f"{k} {counts[k]} {sum(1 for v in freq.values() if int(v.get('count', 0)) == k and v.get('promoted'))}\n")

promo_rows = []
for name, v in sorted(promoted.items(), key=lambda kv: (-int(kv[1].get("count", 0)), kv[0])):
    promo_rows.append((name, int(v.get("count", 0)), name in live_automations))
(OUT / "promoted.json").write_text(json.dumps(promo_rows, indent=1), encoding="utf-8")

print(f"window {date(START)} -> {date(END)}; {n_user} user requests, {len(background)} background")
print(f"  scripted {cls['scripted']}  free {cls['free']}  handoff {cls['handoff']} (claude {hand_claude})  paid {cls['paid']}")
print(f"  no paid model: {pct(no_paid, n_user):.1f}% (answers-level: {pct(answers_free, answers):.1f}% of {answers})")
print(f"  claude ${sum(t['cost_usd'] for t in claude_win):.2f} in window: user ${user_cost:.2f}, background ${bg_cost:.2f}; goal runs {goal_runs} ${goal_cost:.2f}")
print(f"  median claude turn ${med_cost:.3f}, p25 ${p25_cost:.3f}; cache {cache_share(claude_win):.1f}%")
print(f"  latency free {statistics.median(lat_free):.0f}s, handoff {statistics.median(lat_hand):.0f}s; regex {us_regex:.0f}us, loose {us_loose:.0f}us")
print(f"  weeks: " + ", ".join(f"{k}:{v['scripted']+v['free']}/{v['scripted']+v['free']+v['handoff']+v['paid']}" for k, v in weeks.items()))
print(f"  tasks {len(freq)} types; seen once {counts[1]}; promoted {len(promoted)}; automations {len(live_automations)} live")
print(f"  macro runs {sum(macro_runs.values())}, fallbacks {fallbacks}, repairs {repairs}; browser saved {pct(b_page - b_sent, b_page):.0f}%")
print(f"  code {len(py)} modules / {lines(py):,} lines; tests {n_tests}")
print(f"wrote {len(macros)} macros to {OUT / 'numbers.tex'}")
