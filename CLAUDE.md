@AGENTS.md

## Claude Code specifics

- Use the dedicated Read, Grep and Glob tools for files inside a project. Use `nova sysindex` or the shell recipes in your system's `AGENTS.md` (`linux/` or `windows/`) only for locating things elsewhere on the machine.
- To have that file loaded at the start of every session, keep a `CLAUDE.local.md` here (git-ignored) with one line: `@linux/AGENTS.md` or `@windows/AGENTS.md`.
- Run Nova's own code with the venv or the `nova` command, never the system Python.
- When the voice assistant drives you, you're a live `claude -p` session and each spoken request is a new turn. The voice rules come in through `--append-system-prompt`: act directly, keep final replies to one to three spoken sentences, and use `[[PLAN: title]] ... [[/PLAN]]` blocks and `[[STEP n DONE]]` markers.
- Nobody can approve permission prompts mid-turn. If an action is denied or needs a real decision, say so in one sentence and the user will answer by voice on the next turn.
