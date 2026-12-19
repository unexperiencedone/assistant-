# Acting first

Nova knows which projects you are really working on, briefs you once a day, and moves
long-term goals forward by itself. Figure 1 shows how the parts connect.

```mermaid
flowchart LR
    G[git, VS Code, your Claude sessions] --> D[(data/projects.json)]
    D --> B[Daily brief]
    S[Mail, calendar, notes, Notion] --> B
    B -->|"Want me to take this on?" yes| O[(data/objectives.json)]
    V["Take this on: ..."] --> O
    O --> W[One step every 3 h<br/>free model, no shell]
    D --> W
    W -->|look, draft| F[The goal's own folder]
    W -->|anything more| Q[A question, spoken or in Needs you]
    Q -->|yes| P[Nova's ordinary pipeline and its checks]
```

*Figure 1: From activity to action — Nova looks and drafts unasked; every change passes through your yes.*

## What it does without asking

| Level | Examples | What happens |
|---|---|---|
| 0 Look | read the goal's project, search the web | done |
| 1 Draft | a review, a plan, a patch as text, in `data/objectives/<id>/` | done; mentioned when finished |
| 2 Change | edit code, run it, install | asked once, aloud |
| 3 Outward | push, deploy, send, post | asked, and said to be visible to others |
| 4 Final | delete, pay, change an account | only in Needs you, never one spoken yes away |

*Table 1: Severity — levels 0 and 1 are all the worker has tools for, so the limit doesn't depend on a model's judgement.*

## Saying it

- "Brief me", "what should I work on today?", "what's on my plate?"
- "Take this on: research better speech models for the assistant"
- "My long-term goal is to ..." · "What are my long-term goals?"
- "Stop the long-term goal about ..." · "The long-term goal ... is done"

From a shell: `nova proactive projects [--all]`, `brief [--facts]`, `goals`, `add "..."`, `step [id]`.

## Connecting the sources

| Source | Needs |
|---|---|
| Gmail | the Gmail API turned on in the Google Cloud project, `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `.env`, then `nova mail auth` |
| Calendar | `NOVA_CALENDAR_ICS` in `.env` (the private iCal address) |
| Notion, and the notes in it | an integration from notion.so/my-integrations with access to the pages, then `nova proactive connect-notion` (takes the key you just copied, or asks in a hidden box; it goes to `.env`) |
| Notes kept as files | `[proactive] notes_folders`: folders of `.md` or `.txt` notes |

From Notion the brief takes pages edited this week, items due within three days, and open
to-dos on pages edited in the last two months. "What's on my to-do list in Notion?" reads a
page by its title (Notion's search doesn't look inside pages). A page whose title sounds like
passwords or banking is never opened, even if it is connected; don't connect those.

A source that can't be read is logged with what it needs. The brief only reads them, and the
background worker can't reach mail at all; sending is for requests you make, after your yes.

## Limits and privacy

It speaks at most `spoken_per_day` times (4), never in quiet hours, in a call, over anything
else, or when you have been away from the keyboard for two minutes. It takes at most
`steps_per_day` (8) steps on at most `max_goals` (5) goals.

Wording a brief sends project names, commit subjects and the end of your last session to a
free cloud model (Groq, else OpenRouter or NVIDIA); a goal's step sends the files it reads to
NVIDIA. Keys and secret files are left out. List a project in `[proactive] ignore` to keep it
out of all of this.
