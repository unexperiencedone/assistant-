"""Nova's terminal on Windows: an online brain works through one PowerShell session, every command
checked first (docs/driver.md). Shared code reaches it as `host.driver`, after asking
`host.has("terminal")`; the names below are what it may use."""

# First: importing the rest loads assistant.agents, whose tool list reads RUN_COMMAND from here.
from .rules import RUN_COMMAND, TERMINAL_RULE  # isort: skip

from .hand import Terminal
from .policy import reads_only
from .promote import propose, run_step, spoken, task_shape

__all__ = ["RUN_COMMAND", "TERMINAL_RULE", "Terminal", "propose", "reads_only", "run_step", "spoken", "task_shape"]
