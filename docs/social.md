# Social apps

Every app gets the same two switches on You > Connections: **Read** (what is new there feeds
the brief and "what's new on Reddit?") and **Post** (Nova may draft for it). A post always
waits for your yes to that one post. Figure 1 shows the two roads.

```mermaid
flowchart LR
    C[Your signed-in Chrome] -->|"background tab, closes itself"| R[data/social.json]
    R --> B[Daily brief]
    V["Post this on Reddit: ..."] --> D[Draft] --> G{Your yes}
    G -->|api| A[LinkedIn, Discord, Dev.to]
    G -->|chrome| P[Composer filled, read back, Post pressed once]
    G -->|finish| F[Composer opened for you to finish]
```

*Figure 1: Two roads, one gate — reading is quiet and automatic, and nothing is posted without a yes.*

| App | Post | Read |
|---|---|---|
| LinkedIn | by itself (its own sign-in) | yes |
| Reddit, X, Facebook, Threads, Bluesky | written in your Chrome, then Post is pressed | yes |
| Discord | one channel, through its webhook | unread count only |
| Dev.to | by itself, with an API key | yes |
| Instagram, Pinterest | you finish it: they need a picture | yes |
| WhatsApp, Telegram | you pick the chat and send | unread count only |
| Medium, Quora | opened, text on your clipboard | yes |
| YouTube | finished videos from Studio | yes |

*Table 1: What each app allows — the road depends on the app, the yes doesn't.*

## Why through Chrome

Reddit stopped its feeds in November 2026 and gives out no new API keys, and X, Facebook and
Threads have no free road for one person. Your own signed-in Chrome is the one road they share.
Nova never starts Chrome for this and never uses another browser.

## Limits

- Text and links only. Each app's length limit is checked when the draft is made.
- Nova presses Post only if it can read the whole text back on the page and finds that exact
  button. If it can't see the post go out, it says so and never presses twice.
- What is read (up to six lines an app, secrets removed) goes to the free cloud model that
  words your brief. Chats are never read.
- Sites change their pages, and some forbid automation in their terms. Reading is four or
  five times a day per app; switch an app off if you'd rather not.

From a shell: `nova social`, `nova social check reddit`, `nova social new linkedin`,
`nova social off x read`.
