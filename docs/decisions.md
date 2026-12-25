# Decision log

Why things were changed. One entry per decision, newest first. Each entry says what
was wrong or missing, what was done, what it was measured against, and how to undo it.

Add an entry whenever a change alters behaviour, replaces a rule, or picks one design
over another. A bug fix with an obvious cause needs only the commit message.

Entry format:

```
## YYYY-MM-DD — Title
**Status:** shipped | reverted | superseded by <entry>
**Was it broken?** yes: what failed, with the evidence / no: why the change was still needed
**Decision:** what was done
**Evidence:** numbers, log lines, test names
**Alternatives rejected:** and why
**Undo:** the setting or commit that reverses it
**Open:** what is still unverified
```

---

## 2026-12-25 — 0.3.0: a setup on both systems, and Nova says when a new version is out
**Status:** shipped
**Was it broken?** Partly. Windows was a zip to unpack in the right place, Ubuntu a script to run in a terminal, and nobody with an old version ever heard of a new one (0.1.1 could not open its window, and its users had no way to know it was fixed).
**Decision:** `Nova-Setup.exe` (Inno Setup, for one person, no administrator rights) and `Nova-Setup.deb`, which brings the Ubuntu packages through apt and adds "Set up Nova", a GTK window around the same `install.sh`. Both update an older Nova in place and never touch `config.toml`, `.env` or `data/`. `assistant/updates.py` asks GitHub's public release list once a day and shows a popup: Get it, What's new, Later (a day), Skip this version. The addresses it opens are built from the version number, never taken from the reply.
**Evidence:** `tests/test_updates.py`, `linux/tests/test_setup_window.py`; the popup's buttons pressed in a browser against the real server; the setup window clicked through a real install into a temporary folder; the release workflow installs, opens, updates over and removes the Windows setup, and installs and updates from the package on Ubuntu.
**Alternatives rejected:** Installing updates by itself (Nova asks before it installs anything, itself included, and neither file is signed); a package that installs Nova system-wide (it keeps keys and data beside the program, per person); an AppImage or .run file (GNOME doesn't open one with a double click).
**Undo:** `[updates] check = false` stops the check; revert the commit for the rest.
**Open:** neither setup is signed, so Windows shows its "unknown publisher" box. The Windows setup has not been run by hand on a real PC.

## 2026-12-25 — 0.2.1: the downloads carry the screens that match the code
**Status:** shipped
**Was it broken?** Yes. The Windows work changed `canvas/src/widgets/Widgets.jsx` (the page asks the window who moves it, `native_drag`) but `assistant/ui/canvas_dist` was not rebuilt, and both packages ship that folder as committed. The published 0.2.0 zip has no `native_drag` in any of its 90 canvas files, so Nova's own dragging and resizing never ran on Windows. Also, `pointer.py` and `echo.py` used `ctypes.WINFUNCTYPE` while loading, which only Windows has, so 8 checks in `tests/test_platforms.py` failed on Linux.
**Decision:** Canvas rebuilt and committed. The release workflow has a `canvas` job that builds it again and stops the release if the result differs from what is committed; canvas changes on `main` run it too. The two modules fall back to `CFUNCTYPE` where `WINFUNCTYPE` is missing; on Windows nothing changes. Site: the Windows pages say what now works there and what is still settling.
**Alternatives rejected:** Building the canvas inside each package job (a clone would still hold the old screens, and the README promises it needs no build).
**Undo:** revert the commit.

## 2026-12-25 — Windows catches up: every Linux feature built in `windows/`, and tried on a real desktop
**Status:** shipped
**Was it broken?** Yes. `windows/` had been split off on Linux and never run: 17 features were "no" and 5 "partly" (docs/platforms.md as of 2026-12-23). On this Windows 11 laptop the venv couldn't even be installed (PyAudio has no wheel for Python 3.14 and its build needs portaudio.h), and running the shared tests here showed real Windows faults in shared code: the project directory matched folders with "/" only and read `file:///c%3A/...` links as `/c:/...`, so no editor or terminal time ever counted; a research report crashed on any Windows path in its text (`re.sub` read `\h` as an escape); a dropped project's sub-folder wasn't recognised with the other separator.
**Decision:** Everything Linux has now exists in `windows/nova_windows/`, with the same names, and `host.LINUX_ONLY` is empty. New: `pointer.py` (UI Automation boxes in real pixels, a click-through layered ring), `notifications.py` (WinRT `UserNotificationListener`, polled), `root.py` (named actions behind UAC, audited, `nova root <action>` on both systems), `echo.py` (the Voice Capture DSP for barge-in), `driver/` (a PowerShell session and a PowerShell-aware policy: aliases, script blocks and `$( )` read; anything unknown asked in every mode, as windows/README.md required, unlike Linux's auto). Filled in: microphone choice on sounddevice instead of PyAudio, widget drag/resize by following the mouse, see-through widgets by a colour key, hidden-window release by blanking and suspending WebView2 (switched off again, see Open). The widget page takes `native_drag` from the window instead of guessing from the user agent. The three shared path bugs are fixed in shared code. Linux was not touched.
**Evidence:** `windows/tests` 19 tests (a 54-line policy battery among them); `tests/test_platforms.py` passes on Windows. On the desktop: clipboard written and restored; Bluetooth settings page opened; Notepad found, focused and closed; volume up/down/mute read back; WinRT named the paused Chrome tab; laptop health spoken; the terminal's folder and a dev server's folder found; a new file seen at once; widget drag +120/+60 and corner resize +80/+40 exact and remembered; a hidden page 441 MB → 153 MB and back in a standalone window; the orb 148x75 → 75x75 real pixels and see-through; Calculator's "One" ringed and pressed through pointing, and a click passed through the ring; 5 notifications kept with no duplicate after a restart; the DSP streaming at 16 kHz; the driver loop ran, refused a force-push and asked before a delete; admin read-only actions ran and were audited; Explorer-extracted .NET files from the real 0.1.1 zip unmarked (10 of 10).
**Alternatives rejected:** Git Bash for the driver (Windows tasks are PowerShell's, and the brains are told this machine's shell is PowerShell); comtypes' `COMObject` for the DSP's buffer (it crashed inside `ProcessOutput`; a hand-made ctypes vtable doesn't); `TrySuspendAsync` alone for hidden windows (it freed nothing until the page was blanked and the control hidden).
**Undo:** revert the commit; on a running Nova, `[driver] enabled = false` turns the terminal off and `[speech] barge_in = false` the DSP.
**Open:** hidden-window release is switched off again: alone it worked, but in the real app with the widgets open the shared WebView2 process freed ~1% (1095 → 1086 MB), the canvas came back blank when shown, and Nova exited natively; a standalone run of the same sequence (http canvas, release from a background thread, load_url, show, restore) did not crash, so the trigger is still unknown. Six features are "partly": barge-in's echo removal (this microphone is muted in Windows), switching to a live second microphone, starting a closed Chrome, a YouTube song end to end, an answered UAC prompt, and a new `Nova.exe` started from a downloaded zip. The driver ran with a scripted brain only (no API keys on this laptop). windows/README.md section 3 says how to finish each.

## 2026-12-23 — The site's drawing never leaves, and the visitor says its name
**Status:** shipped
**Was it broken?** Partly. The first version was checked against still pictures of other sites only. Recorded while scrolling beside Igloo, AirPods Pro, Wispr Flow, ElevenLabs, Linear and Raycast, the drawing stopped halfway down, lines ran behind the buttons, and the last scene was nearly empty. When the graphics driver failed, the drawing vanished and "five hills" was a blank page.
**Decision:** One drawing runs the whole page except the desktop scene and the footer, and changes ink at the edge of each colour field. 90,000 grains (26,000 on phones) join the lines: they write the name on opening, fly off between shapes, and write it again when the visitor speaks in the last scene. The camera walks from job to job and each hill rises. A low chord and small notes, made in the browser, sit under the voice and share its switch. Two stills stand in when WebGL is missing. Ideas taken: scenes that turn into each other and dust that forms shapes (Igloo's case study), sound as the material (iyO's case study).
**Privacy:** the microphone is asked for only on a press, only its level is read, in the tab, and it is released once a voice is heard or after 7 seconds. The page can't tell what was said and doesn't claim to.
**Evidence:** 60 fps in all five scenes measured at 1440x810 on the owner's laptop; a lost WebGL context showed the stills at once and drew again within 3 s; microphone tested with recorded speech, silence and a refusal.
**Undo:** revert the commit; `29a1ee8` is the version before it.

## 2026-12-23 — The site is a show, speaks, and can live on Vercel

**Status:** shipped

**Was it broken?** No. The front page explained Nova well and looked plain. The owner asked for something grand
with building animations, a spoken welcome, full search and sharing data, links to his portfolio, and a site he
can deploy on Vercel. Search engines had a title and one picture, and the address `/assistant-/` was fixed in the code.

**Decision:** The front page got its own look (`.impeccable/surfaces/site.md`); the app keeps Survey Sheet. One WebGL
drawing runs behind the page and changes shape with the scroll and with the sound of Nova's voice. Lines are
recorded beforehand, so no key or voice service is involved when someone visits. The welcome plays at once only
where the browser allows it, otherwise on the first press. `lib/facts.js` holds the schema.org data. The base path
and address come from the host, and `site/` no longer reads files outside itself. New packages: `gsap`, `lenis`.

**Evidence:** both builds (Pages and Vercel settings): 806 internal links, none broken; one canonical address,
description, share picture and data block per page. About 60 frames a second on the laptop's own graphics. Blocked
autoplay: silent until a click, then the welcome; not again in a second tab; mute kept after a reload.

**Alternatives rejected:** a full-screen "enter with sound" gate (hides the page from people and search engines);
three.js (one shader needs no library); pinning by script (breaks when React changes the page).

**Undo:** revert this commit.

**Open:** not seen on a real phone or in Safari. Google decides itself which data it shows.

## 2026-12-19 — One NVIDIA model out of service is not NVIDIA down

**Status:** shipped

**Was it broken?** Yes. For a whole evening every request said "NVIDIA unavailable; Groq took it", then ran
out of Groq's per-minute allowance and asked for Claude. NVIDIA was up: its 550B model answered 400
"DEGRADED function cannot be invoked" while Lightning, on the same key, replied in 0.9 s. The fallback
list was only used for garbled replies, never for a refusal.

**Decision:** a model that is gone (404, 410), broken (5xx) or marked degraded by NVIDIA sits out for
`degrade_minutes` and the next one in `fallback_models` gets the same request. Our own bad requests, a
wrong key and rate limits behave as before. NVIDIA's reason ("detail") is now read, so logs say why.

**Evidence:** `tests/test_garble_fallback.py` (retired, degraded, and our own bad request); a live turn on the real key answered in 4 s.

**Undo:** empty `fallback_models` in `[agents.nvidia]`.

## 2026-12-19 — The site is a Next.js front page and a full guide

**Status:** shipped

**Was it broken?** Partly. The one-page site explained the idea, but nothing showed how to set Nova up:
where a key comes from, how Gmail is signed in, where Nova goes when its window closes. The owner asked
for a proper site with setup, sign-in, the tray, screenshots and the technical side.

**Decision:** `site/` is now Next.js, exported as plain files to GitHub Pages at the same address: a front
page and 19 guide pages (MDX) with search. The first section after the film is seven real recordings of the
quick ways in (button, chat, monitor, the three shortcuts, talk), and `lib/features.json` lists every feature. Pictures come from a separate demo computer with sample files
and made-up keys. The map, fonts and mark are copied from the app at build time, so the two can't drift.
Motion explains things: the map rises to the height of real job times, a request's route skips the stops it
didn't need, one camera moves over a real desktop. All of it is still with reduced motion on.

**Found by writing the guide, fixed here:**
- "What are you working on?" matched the identity rule and answered "I'm Nova". It is a status question now.
- Opening Nova over an app flashed the whole screen dark for a third of a second while the still of the
  screen loaded. The page behind it is now the colour of the veil, so it dims instead.
- A brainstorm recap stopped mid-sentence (the model spent 1,000 of its 1,200 tokens thinking) and was
  saved as one long line. Talk now asks Groq for little thought, 300 tokens for the same recap, and the
  file keeps its lines.
- Portfolio articles and videos could not start: `controller_capture.py` imported from outside the package.
- Launch posts went out on YouTube, LinkedIn and Reddit. LinkedIn posts can now carry one MP4 (Videos
  API; posted only once LinkedIn reports it playable). When YouTube's own sign-in has lapsed, the upload
  goes through Studio in the owner's Chrome instead of failing, and always in a new tab.
- The Windows download had no `extension` folder, so the Chrome add-on couldn't be loaded, and no phone
  listener to hand out. Both are packed now.

**Evidence:** every documented phrase run through `match_intent`; both added to `tests/data/utterances.jsonl`;
all tests pass; pages checked at 1440 and 390 px with no console errors or sideways scroll.

**Alternatives rejected:** a docs framework (its look would fight the app's); Vercel (the login on this
machine belongs to another account).

**Undo:** revert the commit; the workflow builds whatever is in `site/`.

**Open:** the Windows pages describe screens not photographed on Windows. The phone and Google steps were
written from the code and docs, not walked through on a fresh account.

---

## 2026-12-19 — A finished report speaks for itself

**Status:** shipped

**Was it broken?** Yes. The research pipeline wrote a careful report on heat pumps from three sources,
checked 39 claims and marked the 2 it couldn't confirm. The model then "summarised" it out loud with
field studies in Alaska and Norway, 70–80 % capacity at -25 °C and a table of six models. None of it
was in the report. The screen also said one unchanging line for ten minutes.

**Decision:** The reply to a finished report is built by code from its own executive summary, keeping
only sentences that passed the check (`research/pipeline.py checked_summary`, `Outcome.spoken`). The
chat loop says it as it stands and the model's version is dropped (`chat_api.py`, `reply_of`). When the
model goes on to do something with the report, its own closing line stands. Each step is shown in words
("Reading 7 sources for facts", "Checking 39 claims against the sources"). The source count is the
sources cited, not everything gathered. A list item whose sentence was deleted goes with it, "vs."
no longer ends a sentence, and a date line is not added twice.

Also: the background weather and news refresh no longer opens the Briefing over what you were doing
(`ambient` slice `quiet`); a reply keeps its lists and bold on screen, and a permission card is headed by the plain question
with the exact command under it.

The fact checker also read "15 %" with a narrow no-break space as a number no source has. In one
report that was 10 of 18 "unverified" marks, and the date line was an 11th; all 11 were false
(`research/grounding.py _canonical`).

A flowchart label with brackets in it stopped the whole drawing, and the report showed "Syntax
error in text"; labels are quoted before drawing (`automation/report.py drawable`), and one that
still can't be drawn shows its source.

**Evidence:** `tests/test_report_reply.py`; the same request run again on the demo copy.

**Alternatives rejected:** asking the model to add nothing (it had been told); fact-checking the retelling
(another model call to check text we already have).

**Undo:** remove the `report` variable in `ChatApiAgent.run`.

**Open:** a turn that does more after the report still ends in the model's own words.

## 2026-12-19 — A question is only the question; a repair replaces its file; a goal is the job

**Status:** shipped

**Was it broken?** Yes, four ways, all from one evening's use. "May I write to spotify.toml? Yes or
no?" and numbered options were read aloud. The repair for `play_song.toml` was written as
`spotify.toml` (named after its title), with made-up steps and no phrases, so "Keep it" was greyed
out; kept, it would have been a second automation for the same words. "Check the 6th sem subjects
so that I can complete the syllabus in 10 days" ran a web search and stopped. And no PDF on the web
could be read at all.

**Decision.**
- Speech goes through `speakable.only_the_question`: no "yes or no", no choices. They are buttons in
  the panel and Needs you, now for every question Nova asks out loud (`controller.asking`). The
  options are read only when asked for by name.
- A proposal is checked as soon as it is written, unknown steps included. A broken one goes back
  once with the reasons, then is dropped. A repair carries the name of the file it replaces.
- `understanding.wants_more`: a lookup that says what it is for goes to a brain, with a note to
  finish the thing itself. `read_page` reads PDFs, with `find` for the part that matters.
- What was read stays whole while the job lasts (`stale_read_chars`, NVIDIA 6000). Cut to 600, the
  model read five subjects in circles until the stall watch stopped it.
- Word documents get real tables.

**Evidence.** The syllabus request on a clean copy: before, a search; after, the CSJMU PDF read subject
by subject and a 10-day plan from its units saved to Word in 1 min 54 s or less. Tests:
`test_only_the_question`, `test_goal_requests`, `test_token_budget`, `test_word_tables`.

**Undo:** `stale_read_chars = 0` under `[agents.nvidia]`; the rest by reverting the commit.

**Open:** why Spotify's own check failed on the request that started the repair.

---

## 2026-12-19 — Dropping a project post means no, not "ask me again"

**Why.** The owner dropped the same project's LinkedIn draft five times and it came back after
each restart. Every drop was saved; the check that picks a project two minutes after a start
only looked at what was posted and what was waiting, so the dropped one was always next.

**What changed.** A dropped project is never drafted on Nova's own initiative again: matched by
folder, by name (so a move doesn't reset it), and for projects inside its folder. After a drop
the next project waits `min_gap_days`, as after a post. Asking for one by name still drafts it.
Past drops count, since the gate kept them.

**Undo.** Revert this commit.

## 2026-12-19 — Hours from every program, and Nova speaks as itself

**Why.** The owner: the numbers are wrong, they should come from the editor and anywhere else a
project is open; and the application should read as a proper assistant, not as something Claude
operates. Both were fair. The map counted only Claude Code sessions and commits while the
activity record already knew which window was in front, and Connections, Usage, the monitor and
"what are you doing" all led with Claude although NVIDIA's model answers first.

**The hours.** Each look at the front window now also works out its project
(`proactive/presence.py`): the editor's folder, a terminal's folder, Files, the dev server or
repository behind a tab, or a file a program was started with. `directory.py` joins those
stretches with coding sessions, editor saves, changed files and the local git reflog (so other
people's commits don't count). Overlaps count once. An ordinary word in a page title is never
enough to claim a project. Only the folder is stored, never an address, in the same local file
and with the same deletion dates as the rest of the activity record.

**The framing.** Now opens with a greeting and what is waiting, next and running, in the first
person. The model's name is gone from the monitor, the panel, History's cards and spoken status.
Connections lists models under "What Nova thinks with", in the order they are used. Usage says
"paid model". Names stay where they are the fact needed. Routing is unchanged.

**Limits.** Window time starts 2026-12-19 12:24, when recording began on this week's data;
earlier days rest on the other records. A tab on a local page needs Nova's Chrome extension
connected. A background window isn't counted, only the one in front.

**Undo.** Revert this commit; the extra `project` column in `awareness.db` is ignored by older code.

## 2026-12-19 — Survey Sheet: a side menu, and projects as hills

**Why.** Four designs were built as working mock-ups. The owner picked the map-sheet one and
asked for calmer colours; I first read that as colours only (the entry below) and was corrected:
the layout too.

**What changed.** A side menu replaces the top bar and the tabs inside You. Now opens on one
sentence about the week, a contour map and a table of the same projects, with Needs you, Running
and Today on the right. The conversation opens in the map's place, by itself when something is
said. Connections is one table with each app's route drawn as a road, then a short list of what
isn't signed in. `manga.css` became `survey.css`; two fonts were added, self-hosted (OFL).

**The heights are measured.** `directory.worked()` adds the gaps between moments in the owner's
Claude Code sessions and commits over 7 days and leaves out pauses over 15 minutes. Editor time
isn't recorded, so a project only opened says "opened", not a number.

**Evidence.** Ten screens at 1440px, the main ones at 1920, 1100, 800 and 390px, three widgets,
the overlay, and the busy states with made-up data. No page errors, no sideways scroll.

**Undo.** Revert this commit. **Open.** The older screens (Memory, Activity, Profile, Usage,
Sessions) have the new colours and type but keep their own layouts.

## 2026-12-19 — A calmer palette: sage, deep green and clay

**Why.** Shown new designs, the owner picked the map-sheet one, then said "just change the
colour palette to more soothing and complimentary ones". So the colours moved and nothing else did.

**What changed.** Black ink on off-white with hot pink became deep green on pale sage with a warm
clay, green's complement. Frames have their own softer green (`--edge`), and outlines a darker clay
(`--focus`), because the clay fill is too light for a line. Leftover tints from the first, dark look
were recoloured too, along with the chart colours. Layout, type and sizes are untouched.

**Evidence.** Text 11.3:1, secondary text 5.7:1, ink on clay 6.3:1, frames and chart colours 3:1
or better. Eight screens and three widget windows were looked at.

**Undo.** Revert this commit; the tokens are at the top of `canvas/src/manga.css`.

## 2026-12-19 — Social apps: the same two rights for each, through the owner's own Chrome

**Why.** The owner asked for "every social app", all with posting rights and all feeding the
proactive context. Reddit's feeds and new API keys ended in late 2026 (a real feed answered "Not
Found"), so an API for each was never going to cover it.

**What changed.** New package `assistant/social/` (docs/social.md): 15 apps in one table, a Read
and a Post switch each. Reading uses a new extension call, `peek`: a background tab that is
closed again. Posting is a draft in the existing gate; after a yes Nova fills the app's
composer, reads the text back, and presses its button once. Chats give an unread count only.
The brief gets what was last read, never waits for a browser, and is told that strangers'
posts aren't news. You > Connections is now one ledger: accounts, social apps, brains, voice.

**A mistake worth keeping.** The first sign-in check ran outside Nova, where the browser helper
falls back to Playwright, and opened signed-out pages in a strange window. Social code asks for
the owner's Chrome by name and fails without it; a test holds that.

**Evidence.** All 15 read live in 80 s. A Reddit post was filled in live up to the button, which
was found and not pressed.

**Undo.** `[social] enabled = false`. **Open.** No post has been pressed live on any app. X,
Facebook, Threads and Bluesky were signed out, so their composers are untested.

## 2026-12-19 — Important mail is mail about the owner, not mail with the words in it

**Why.** The brief opened with "urgent job alerts" and a college advert, ahead of a blocked
payment account. In his last 100 emails, 24 were called important and one of those was.

**What changed.** Each kind has a second, stricter pattern for bulk mail: "your interview is
confirmed" counts, "Paytm is hiring interns" doesn't. Promotions count only for a security
alert. Job and college boards count only for that and for his own application. More signs mark
mail as bulk: campaign subdomains, List-Id, Feedback-ID, invisible padding, Gmail's Updates
label. New kind "account": usage limits and failed builds. Reads keep their connections open.

**Evidence.** The same 100 emails: 3 important (an app opened with his account, a bank notice, a
database at 80% of its allowance); the old rules had missed the first and the last. Reading
them took 17 s instead of 223.

**Undo.** Revert this commit. **Open.** No email from a person arrived that week, so that path
is covered by tests only. A person's mail that Gmail files under Updates would be skipped.

## 2026-12-19 — The owner's notes are in Notion, so one connection covers both

**Why.** He asked to connect Notion and his notes. This PC has no notes app or folder; his
notes, journal and to-do list are Notion pages. The reader skipped plain notes with no status
or to-dos, and looked for to-dos only in the five newest pages.

**What changed.** Pages edited this week count; list-like pages are read wherever they sit;
to-dos on pages untouched for 60 days are left out as history. `nova proactive connect-notion`
takes the key just copied (or from a hidden box), checks it with Notion and saves it, so it never passes through a
conversation. New read-only tool `read_notes`. Pages titled like passwords or banking are never
opened or named: what is read goes to a free cloud model. With Notion connected, a missing
notes folder is no longer reported. A key added later is picked up without a restart.

Sharing pages stamps them all as edited that minute, so pages stamped together take the date of
their newest block.

**Evidence.** Live, 2026-12-19: 39 pages visible and 2 held back by their titles. Nineteen old
pages came back as "edited today", one of them last written in January 2025; now dated right.

**Undo.** Remove `NOTION_TOKEN` from `.env`.

## 2026-12-19 — Gmail reads and writes

**Why.** The owner asked for Gmail to be "read and write, not read-only". Approving a drafted
email only answered "I can't send email yet".

**What changed.**
- The scope is `gmail.modify`: read, send, label, archive, trash. Google refuses permanent
  deletion under it. It needs one new sign-in: `nova mail auth`.
- Tools `mail_search`, `mail_read`, `mail_draft`, `mail_change`, offered only when the request
  is about mail. A draft goes to the publishing gate and is sent only by the owner's yes; a
  reply stays in its thread. Marking, archiving and starring are done at once, up to ten
  messages; trash, spam and bigger batches are asked, and silence is a no.
- "Send it" picks the right draft. The gate sent the oldest, and a LinkedIn post had been
  waiting since 9 December: "send it" after an email would have published that post. "Delete
  that email" no longer drops a draft either.
- Mail text is handed to models marked as other people's words. The unattended worker has no
  mail tool. Token files are readable by the owner's account only, from the next save.

**Undo.** Put `gmail.readonly` back in `assistant/mail/gmail.py` and sign in again.

**Open.** Tested against a stand-in for Gmail, not the real one: the Gmail API was still off in
the Google Cloud project. Mail read in a turn goes to the free cloud model answering it.

## 2026-12-19 — Acting first from the active projects; AfterThought's suggestions are off

**Why.** The owner: AfterThought is "still producing gibberish although the tracking itself is
useful". The last one, at 12:41 that day, was "Claude, Claude had '✳ Claude Code'. Useful?".
Matching what is on screen to similar text finds similar text, not work. What he asked for is
a directory of his projects, the ones opened or altered in the last 7 days as context, mail,
calendar, notes and Notion beside it, and long-term goals that Nova moves forward by itself,
asking or not by how severe the change is.

**What changed.**
- `[afterthought] suggest = false`. It still watches, remembers and answers "recall ...", and
  the return-to-a-project question stays.
- New package `assistant/proactive/` (docs/proactive.md): `data/projects.json`, a daily brief,
  long-term goals in `data/objectives.json`, and a background worker on a free model.
- The worker has no shell. Classifying commands suits an owner there to say yes; unattended,
  one misjudged command is an action. It can read the goal's project (never a secret file),
  search the web, and write in the goal's own folder. All else comes back as a question, graded
  by `severity.py`; a yes runs through the ordinary pipeline and its checks.
- The brief is worded by a free model and dropped for plain sentences if it has a number that is
  not in the facts. A source that can't be read is said, never passed off as empty.
- Every agent turn gets one line naming the active projects.

**Evidence.** Live: 38 projects scanned in 0.4 s, 3 active, all right. A real unattended step
(NVIDIA, 44 s) reviewed nine uncommitted files correctly and changed nothing. The first brief
offered a goal only the owner could do and the first review guessed its date: both fixed. 28
new tests.

**Undo.** `[proactive] enabled = false`; `[afterthought] suggest = true`.

**Open.** Not yet heard in daily use. Notion is tested against sample data only (no key yet).
Gmail's sign-in had lapsed, so the mail part ran only as far as saying so. Code changes on a
goal's own branch, unasked, need F2.

## 2026-12-06 — "Play something refreshing" is a kind of music; typing proves the cursor first

**Status:** on `advancing_nova`.

**What happened** (the owner, from the log):
- "Play something refreshing" matched `play {query}`, and "something refreshing" became the search.
- In Spotify the text never reached the search box. `grab_focus()` returned True, but the box was
  not focused (checked over AT-SPI). The keys went to Spotify's window, where the space is
  play/pause, so the old song played. Enter then did the same.
- The check failed, so YT Music took over correctly, but searched the same words and played
  "Practice Something New".
- "No, by something refreshing I did not mean that" was judged small talk.

**Decision:**
- **Moods** (`automation/mood.py`). "something …", "anything …", or describing words with
  "songs/music/vibes" are a kind of music. Titles and artists ("happy", "tum hi ho") stay as said.
  Before a player automation starts, the free Groq model picks one real song ("Title – Artist"),
  with recent plays (`HistoryStore.recent_plays`) as the taste. Without a model, Nova searches
  "<mood> songs". The fallback gets the same pick.
- **Typing into a named field** (`linux/desktop._focus_field`). Focus is proven before any key:
  grab_focus, then the field's own "activate" action (twice, up to 0.9 s each). Ctrl+A goes only
  into a focused field. A focusable field that won't take focus raises, so nothing is typed blind.
- **The search check** (`desktop.search_probes`) accepts a result named by the title or the
  opening words: "Play Ilahi" for "Ilahi – Arijit Singh".
- **"No, I didn't mean that"** within 2 minutes of an automation is a rejection, not talk. A song
  is picked again as a mood. Any other automation goes to the agent with what was done.
- `groq_once.ask` is the one-shot Groq call, now shared by the mood picker and the L4 briefing.

**Evidence:** `tests/test_mood_and_typing.py` (12); full suite 1357 OK. Live on Spotify:
- Before: the box stayed unfocused after grab_focus, and activate focused it.
- After: "kun faya kun" searched and played A.R. Rahman - Kun Faya Kun (14.8 s). The Ilahi
  search showed its results.

**Open:** Spotify's result list doesn't always expose the top track's play button. For "Ilahi"
only "Play Ilahi Lofi Mix" and "Play Safarnama" were pressable, and a run played "Apna Bana
Le". `click_best` needs to press the top-result row itself.

**Undo:** revert. A mood then goes back to being searched as words.

---

## 2026-12-05 — Back on a project, Nova asks about the next step (roadmap L4)

**Status:** on `advancing_nova`.

**Why.** The owner: "the suggestion is not the problem. I am developing the assistant, so the next
time I open it, it should ask what was done last time and if I'd like to work on that more". Then:
"it should ask relevant questions or answers, not just read the memory".

**Decision:** `afterthought/resume.py`.
- **A return** is an editor or Files window naming a project folder, or a new interactive Claude
  Code session in it. The last owner session there must have ended 45+ minutes ago. It fires once
  per project per 4 hours.
- **The source** is Claude Code's own session files. They record the folder, title, asks and final
  report; `"entrypoint":"cli"` is the owner's, and Nova's `claude -p` sessions are "sdk-cli". The
  folder's recent commits are added. Keys are blanked by `secrets_guard`.
- **The briefing.** Groq (free, background key lane; never Anthropic's API) writes the spoken line
  (done, open, one specific question) and the request a yes means. `controller.offer` runs the
  request on yes. Without a model, the offer is to reopen the session in a terminal.

**Evidence:** `tests/test_resume.py` (6); full suite 1345 OK. Live on this session's own ending,
Groq wrote: "…The prompt to resume the last subject on reopening is still pending. Should we
implement that resume prompt now?", with a matching request for yes.

**Undo:** `[afterthought] resume = false`, or revert.

**Follow-up fix (10bd9a8):** the first wiring called `data_path`, a helper local to
`App.__init__`, from a method. Nova failed to start (NameError) until the path was passed in. The
unit tests don't start the app, so the restart caught it; check startup after touching `app.py`.

**Open:** the first real return.

---

## 2026-12-05 — AfterThought offers a connection, not the window in front of you (roadmap L3)

**Status:** on `advancing_nova`.

**Was it broken?** Yes. The owner: "still of no use to us in the current state". Over 359
suggestions, 2 were answered. Of the 215 whose memory still exists:
- 161 matched the window already in front once spinner glyphs and app suffixes are ignored;
- most of the rest were a screen-reader hint, a menu bar, a page footer, a bare link, or
  Nova's own replies.

**Decision** (`afterthought/service.py`):
- `normal_title` compares windows (the same app and title skips at any age);
- similarity ≥ 0.95 is a copy;
- `clean_text` strips glyphs, boilerplate and menu bars, and `contentless` drops what is left
  with under 40 characters beyond the title;
- Nova's own conversation and window are never offered unprompted;
- `thin` drops an offer under five spoken words;
- a memory shown three times and never accepted is no longer offered.

Speaking:
- `voice_threshold` 0.75, at most 3 spoken a day, and none after 3 unanswered in a row
  (`may_speak`);
- the offer is one line of the memory's own words (at most 12, through `for_the_ear`), never
  the source title.

`memory status` reports the week and the held-back counts per rule.

**Evidence:** `tests/test_afterthought_worth.py` (10); full suite 1339 OK. Replayed read-only
over `data/afterthought.db`, 13 of 215 survive, and those are real content.

**Undo:** revert the commit. Settings `voice_threshold`, `voice_per_day` and
`voice_unanswered_stop` in `[afterthought]`.

**Follow-up fix (f31c661):** unanswered suggestions are stored with outcome "shown", not left
empty. The week's count read 0 unanswered, and the stop-after-3-unanswered check would never have
stopped. Both now count only "accepted" and "dismissed" as answers.

**Open:** the 3-day check (no suggestion of the window in front, at most 3 spoken a day, 1 in
5 spoken answered "useful").

---

## 2026-12-05 — Nova's CPU: thread pools sized for Nova, superseded transcriptions dropped

**Status:** on `advancing_nova`.

**Was it broken?** Yes. After 26 minutes Nova ran at 450 % CPU and 1.4 GB, with the laptop at
92 °C. It had 70 worker threads:
- 34 AfterThought: onnxruntime's default of one thread per core, spinning, plus the tokenizer's
  Rayon pool;
- 21 voiceid: numpy's OpenBLAS starts 20 threads on its first matrix product (the filterbank)
  and keeps them spinning;
- 15 tts.

The remaining spikes were Whisper. While sound kept coming (a TV, people), each new piece
queued a full transcription of the whole clip so far, and no earlier job was ever dropped.

**Decision:**
- `main.py` sets OPENBLAS/OMP/MKL/RAYON thread counts to 2 for Nova alone. Programs it starts
  get them back off through `NOVA_SELF_ONLY_ENV`.
- AfterThought's and voice ID's onnxruntime sessions: 2 intra-op threads, 1 inter-op, no
  spinning.
- `microphone._retranscribe` cancels the previous transcription when it hasn't started; one
  that has already started finishes.

**Evidence:** measured on this laptop after restart.
- Idle: about 35 % → about 4 %.
- Three minutes with sound in the room: average 39 %, where it had held 350–460 %.
- Threads: voiceid 21 → 3, AfterThought 34 → 4.

Full suite 1329 OK.

**Not Nova:** three `ssh-add ~/.ssh/id_ed25519` processes under gcr-ssh-agent had been
spinning at about 97 % each for 7–9 hours. The owner said yes and they were stopped (TERM); the
CPU went from 92 °C to 69 °C within a minute. The key file was untouched.

**Undo:** revert the commit.

---

## 2026-12-05 — A key never leaves the machine; at most two questions per job

**Status:** on `advancing_nova`.

**Was it broken?** Yes. Asked for a DSA roadmap, NVIDIA asked ten multiple-choice questions
in three minutes. The tenth asked the owner to paste a Notion integration token, and the turn
ended without the roadmap. Seventeen minutes later the owner pasted the token. It went to Groq,
into the transcript and history, the usage log, AfterThought and the panel state.

**Decision:**
- `assistant/secrets_guard.py` recognises keys:
  - known prefixes: ntn_, gsk_, nvapi-, sk-or-, ghp_, AIza, AKIA, xox, sk-, private keys;
  - any long random string of letters and digits (not a git hash, not a link);
  - "password is …".
- What was heard or typed with a key in it is shown and remembered blanked. It goes to no brain.
  Nova offers to save a known key in `.env` under its name (yes/no), with the file at mode 600.
  `dispatch` blanks keys too, whatever path a request took.
- `ask_user` refuses a question that asks for a key, and allows two questions per job. After
  that it tells the brain to take the recommended options and deliver.
- Every brain's prompt (chat brains, Claude, Antigravity) says: never ask for or repeat a key,
  name the .env variable instead. Deliver the thing asked for first; setup comes after, as one
  line.
- The leaked token was blanked in `history.db` (10 rows, search index rebuilt, vacuumed),
  `usage.db` (1), `afterthought.db` (3), `state.json` and the Groq turn log, with Nova stopped.
  The owner is revoking it; that is what makes the Groq copy harmless.

**A mistake on the way, recorded:** the first version of the controller test patched the
wrong `APP_DIR` and wrote its made-up token into the real `.env`. It was caught at once and the
one appended line removed. No other line was touched, and no `NOTION_TOKEN` existed before. The
test now replaces `_env_file`, and a module guard fails any test that would write the real
`.env`.

**Evidence:** `tests/test_secrets_guard.py` (7); full suite 1329 OK; real `.env` checksum
unchanged across the suite.

**Undo:** revert the commit.

---

## 2026-12-05 — "Open news in Chrome" opens it; a reply to a brain's question goes back to it

**Status:** on `advancing_nova`.

**Was it broken?** Yes. The owner asked for news in Chrome, and a brain asked "Which news site
or topic?". The owner said "AI news", and Nova read headlines aloud instead of opening AI news
in Chrome. Two faults:
- "open news in chrome" matched `open_item` (a file search for "news in chrome"), which failed
  and went to a brain that asked instead of choosing;
- a question a brain asks in plain words left nothing pending, so the answer was taken as a new
  command, and the instant headline command took it.

**Decision:**
- **The new `open_news` intent** takes "open (topic) news in chrome", "open ai news" and "open
  news about X". A topic is a Google News search (India edition); no topic opens the usual site
  from `[commands.sites] news`. "Open the news" keeps its old route through the sites table.
- **A brain's final reply ending in "?"** (outside chat and talk) is remembered for 120 s. The
  next reply of up to 8 words goes back as "earlier request / you asked / my answer", with the
  original request as the command. Exceptions:
  - media, volume, Nova window, close/minimise and stop commands still act at once;
  - "never mind" drops the question.
- **The brains are told** a detail with an obvious default is not a question.

**Evidence:** `tests/test_intent_and_context.py` (19); full suite 1322 OK. Against the real
catalogue, "AI news" reads as `info.news`, which is now an answer, while "pause the music" and
"louder" still run at once.

**Undo:** revert the commit.

---

## 2026-12-05 — Tools before the terminal; what Nova made and said is remembered

**Status:** on `advancing_nova`.

**Was it broken?** Yes. Each item below is from the service log for 19:03–20:04.
- **Opening a fresh folder failed.** A brain cloned a repo, then `open_item` said "no confident
  match": the index hadn't seen the folder yet. The brain fell back to `xdg-open`.
- **"No, open it on Chrome"** came right after the instant news answer. It opened the notes on
  GitHub, because the brain never saw the news reply.
- **"AI news"** read three political headlines. The topic filter matched "ai" inside "said".
- **"Open the roadmap you just created"** opened the wrong roadmap. "Not this one" then started
  20 permission questions about `find | xargs grep "dsa\|…"`: the policy split commands at `|`
  even inside quotes.
- **"Yes" to "Want me to open the roadmap?"** was judged talk. The tool-less talk model made up a
  "ROADMAP.md" and read it out.
- **"Show me maximize"** pressed it, and "ring the maximize button" was read as a phone call.
- **The TODAY card** showed the bracketed line written for the brains.

**Decision:**
- **What Nova made or opened** is noted by `agents/items.py`: tools, terminal clones, mkdir,
  redirects, xdg-open and reports. The chat brains see the newest six. `open_item` and `find_items`
  fall back to that list and then to a two-level look in the usual folders.
- **The brains are told to use their tools first:** `open_item`, `find_items`, and `browse_open`,
  which now opens local paths in Chrome. Searches are bounded, and no command is repeated with
  only a number changed.
- **Answers a brain didn't give** (instant commands, automations, rings) are handed to the next
  agent turn once, as "said since your last turn".
- **News topics match whole words**, and "AI" also matches its spelled-out forms.
- **The policy splits commands only outside quotes.**
- **"Yes" right after an offer from Nova is a request.** Several lead-in words ("okay now
  check…") are allowed. The talk model is told it can't open or read anything.
- **Pointing:** "show me / ring / highlight X (button)" rings X; the tool description says showing
  never means pressing.
- **The TODAY card** gets `TodayService.card()`, a readable line.

**Evidence:** `tests/test_intent_and_context.py` (15); full suite 1318 OK. On this machine,
`items.on_disk("STRIVER-DSA-NOTES")` finds ~/Downloads/STRIVER-DSA-NOTES.

**Undo:** revert the commit. Each part is separate.

**Open:** a live voice run of the same sequence after restart.

---

## 2026-12-05 — Replies are said for the ear; Part L (speech, talk, AfterThought) in the roadmap

**Status:** on `advancing_nova`.

**Was it broken?** Yes. The owner: "hearing commands is not good … sometimes it starts
reading the output from start to finish". In `data/delivery.jsonl`, 25 of 113 spoken
items in a week ran over 60 words. The two longest (303, 252) read a whole script
aloud. AfterThought: 349 suggestions, 60 spoken, 2 answered; 74 were the window
already in front.

**Decision:** `assistant/speakable.py for_the_ear`, applied in `spoken_reply` before
anything is said:
- an inline command becomes "that command";
- a path becomes its file name, a link its site;
- constants like @DEFAULT_AUDIO_SINK@ go;
- raw output lines (mostly digits and symbols, the terminal's "[exit 0] (cwd …)") are
  dropped.

The canvas still shows all of it. The rest of the work is roadmap Part L with exact
steps: narration, greetings, one voice (L1); talk rules and a post-model guard (L2);
the six AfterThought fixes with the numbers above (L3).

**Evidence:** `tests/test_speakable.py` (6); `tests/test_spoken_reply.py` unchanged
and passing.

**Undo:** remove the `for_the_ear` line in `controller.spoken_reply`.

**Open:** L1 steps 1–4, L2, L3.

---

## 2026-12-05 — A question is said in one line; the panel keeps the whole command

**Status:** on `advancing_nova`.

**Was it broken?** Yes. A permission question read the whole command aloud ("May I run
last minus s minus 30days pipe head minus 30? It `last` is not a program…"), and then
"One, Yes, run it, which I'd recommend. Two, No. Which one?". Owner: "it must not read
the whole equation, just a summary of one line".

**Decision:** `Question.said`, a one-line spoken form, while the panel shows the text.
`driver/summary.py` turns a command into what it does: "delete a.txt, b.txt and
1 more", "move old.pdf to the Trash", "write to app.py", "run git add, commit and
push", "send data to api.example.com". It tokenizes like a shell, so quoted `;`
separates nothing and what is piped into `head` is not the action. A yes/no question
is said as "May I delete y? Yes or no?". Any other question is said as its first
sentence, cut at about 140 characters.

**Evidence:** `tests/test_driver_in_nova.py` OneLine (3) and AutoMode; the suite.

**Undo:** revert the commit; `said` empty falls back to the text.

---

## 2026-12-05 — Auto mode: only deletes and code writes are asked

**Status:** on `advancing_nova`, `[driver] auto = true`.

**Was it broken?** Yes. In the owner's first real test ("design a personalized roadmap…",
18:54), the brain asked five times in 30 seconds. Each was for a read-only lookup
(`last`, `apt-cache policy`, `dpkg -L`, `utmpdump`, `strings`), and three of those
programs didn't exist. The spoken question also read "It `last` is not a program I
know to be safe". The owner: "make it auto", then "run commands until they are delete
or write to some code".

**Decision:**
- `Policy(auto=True)` inside Nova asks only for:
  - deleting or moving;
  - writing code (a file in a git repository or with a source suffix, and git
    commit/push/checkout/reset/pull/merge);
  - three things whatever the mode: sending (AGENTS.md section 6), ending the
    session, and scripts (they can delete unseen).
- Kill, installs, services, network changes, unknown programs and other writes in home
  now run.
- Also:
  - more read-only inspectors are known (`last`, `who`, `strings`, `apt-cache`,
    `dpkg -L`, ...);
  - a program given by path counts by its name only under the system bin folders
    (`/tmp/x/ls` was passing as `ls`);
  - every reason reads after "It", and backticks are not spoken.

**Evidence:** `tests/test_driver_in_nova.py` AutoMode (5 tests); the full suite.

**Alternatives rejected:**
- Asking once per task and then trusting the rest: a delete late in a task would go
  unasked.
- No questions at all: deletes and code writes are the owner's line.

**Undo:** `[driver] auto = false`.

**Open:** whether `kill` and `systemctl restart` running unasked turn out fine in a week
of use.

---

## 2026-12-05 — A terminal run becomes an automation; the live view shows the command (J3, second half)

**Status:** on `advancing_nova`; `linux-port` is unchanged.

**Was it broken?** Yes, in two ways. (1) Promotion asked "the current brain" to write
the automation from memory. With NVIDIA as the default, that brain can't write into
the repository without asking. It also has no `[[TASK]]` rule, so its requests were never
counted at all. (2) The live view showed `run command` with `command=wpctl get-vol…` as
its target. It never said whether the command worked, or that Nova was waiting for a yes.

**Decision:**
- The Terminal keeps each task's steps (with exit status and starting folder) by task
  id, taken from the task thread's name.
- A repeat or "remember that" after a terminal run writes
  `automations/pending/<type>.toml` straight from the commands that worked
  (`driver/promote.py`): no model turn, nothing recalled.
- New automation step `do = "command"`: policy-checked again at run time. A step that
  would need a yes stops, because nobody is there. Slot values go to bash as
  environment variables only.
- `outcome.is_act` and `is_check` understand it: a command that only reads
  (`policy.reads_only`) and saves its output is a check.
- No tag from the brain: the commands name the kind of request
  (`terminal_wpctl_set_volume`). The terminal rule also asks for the tag.
- Live view: the command's own text is the target. A `terminal` bus event marks how it
  ended (`exit 0`, `you said no`, `refused: …`), and "waiting for your yes to …" shows
  as the phase.

**Evidence:**
- Live, NVIDIA, "set the volume to 60 percent and tell me what it is now" (5.1 s):
  `wpctl set-volume … 60%` then `wpctl get-volume …`, both `exit 0` in the live view.
  The proposal took `{what}` for 60, has a check step, and the review passed it.
- "Which wifi am I connected to": NVIDIA gave no tag. The first slot rule also made
  "wifi" a slot inside `nmcli dev wifi`, so lone plain words are no longer slots.
- `tests/test_driver_promote.py` (28): reads_only, the proposal rules, slot quoting,
  values never run as code, write-root escape stopped, a proposal loaded and run from
  start to finish with a new value (verified), Terminal records, Watcher, Controller.
- Full suite 1,289 OK. Also fixed: `test_inbox` read the owner's real LinkedIn sign-in
  from `data/` and failed within 7 days of it lapsing. It is now patched out.

**Alternatives rejected:**
- Asking the brain to write the TOML: it has no write access without a yes, and it
  writes from memory.
- Having the brain call `nova driver` for the file: a second model and a second loop.
- Pasting values into the command with shell quoting: one quoting mistake and a song
  title becomes a command.

**Undo:** revert this commit. Without a terminal (`[driver] enabled = false`), promotion
takes the old path: a turn asked to write it.

**Open:** what "keep that automation" feels like for a `say "{out1}"` answer (raw
`wpctl` output, "Volume: 0.60"); a week of `nova usage` to compare escalations.

---

## 2026-12-05 — The online brains run commands themselves (J3, first half)

**Status:** on `advancing_nova`. Running live from that branch for the owner to test;
`linux-port` is unchanged.

**Was it broken?** Partly. The rules sent "running commands" to Claude, so "which
Wi-Fi am I on, how strong" either went to Claude (slow, costly) or failed with the free
brain's fixed tool list.

**Decision:**
- The chat brains get `run_command` in their core tools, and `toml_get`/`toml_set`
  when config or settings come up. They go straight into the existing tool loop rather
  than through a `use_terminal(task)` call: a second brain loop behind one tool would
  add a model round trip to every step and lose the conversation.
- Their delegate rule now keeps commands with the brain; Claude is for writing code
  and for what the terminal couldn't finish.
- Commands pass through the same policy as `nova driver`. One that needs a yes is asked
  through the question service, marked risky, so silence is a no.
- Writes in home are asked too, which is stricter than `nova driver`, where the working
  folder is free.

**Evidence:**
- Through the real NVIDIA brain with Nova's rules: "what's playing and what's my
  volume" used `now_playing` and `wpctl`, 7.7 s, correct (`Volume: 1.00` in the log).
- "Which Wi-Fi and how strong": one `nmcli` command, 8.0 s, correct.
- `tests/test_driver_in_nova.py`: 13 tests. Yes runs, no and silence don't, one shell
  per thread, offered only with a terminal, the rule rewritten. The full suite passes.

**Undo:** `[driver] enabled = false`, or revert the commit.

**Open:**
- Turning a run that worked into an automation in `automations/pending/` (promotion).
- Showing the running command in the live view.
- A week of `nova usage` to see fewer turns escalated to Claude.

---

## 2026-12-05 — The terminal driver core (J1)

**Status:** shipped on `advancing_nova`; not wired into the voice path yet (J3).

**Was it broken?** No. It's new. The free brains could only use the tools Nova lists.
Anything else ("which Wi-Fi am I on, and how full is the disk") went to Claude or
failed.

**Decision:** `assistant/driver/` lets an online brain work through one bash session
per task, with `run`, `read_file`, `edit_file`, `toml_get`, `toml_set` and `done`.
- Every command is classified first: run, ask or refuse (docs/driver.md has the
  table). A compound command is as strict as its strictest part.
- Secrets never reach the shell: their variables are removed from its environment, and
  any command naming `.env`, the token or key files is refused.
- Each run leaves a transcript in `data/driver/`.
- `nova driver "<task>"` runs it from a terminal.

Three changes from the J1 plan:
- **No tomlkit.** `tomledit.py` changes one `key = value` line in place, then checks
  that the result parses and reads back. That keeps every comment without adding a
  dependency. A value that spans several lines goes through `edit_file`.
- **Default brain is NVIDIA, not Groq.** Groq's server rejected gpt-oss-120b's final
  `done` call twice in a row (400 `tool_use_failed`). The driver now tells the brain
  once, then asks for a plain-words answer with no tools. Groq still answers
  correctly, in 23 s instead of 7.
- **Handover to Claude/agy, and questions by voice, move to J3.** J1 returns
  `stalled` or `max_steps` with the transcript, and asks its questions on the terminal.

**Evidence:**
- Free space in Downloads: NVIDIA, 4 steps, 6.9 s, correct.
- Volume, Wi-Fi and disk: NVIDIA, 7.7 s; Groq, 22.9 s after the fallback. Both correct.
- `release_hidden_minutes` to 15 on a copy of `config.toml`: Groq, 3.5 s, comment kept.
- `tests/test_driver.py`: 38 tests (policy table, session, TOML edits with the real
  `config.toml`, tools, and the loop with a scripted brain). The full suite passes.

**Alternatives rejected:** a container or bubblewrap sandbox. The driver has to reach
the real desktop (D-Bus, PipeWire, the GNOME extension). Driving the brains through
Claude Code headless would cost API money the owner doesn't have.

**Undo:** delete `assistant/driver/`, the `driver` branch in `main.py` and `[driver]`.

**Open:** J2 (desktop vocabulary and an eval set), J3 (the brains call the driver;
voice questions; handover), J4 (yesterday/today review).

---

## 2026-12-05 — An overlay session is one conversation about one screen

**Status:** shipped (the selection part takes effect at the next login).

**Was it broken?** Yes. Over Files the owner asked "how do i close the files", then "no
not that i want to know how do i close the file manager", then "point me to the button
dont close it just draw where to click". Nothing was ringed:
1. "files" stayed in the query and sank Close to 0.64, under CONFIDENT (0.74).
2. "how do i" mid-sentence matched no rule.
3. The follow-up went to the talk route (no tools, no screen) on another brain, as a
   bare sentence: "Which window or app are you looking at?".
4. The context quoted `pmap` output selected in a terminal earlier: PRIMARY is the last
   text highlighted anywhere.

**Decision:**
- `pointing.without_app` drops words naming the app in front ("the files", "file
  manager", "terminal") and how-to-show filler ("draw where to click") before matching;
  used by voice pointing, the `point_at` tool and `nova ui point`.
- Lead-ins are found mid-sentence; `point_at` also takes "point me to", "draw/show me
  where to click", "show me the X button".
- Overlay questions never take the talk route. Each carries the screen context plus
  the overlay's last 4 questions and answers (`OVERLAY_THREAD`), and "it" resolves to
  the last thing pointed at or asked about.
- A `point_at` tool rings a control without pressing it; the overlay prompt tells
  brains to use it instead of describing where to click.
- The GNOME extension (version 3) records which window made each PRIMARY selection and
  when; the overlay quotes PRIMARY only if it was made in the window in front, within
  10 minutes. Nova asks an extension below version 3 nothing new (an unknown method
  backs the whole bridge off), and keeps the old behaviour until the next login.

**Evidence:** against the live Files window, all three questions now pick "Close";
`nova ui point "close the terminal"` rings Close. `tests/test_overlay_thread.py`
(21 tests). 1,210 tests pass.

**Alternatives rejected:** a model to resolve every follow-up (the thread in the prompt
is enough, and costs nothing for the instant path).

**Undo:** revert the commit; extension `VERSION` back to 2.

**Open:** the brain answering an overlay follow-up can still differ from the first
one; with the thread in the prompt it no longer matters for "it". The visual processor
(Part K) covers apps with no accessibility tree.

---

## 2026-12-05 — An empty environment variable no longer hides a key in .env

**Status:** shipped.

**Was it broken?** Yes. 15 tests failed with "No Groq key: set GROQ_API_KEY in your
.env file". `~/.config/opencode/keys.env`, loaded by `.zshrc`, exports
`GROQ_API_KEY=""` and `OPENROUTER_API_KEY=""` as placeholders, so every terminal has both
set but empty. `load_env_file` used `os.environ.setdefault`, which keeps an existing
variable even when it is empty, so the real keys in `.env` were never read: anything
started from a terminal (`nova ...`, `main.py --text`, the test suite) ran with Groq and
OpenRouter switched off. The systemd service was not affected (no `.zshrc`). The tests'
own stub keys used `setdefault` too and lost the same way.

**Decision:** `load_env_file` treats a set-but-empty variable as unset; a non-empty one
still wins over `.env`. The five test files that stub a key do the same.

**Evidence:** with the empty variables, 1,168 of 1,183 passed before and 1,183 after;
without them, 1,183 both before and after. From a terminal, Groq and OpenRouter now
report "1 key" instead of none. `tests/test_env_file.py`.

**Alternatives rejected:** only editing keys.env (fixes this machine, not the next
tool that exports an empty placeholder).

**Undo:** revert the commit.

**Open:** keys.env should comment its placeholders out rather than export empty
strings; that file belongs to the opencode setup, outside this repo.

---

## 2026-12-05 — Hidden windows give their memory back

**Status:** shipped.

**Was it broken?** No, but widgets mode kept five WebKit processes, 1,024 MB, while only
the 60 px orb was on screen: the full canvas (hidden), the task panel (hidden), the
monitor (hidden by the owner), and the overlay pre-built 8 s after start. Each holds a
whole copy of the canvas, about 200 MB, visible or not.

**Decision:** `ui/shell.py` builds a widget window the first time it is shown and
releases anything hidden for `[ui] release_hidden_minutes` (default 10): the panel,
monitor and overlay are closed, the full canvas window (which keeps `webview.start`
running) only loses its page. The overlay is no longer pre-built. The orb never goes.
Releasing ends the window's WebKit process with `WebView.terminate_web_process()`
before `destroy()`: measured, pywebview's `destroy()` alone leaves the process running,
and loading an empty page frees nothing (324 -> 325 MB). Linux only.

**Evidence:** live Nova, widgets mode: 5 processes / 1,024 MB before, 1 / 200 MB after
start. Monitor shown 2 / 406 MB, hidden for 95 s with a 1-minute setting 1 / 206 MB,
shown again 2 / 412 MB and on screen. Canvas reopened after its process was ended:
+235 MB, the full window on screen. `tests/test_window_release.py` (9 tests).

**Alternatives rejected:** one window with every view in it (a large rewrite of the
widgets, and the transparent always-on-top widgets need their own windows); blanking
the page instead of ending the process (measured: frees nothing).

**Undo:** `[ui] release_hidden_minutes = 0` builds and keeps every window, as before.

**Open:** the first summon of the overlay after a release now builds it (about a second
on WebKitGTK). If that feels slow, a longer release time for the overlay alone.

---

## 2026-12-05 — AfterThought's MiniLM runs on onnxruntime, not PyTorch

**Status:** shipped.

**Was it broken?** No, but it was the largest avoidable cost in Nova's memory. Nova
measured 1.78 GB resident; PyTorch plus sentence-transformers, loaded only to run the
22M-parameter all-MiniLM-L6-v2, accounted for 479 MB of it.

**Decision:** `afterthought/embed.py` runs the model's official ONNX file
(`onnx/model.onnx` from its own Hugging Face repo) on onnxruntime, which voice ID already
loads, with the model's `tokenizer.json`: 256-token truncation, mean pooling over the
attention mask, L2 norm, exactly what sentence-transformers did. Files come from the HF
cache first, the network only if missing, as before. `make()` falls back to the hashing
embedder when onnxruntime, tokenizers or huggingface_hub is missing.

**Evidence:** on the 246 stored memories, old and new vectors for the same text have
cosine 1.000000 (min); 492 queries scored against the stored vectors differ by at most
0.000000, top-5 identical, top-1 identical except 5 ties between duplicate memories, and
no decision at the 0.55 / 0.65 thresholds changes. Measured cost on top of what Nova
already loads: 158 MB vs 479 MB. Load 0.3 s vs 2.9 s. Bulk encoding is slower (738 texts
8.5 s vs 5.6 s with 4 threads); a single query is milliseconds either way.
`tests/test_embed_onnx.py` pins the sentence-transformers output and checks torch is
never imported.

**Alternatives rejected:** fastembed (a new dependency for the same thing); exporting
the ONNX file ourselves (needs the `onnx` package; the repo already ships one); a
smaller model (would break every stored vector).

**Undo:** revert the commit and `pip install sentence-transformers` plus CPU torch.

**Open:** PyTorch is still installed in the venv (817 MB disk) until the owner confirms
Nova works without it; then `pip uninstall torch sentence-transformers`.

---

## 2026-11-14 — A fix to a live automation is judged on what it changes

**Status:** shipped.

**Was it broken?** Yes, seen by the owner in the Needs-you panel: "Keep it" was disabled
on the `minimize_window` and `play_song` fixes, with "Problem: the phrase 'minimize {app}'
is nearly all placeholders". Those phrases are the ones already in service; the proposals
only add a check (minimize) or replace the Spotify steps. The review was written for new
automations and refused anything containing them, so no fix to those files could ever be
kept. The owner kept the other seven B2 proposals the same afternoon; they are live.

**Decision.** `staging.waiting` subtracts the problems the live file of the same name
already has. Those are kept as `inherited` and no longer block. A new file with the same
phrase is still refused. The card says "Update X" for a fix and shows the first line of
the proposal's header (what it changes, what was verified) instead of "Save X as an
instant command".

**Evidence.** Two tests in `tests/test_macro_doctor.py` (a fix with an inherited phrase
can be kept; a new file with it cannot). Suite at 1165.

**Undo.** Revert the commit.

## 2026-11-14 — B2: the Linux audit of the automations, `nova macro doctor`, and two rules for music

**Status:** shipped (code); nine proposals in `automations/pending/` wait for the owner's
"keep that automation". Roadmap package B2.

**Was it broken?** Yes, in five places found by running the automations on this machine.

1. *Every GTK app Nova launched had accessibility switched off.* `main.py` sets
   `GTK_A11Y=none` and `NO_AT_BRIDGE=1` for Nova's own window, and every child process
   inherited them, so Nova could not click inside an app it had just opened (GNOME
   Calculator: "has no accessibility tree"). `paths.child_env` and a Gio launch context
   now take them back off; `main.py` records which ones it set, so values the owner set
   himself are kept.
2. *An app looked at the moment it started stayed invisible.* libatspi caches an
   application's windows and updates the list only from events a main loop would deliver.
   `a11y.frames` asks again when an app reports no windows, and a new window gets 3 s to
   publish its tree.
3. *YT Music reported failure when it worked.* Its check reads `ytmusic-player-bar
   .title`, which YT Music's page no longer shows, so the song played and an agent was
   called in to "finish" it.
4. *The calculator demo used Windows control names* ("Five", "Plus", "Equals",
   "CalculatorResults"). GNOME Calculator has `calc_5_button` and friends, and shows the
   sum as a history row whose labels read "5+3 = 8"; the Linux `read` now falls back to a
   row's child labels.
5. *Spotify's search link does nothing on Linux* (already known; the pending fix had
   never run). It ran today: "tum hi ho" played Arijit Singh – Tum Hi Ho (Remix), verified.

**Decision.**

- `nova macro doctor [name] [--live] [--pending]` (`assistant/automation/doctor.py`):
  static checks (review rules, unknown steps, Windows paths, Spotify search links,
  missing programs, keys that do not parse, a fallback that does not exist, no check
  after the last action), control lookup in running apps, and a live run that reports
  the B1 outcome. Anything that acts on the phone, or types a prompt or message into
  another app and presses Enter, is never run live. A shell process reaches the owner's
  Chrome through the running Nova (`extension.RemoteBridge`, the way `nova web` does),
  not a separate Playwright browser.
- New checks: `expect_media` (the player is playing a new title, compared with the run's
  start), `media` with `expect = "toggled"`, `expect_window` with `state = "minimized"`,
  and a `phone` step counts as its own check (the bridge answers or raises). `media` takes
  `player` and the explicit keys `play` and `pause`.
- The owner's two rules, given during the audit: **play without taking the screen**, and
  **never two players at once**. `player = "spotify" | "chromium"` pauses every other
  player that is playing before a song starts; the three live song files get it through
  `macros.PLAYERS` until their proposals are kept, so this rule is live now.
  `background = true` opens pages in a new background tab and puts the window that was
  in front back afterwards. Chrome starts sound only for a real click in a tab that is
  showing, so YT Music and YouTube still bring Chrome up for that moment.
- The extension's `open` gained `background` (always a new tab, never an existing one)
  and `reuse_host` (the owner's own tab for that site). Reloaded in Chrome through its
  own `reload` method.
- `automations/README.md` rewritten for Linux: AT-SPI, the extension, the key syntax,
  the outcome contract, the new keys and the doctor.

**Evidence, live, 2026-11-14.** Verified: open_website, wikipedia_search (6.6 s),
news_briefing (3.2 s), and the proposals media_keys, next_track, previous_track (MPRIS),
calculator_demo ("5+3 = 8"), minimize_window, play_song (8.5 s with a title),
play_on_yt_music (3 of 4 runs, about 5 s), play_on_youtube (23 s). Skipped by design:
antigravity_prompt, prompt_claude_app, phone_goodnight. `tests/test_macro_doctor.py`, 12
tests. Suite at 1163. The doctor reports 0 static problems across the 9 proposals; the
live folder still shows 15, which the proposals and B3 clear once kept.

**Tried and dropped.** *Starting a song in a hidden tab through Chrome's media controls
(MPRIS Play).* Chrome sends it to the tab that last had media, and it restarted the
owner's paused YouTube lecture; it was paused again at once. *Reusing a tab on the same
site for background pages.* For YouTube that tab was the owner's lecture.

**Undo.** Revert the commit; drop proposals with "drop that automation".

**Open.** Adverts: on the free tiers of YouTube and YT Music the first title can be an
advert, and that is what gets announced ("Desk Racer V10"). Spotify's `click_best` falls
back to the first result for genres and moods ("lofi beats" played a Bollywood song).
YT Music failed one run in four. The six Spotify repeat and shuffle files are left for
B3, which replaces them with one file that checks the button's state; on Linux repeat is
a checkbox named "Enable repeat" and shuffle is "Disable Shuffle for <track>".

## 2026-11-14 — B1: every automation ends verified, unverified or failed

**Status:** shipped. Roadmap package B1.

**Was it broken?** Yes. An automation succeeded when its last click did not raise. Of
the 20 live files, 6 can prove their result; the other 14 never look after acting, and 8
of those then say a success line nobody checked ("Repeating the playlist.", "Playing
{query}.").

**Decision.** `assistant/automation/outcome.py` and `MacroRunner._run`:

- An outcome with `state` verified, unverified or failed, the failing step and its
  label, the reason, the values saved and the steps completed. Verified needs a check
  that passed after the last acting step; an automation that changes nothing needs none.
- Checks: `wait_title` with `changed_from`, `wait_value`, `browser_wait`, `wait_window`,
  and three new ones: `media` with `expect = "playing" | "paused" | "changed"` (MPRIS,
  within 3 s), `expect_window` with `state = "open" | "closed" | "focused"`, and a `read` or
  `browser_read` that saves or compares what it read. A value read off the screen and
  then spoken ("Top story: {top}") is something seen. `wait_window` is counted because,
  after an `open`, the window appearing is the result.
- Unverified: a `say` step is replaced by the plain version ("I pressed Enable Shuffle,
  but I couldn't check that it worked."). An automation with no `say` stays quiet as
  before; the log and the canvas show it as unverified. Speaking "can't confirm" after
  every media key would add chatter until B2's checks arrive.
- Failed: the fallback runs as before. When an agent takes over, `handover_prompt` gives
  it the steps already done (with their results), the values, where it stopped and why,
  and what finished looks like: the automation's new optional `done` line, or its check
  steps named.
- `review.problems` refuses a proposal that acts but never checks, so the promotion loop
  cannot add another unprovable automation.

**Evidence.** `tests/test_macro_outcomes.py`, 9 tests: verified, unverified and its
spoken line, a media key verified through MPRIS and failing when the player does not
change, a failure rescued by the fallback ending verified, the hand-over prompt, review.
Five existing fixtures gained a check step, since the review now refuses them without
one. Suite at 1151.

**Alternatives rejected.** *Edit the 14 live files to add checks now.* Files under
`automations/` are changed only by the owner's "keep"; the checks go in as B2
proposals, each verified live first.

**Undo.** Revert the commit.

**Open.** The 14 unprovable automations stay unverified until B2. `expect_window` with
`focused` on Linux compares GNOME Shell's front window with the matched one, and has
not been run against a real window yet.

## 2026-11-14 — A7: four small interpretation fixes

**Status:** shipped. Roadmap package A7.

**Was it broken?** Yes, all four, from the service log.

1. *The loose matcher echoed a mishearing:* 'Did you mean "call of that open website on
   chrome"?'. `_ask_about` now says what the script does, from its description with the
   slots filled ("Did you mean: open Google Finance in Chrome?"), and does not ask at all
   when the guess shares fewer than two content words with what was said; the request
   then goes on as if there had been no guess.
2. *A tool call with an empty argument name failed:* "Wrong arguments for
   list_automations: got an unexpected keyword argument ''". `tools.call` drops empty
   keys and keys the tool's schema does not declare, and logs what it dropped.
3. *Two greetings:* "Hey Aakshant, good early morning…" at 01:09 and "Morning Aakshant,
   hope you're up…" at 01:41 on 2026-11-11 were two Nova processes, each greeting as if
   it were the first. Every restart greeted. `TodayService.greeted()` /
   `greeting_said()` keep `{greeted_day, greeted_part}` in `data/today_state.json`, and
   `App._say_greeting` stays quiet in a part of the day already greeted. A new part of
   the day, or a new day, greets again.
4. *Whisper hears names wrong* ("Karanojla", "Big Heiley", "Tera Didarva"). Its hint is
   now the profile's names, then the catalogue's Hindi closing verbs, the 30 most-used
   apps from the index, the last 30 songs and artists asked for (`data/played.json`,
   written whenever `media.play` runs), then English verbs, cut at 700 characters
   (`assistant/commands/hotwords.py`).

**Evidence.** `tests/test_interpretation_fixes.py`, 7 tests, including the 01:09/01:41
pair as a test case. Suite at 1142. After the restart, `data/today_state.json` holds
`greeted_day = 2026-11-14`, `greeted_part = morning`.

**Undo.** Revert the commit; `data/played.json` can be moved to the Trash.

**Open.** The hint's effect on transcription has not been measured. Seen while
checking item 3: the greeting written at 10:07 ran shell commands that read
`assistant/today/greeting.py` before answering. `App._compose` is meant to be one
tool-free turn on a free model, so whichever brain took it had tools. That is outside
A7 and belongs with B5 (one brain chain for errands).

## 2026-11-14 — A6: the golden utterance set, and the bugs it found on day one

**Status:** shipped. Roadmap package A6. Offline target met; the live model check is
blocked for now (see Open).

**Was it broken?** "Each and every kind of command" had no number. Building the set
showed eight real misreadings in the strict layer, all of them in the owner's own
history or one word away from it:

| Said | What happened | Cause |
|---|---|---|
| "pull up some news" | the news automation, topic "some" | `pull up {topic} news` took a filler word as the topic |
| "hide yourself" (said 4 times) | tried to minimise an app called "yourself" | `hide {app}` in `minimize_window` |
| "play in order" | searched Spotify for "in order" | `play_song`'s `play {query}` sorts before `spotify_shuffle_off` |
| "open the documents" | opened the reader window | `show_reader` matched "the document" as a prefix |
| "put this song on repeat", "show it in files", "open its folder" | the reader window | the same rule, unanchored |
| "What's the status?" | an agent turn | no status rule for that wording |
| "Display yourself, Nova," | nothing | a comma after the name stopped the wake word being stripped |
| "open bluetooth settings" | a file search | "open X" only deferred to sites, not to other frames |

**Decision.**

- `tests/data/utterances.jsonl`, 327 lines: 139 of the owner's wordings from
  `data/history.db` (phone numbers replaced with 555 numbers, other people's names
  left out), every automation's phrases, 26 Hinglish lines, the 120 per-family
  rewordings, 21 lines written for the live model (34 model lines with the history ones), 5
  side-conversation lines.
- `assistant/commands/evaluate.py` reads a sentence offline in the controller's order;
  `tests/test_golden_utterances.py` holds strict and rules lines to 95%, allows at most
  one agent or conversation line to be taken as a command, and runs the
  side-conversation lines through addressing. `nova commands eval` runs the model lines
  live and prints accuracy per family.
- Fixes: a captured value made only of filler ("some", "it", "yourself") is no value
  (`macros._only_filler`); the automation whose phrase says most of the sentence in its
  own words wins (`service.best_match`), the earlier file only on a tie; `show_reader`
  anchored at the end; "what's the status"; edge punctuation stripped before the wake
  word; "actually" and "I said" are filler for matching (corrections still read them
  from the words as said); "open X" defers to any frame more precise than a file
  search; "open X and open Y in it" is left for an agent; an app slot is never a browser
  tab; "show yourself" / "hide yourself" (`nova.show_self`, new `nova.hide_self`
  through `App.hide_canvas`); `google finance` in the sites table.
- `.gitignore`: `!tests/data/`, because `data/` also matched the test data folder.

**Evidence.** Offline: 261 of 261 strict and rules lines, 0 of 37 agent or conversation
lines taken as commands. Replaying history through the filler rule changed five
requests, all five fixes above; the specificity rule changed none of the past requests.
Suite at 1135.

**Undo.** Revert the commit.

**Open.** The live model eval could not run: Groq's daily token cap for
`openai/gpt-oss-120b` was reached (199,003 of 200,000 tokens on the shared key), so
every call returned 429. Each frame call asks for about 1,060 tokens against that cap;
the old act-or-talk call asked for about 600. Run `nova commands eval` when the window
rolls over; the done check is 90% on the model lines.

## 2026-11-14 — A5: follow-ups, corrections and compound commands

**Status:** shipped. Roadmap package A5.

**Was it broken?** Yes. "Play it again" reached the strict `play {query}` phrase and
searched Spotify for a song called "it again". "No, I meant YouTube" was a new request
with no idea what it corrected. "Pause the music and open github.com" went to an agent
whole, or worse, matched `play {query}` greedily when it started with "play".

**Decision.** `assistant/commands/followup.py`, tried in `Controller.handle` before the
strict matchers:

- *References:* "it", "that", "this one", "him", "the same" are replaced by the last app,
  site, file, track or person named in the last 10 minutes, and the sentence is parsed
  again; "do that again" and "again" repeat the last command. Strict phrases now record
  the frame they stand for (`Catalogue.by_executor`), so this works after "play tum hi
  ho" said the old way too.
- *Corrections:* "no I meant / I said / not that / actually / change it to / instead"
  within 20 s of a command. X is parsed as a whole command first, then as the choice it
  spells, then as the main text value. A reaction ("actually, that's great"), anything
  over four words, or a pointing word is not a correction. A wrongly opened app is
  closed before the right one opens; nothing else has an undo, and the new command
  supersedes the old one.
- *Compound commands:* split on "and then", "then", "and" only when every part parses
  by rules, none needs an agent, and no free value is over six words. A part that started
  an automation holds the next one until `macro_done`; a failure stops the rest and says
  so.
- New actions `apps.close` and `apps.switch`, through the GNOME Shell extension's
  `Close` and `Activate`; `media.next` takes "another one" and "something else".
- The shared normaliser keeps one copy of a sentence Whisper heard twice ("X, Nova, X"),
  which the history replay showed splitting into three commands.

**Evidence.** `tests/test_followups.py` (15 tests, each behaviour with a negative: a
correction after 60 s is new, "salt and pepper" is not split, a part needing an agent
keeps the sentence whole, a failed first part stops the second). A replay of the 565
distinct past requests split exactly one, the doubled YouTube sentence, and it now splits
into the right two parts. Suite at 1131.

**Alternatives rejected.** *Treat "no, X" alone as a correction.* "No, the other one" is
the file-picking intent, and "no" opens too many ordinary replies. *"Not X, Y" as a
correction form.* "Not bad at all" would have replayed the last song as "at all".

**Undo.** Revert the commit.

**Open.** Not tried by voice. Ordinal answers ("the second one") still go through
`clarify.interpret`, unchanged, and A4's questions use it.

## 2026-11-14 — A4: values filled the way a person would, one question with options at most

**Status:** shipped. Roadmap package A4.

**Was it broken?** Yes. The service log has "Open latest news pages — I tried to open a
news page in Chrome but need the site name or URL. Which news site…" and "Got it—what do
you want to listen to right now?". "Open the news" matched the strict file-opening
intent, the file search found nothing, and an agent asked an open question.

**Decision.** `assistant/commands/resolve.py`, run by `FrameRunner` before every frame:

- a missing required value takes the same action's value from the last 10 minutes
  ("loop" after "loop this song");
- still missing: one question through `ClarifyService.ask` with two to four concrete
  options, likeliest first (what was used last, then the default, then the values), so
  a timeout picks the likeliest. A free value with fewer than two real options is not
  asked about; the request goes to an agent whole, as before;
- `bare` words in `commands.toml` name an action without its value ("loop", "volume",
  "torch", "switch brain"), and `asks.<slot>` is its question;
- sites: `[commands.sites]`, an address, or the top web result for the name
  (`agents/web.py`, off the work loop; DuckDuckGo's first-result redirect if the search
  fails);
- "open X" where X is a site in the table or an address now opens the site before the
  file search runs.

Defaults and `when_missing` ("play" means resume) were already applied by A3's parser.

**Evidence.** `tests/test_slot_resolvers.py` (10 tests: the sites table, an address, a
name alone; play resumes; the 10-minute memory and its expiry; one question with 2–4
options; no question for a free value with nothing to offer; an answer that runs the
frame). Replaying past "open ..." requests changed exactly one: "open
kaiketutech.online" now opens the site instead of searching files for it. Suite at 1115.

**Alternatives rejected.** *`calendar` and `mail` in the default sites table.* "Open
calendar" may mean the desktop app; only names that can only be websites are listed.
*Resolve apps, paths and people here.* Their executors (`open_item`, `find_item`, the
phone's contact lookup) already resolve them, and doing it twice would disagree.

**Undo.** Revert the commit; `[commands.sites]` can be emptied on its own.

**Open.** The spoken question and answer have not been tried by voice.

## 2026-11-14 — A3: command frames, an action and its values instead of a phrase

**Status:** shipped. Roadmap package A3. Its done check (the golden set at target, a
week of `data/routes.json` showing `frame` taking former agent turns) is still open.

**Was it broken?** Not broken; the wrong shape. Nova matched phrases. Six automation
files were one command with one slot (repeat and shuffle modes), "open_website" opened
one site for four phrasings, and the promotion counter split one job across names
(`check_gmail_important` 3, `scan_gmail_important` 3, `gmail_triage` 1), so none
reached the three repeats that earn an automation.

**Decision.**

- `commands.toml` at the repo root: 51 actions in 12 families, each with verbs, Hindi
  verbs that close a sentence ("laga do", "band karo"), forms with `{slot}`s, typed
  slots (choice, text, site, person, ...), and `run` pointing only at executors that
  already exist. A test fails if an action names one that does not.
- `assistant/commands/parse.py` reads a frame by rules. Patterns score one point per
  literal word and half per constrained slot; a tie between two actions returns None.
- `assistant/commands/model.py` replaces the two model calls (act or talk, then which
  script) with one that answers both, grounded in the catalogue. Every answer is checked
  in code: unknown action, invented slot, a choice that is not a value, a text value
  whose words were not said, and a risky or person action without its own verb are all
  refused.
- `assistant/commands/run.py` runs a frame through its automation (by file stem, with the
  slots as its values), intent handler, local command or an agent. Calls and texts go
  through the same handlers that confirm first. New local commands: play and pause as
  two states (MPRIS), volume up, down, mute and unmute (wpctl), open a site, web search,
  a GNOME settings page.
- `Controller.handle`: frames by rules after strict intents and before the act-or-talk
  judgement; the model's frame after it. A command frame now counts as being said to
  Nova (A1), except risky and agent-run ones.
- `[commands] sites` in `config.toml`: "open the news", "pull up finance".
- Task types are counted by action (`PromotionStore`); `nova commands migrate` merged
  `data/task_frequency.json` from 47 types to 34, with a backup beside it. The usage
  ledger keeps raw names, because it matches them against automation file names.
- `routes.py`: `frame` is free, and so is `agent:nvidia`, which was missing from the
  free brains and made the measured free share read low.
- `nova commands parse "..."` and `nova commands list` for looking at it from a shell.

**Evidence.** `tests/test_command_frames.py`: every catalogue example; ten owner-style
rewordings for each of the 12 families; 14 sentences that must not become commands
(the complaint "you haven't told me proper news", "listen to me", "more", a bare name);
the model checks; alias merging; the runner. Replaying the 565 distinct past requests
in `data/history.db` turned up two false readings, which were fixed before shipping:
"no I want you to understand that you haven't told me proper news" read as a news
topic (free slots now take `max_words`), and "can you listen to me" read as "play me"
(a slot that only points, "me", "it", "that", never fills). Suite at 1105 passing.

**Alternatives rejected.** *Remove the loose matcher now.* The roadmap keeps it until
the golden set (A6) shows frames catch everything it did. *Put the canonical name in
`extract_task`.* It broke the usage report's link between task types and automation
files. *Plan mode for "plan my trip".* That sentence never entered plan mode before;
`work.plan` runs an agent, as before.

**Undo.** `[commands] enabled = false` (rules and model), or `model = false` for rules
only. The count migration's backup is `data/task_frequency.before-frames.json`.

**Open.** Not yet tried by voice. After the merge, `mail_check` stands at 8 repeats and
is not promoted, so the next mail turn will start the promotion flow, a background turn
that proposes `automations/pending/mail_check.toml` for the owner to keep or drop. The
free model's frame answers have only been tested against stubbed replies here; the live
check is `nova commands eval` (package A6).

## 2026-11-14 — A2: one normaliser for every matcher

**Status:** shipped. Roadmap package A2.

**Was it broken?** Yes, in small ways that added up. Four layers cleaned a sentence four
ways: `macros._normalize` plus its own filler list, `intents.normalize`, the act-or-talk
rules' `_clean`, and the loose matcher's tokens. None removed trailing politeness, so
"pull up some news for me" reached the news intent with the topic "me", and "open X for
me" searched for a file called "X for me".

**Decision.** `assistant/normalise.py`: `normalise(text) -> Normalised(text, cased,
removed, raw)`. It strips the wake word at either end, leading politeness, trailing
politeness ("for me", "right now", "na", "yaar", "bhai"), and the punctuation Whisper
adds. It never empties a sentence. `text` is the lowercase form for phrase matchers;
`cased` keeps the speaker's capitals and inner punctuation for intent arguments (a text
message body). `Controller.handle` calls it once and passes the result to the automation
matcher, `match_intent` and the loose matcher; the words as said still go to the
transcript and to any agent. `intents.normalize`, `understanding._clean` and the macro
matcher are now thin calls into it. `understanding._clean` strips only the name, because
"can you" is the evidence its direct-address rule reads.

`yes_or_no` checks the words as said after the cleaned form, because a trailing "now"
is removed and "not now" must still be a no.

**Evidence.** `tests/test_normalise.py` (a 30-pair table, idempotence, both matchers).
Replayed the 1,083 distinct requests in `data/history.db` through the old and new intent
matching: 0 intent changes, 4 argument changes, all of them fixes (the two "news for me"
topics, two "open ... for me/please" targets). Suite at 1089 passing.

**Undo.** Revert the commit.

**Open.** `matching.tokens` keeps its own word-level filler list. That list is a stop-word
list for similarity scoring, a different job from this one.

## 2026-11-14 — A1: direct questions are Nova's, a misheard name counts, nothing is dropped silently

**Status:** shipped. Roadmap package A1.

**Was it broken?** Yes. On 2026-11-10 the owner asked Nova four things in a row and all
four were logged "(not for me)": "Are you connected to the internet?", "Noa, are you
connected to the internet?", "Do you understand my voice?", "and then who I am talking
to if it is not for you". Two causes: "Noa" is not a spelling `names_wake_word` accepted,
and no rule in `understanding.by_rules` called a question put to "you" a request, so the
free model's or the lean's verdict decided, and neither reached the 0.75 bar.

**Decision.**

- `addressing.misheard_name`: with the owner's voice already verified, a first or last
  word one edit from the wake word ("noa", "novo") counts as the name. Strangers still
  have to say it properly. "Nora" and "now" are excluded by name.
- `wake_aliases = ["noa", "noah"]` in `config.toml`.
- `understanding.by_rules` marks a sentence opening with a second-person question or
  request ("are you", "can you", "do you", "tell me", "what's", "how do I") as act at 0.8,
  noted `direct address`.
- `addressing.SideConversation`: three not-for-me lines inside 120 s means the owner is
  talking to someone else, and the direct-address rule stands down until it passes.
- A rejected sentence is kept for 30 s. The canvas shows it as a chip for 8 s, and "that
  was for you" (new intent `that_was_for_you`, also the chip's button) replays it as
  addressed.
- Every addressing decision on speech goes to `data/addressing.jsonl` with the rule that
  decided and the voice score. A replay is appended as its own line naming the earlier
  id (append-only, folded together by `AddressingLog.load`), not an in-place rewrite.

**Evidence.** 10 tests in `tests/test_addressing.py`, covering the four log lines, the
same lines during a call, "noa" from a known and an unknown voice, and replay once and
only within 30 s. Suite at 1083 passing. The service restarted cleanly.

**Alternatives rejected.** *Accept every owner sentence without the wake word.* The same
log shows a long phone call correctly ignored. *Lower the act-confidence bar.* That
would let all of the model's guesses through, not only questions to Nova.

**Undo.** `wake_aliases = []`, `addressing_log = ""`; revert the commit for the rules.

**Open.** Not yet tried by voice. The roadmap's done check is a week of
`data/addressing.jsonl` with no replayed lines the rules should have caught. The side
conversation counter does not yet use the situation snapshot's `in_call` (package D1).

## 2026-11-13 — Three fixes from the first live conversation after barge-in

**Status:** shipped. The larger conversation work is specified as Part I of
`docs/jarvis_roadmap.md`.

**Was it broken?** Yes, all three, seen in the service log between 22:52 and 23:22.

1. *"Ok, stop now!" stopped Nova and then Nova started again.* Barge-in itself worked.
   The sentence then scored 0.28 against the voiceprint, was dropped as "not your
   voice", and the false-alarm path resumed the reply. Fix: a stop phrase from any voice
   keeps Nova quiet (`MicrophoneListener._false_alarm`). Being told to be quiet needs no
   proof of identity; the worst a stranger can do with it is silence Nova. Also,
   "ok, stop now" matched no intent: `stop_speaking` now takes a leading "ok / please /
   Nova" and a closed list of tails ("now", "talking", "please"), so "stop the music"
   is still a media command.
2. *"Okay, now I'll re-learn my voice" was ignored, then answered as a question about
   voice cloning.* `voice_enrol` only matched the bare imperative "learn my voice". It
   now accepts "re-learn", "relearn", "retrain", "update", and the statement forms
   ("I'll…", "let me…").
3. *`recall_memory` raised `NameError: datetime` on every call*, and the model told the
   owner "the memory tool is throwing an error". A missing import in
   `agents/tools.py`.

**Evidence.** Seven new tests in `tests/test_barge_in.py`; suite at 1073 passing.

**Not fixed here, on purpose.** Any interruption other than "stop" still meets the same
low score on short sentences. Lowering the voice bar for all barge-in speech would let
anyone in the room give commands by talking over Nova. The proper fix is the
"second proof" rule in packages H2 and I3.

**Undo.** Revert the commit; no setting is involved.

## 2026-11-13 — The voice threshold stays at 0.40; noise gets its own fix

**Status:** no setting changed. The fix is specified as package H2 in
`docs/jarvis_roadmap.md`.

**Was it broken?** Partly. The owner expects his score to fall in a noisy room and wants
to be recognised anyway. The log cannot yet show that fall, because it records no noise
level. What it does show: a voiceprint enrolled on Windows on 2026-10-08 (its samples
agreed at 0.85) against live speech that now averages 0.59, and 0.51 on sentences under
two seconds.

**Decision.** Keep `[voice_id] threshold = 0.40`. A two-group fit to the 1008 utterances
logged since the Linux move puts the owner at a mean of 0.59 and other voices at 0.18;
at 0.40 the owner is wrongly ignored about 4.5% of the time and another voice is let in
about 5.7%, which is where the two errors meet. At 0.35 the owner gains three points and
other voices double to 11%. So noise is not answered by a lower number: H2 records the
noise level, enrols voiceprints in more than one condition, scores only the speech, and
lowers the bar in noise only when the wake word or a recent strong match also vouches
for the speaker.

**Evidence.** `data/voice_scores.jsonl`, lines from 2026-11-05 on; Table 7 in the
roadmap. The percentages are estimates from the shape of the scores, not from labelled
speakers.

**Undo.** Nothing to undo.

**Open.** Everything in H2. The first step (logging the noise level) is what turns the
owner's expectation into a measurement.

## 2026-11-13 — The creator is named to anyone and confirmed only by voice

**Status:** shipped, live. Creator voiceprint recorded on this machine the same day.

**Was it broken?** Yes, in two ways. Nova never named the person who created it: "who
created you" answered with the company alone. And nothing stopped it agreeing with a
false claim: "I created you" matched no intent, so it went to a model, and a model
agrees with whoever is talking to it.

**Decision.**

- `[assistant] creator = "Aakshant Kumar"`. "Who created you?" now answers "Aakshant
  Kumar created me, at Kaiketsu Tech", from fixed text, to anyone.
- A new strict intent, `creator_claim`, takes "I created you", "am I your creator",
  "who am I" and their variants away from the models. The answer is one of five fixed
  sentences (`assistant/persona/creator.py`), chosen by the speaker's voice against a
  separate creator voiceprint (`CreatorVoice` in `audio/voiceid.py`,
  `data/creator_voice.json`).
- That file is made only from a shell (`nova creator enrol`) and lives under `data/`,
  which is never committed or shipped. A copy of Nova without it says it cannot confirm
  a creator for anyone. That is how "only my instance says yes" is enforced.
- Every brain's character prompt gets one line: who created Nova, and that a claim is
  checked by voice, not settled by the model.

**Evidence.** 15 tests in `tests/test_creator.py`; suite at 1069 passing. From the last
300 lines of `data/voice_scores.jsonl`: the creator's accepted utterances have a median
score of 0.53; 63% are at 0.50 or better, and 25% of those under two seconds.

**Alternatives rejected.**

- *Use the owner's voiceprint as the creator's.* Then every installation's owner would be
  told "yes, you created me".
- *Two answers, yes or no, at 0.50.* By the numbers above, the creator himself would be
  told "that isn't his voice" about a third of the time. A middle answer asks for a full
  sentence instead of guessing.
- *Let the model handle it with a prompt rule alone.* A prompt argues with a model; it
  does not bind it. The rule is there only for wordings the intent misses.
- *Put the name in the profile instead of `config.toml`.* The profile holds personal
  details and is per user; who created the product is a fact about the product, like
  `maker`, and belongs beside it.

**Undo.** Remove `creator` from `[assistant]` to drop the name; move
`data/creator_voice.json` to the Trash and Nova confirms no one.

**Open.** The voiceprint dates from Windows (2026-10-08) and scores low on short
sentences; enrolling again on this machine should fix that. No liveness check: a
recording of the creator would pass. The file is a guard on what Nova says, not proof of
authorship; see H1 in `docs/jarvis_roadmap.md`.

## 2026-11-13 — Barge-in: Nova can be interrupted by voice

**Status:** shipped (commit `4388f97`), on by default, live in the running service.

**Was it broken?** Not broken; missing, and the gap was by design. The microphone was
half-duplex: while Nova spoke, `microphone.py` threw away everything it recorded,
because that audio was Nova's own voice. The only ways to stop a long reply were the
keyboard or waiting. A session on 2026-11-09 had already fixed three "stuck" handoffs
between microphone and speaker, all caused by the same root problem: the microphone
cannot tell Nova's voice from the user's.

**Decision.** Three parts:

1. *A second microphone stream with the speakers' sound removed.* PipeWire ships
   WebRTC's echo canceller. Nova runs it in a PipeWire process of its own
   (`pipewire -c $XDG_RUNTIME_DIR/nova/echo-cancel.conf`), in monitor mode, so everything
   the laptop plays is subtracted. Code: `EchoCancelledMicrophone` in
   `assistant/linux/audio.py`.
2. *A speech detector on that stream, only while Nova talks.* Silero VAD, the model
   faster-whisper already ships. 250 ms of sustained speech above a loudness floor
   counts as an interruption. Code: `assistant/audio/vad.py`,
   `MicrophoneListener._watch_for_interruption`.
3. *A way back from a false alarm.* If the interruption turns out to be noise or someone
   else's voice, Nova carries on from the sentence it was cut in
   (`Speaker.interrupt` / `Speaker.resume`), and that reply cannot be interrupted again.

**Evidence.** Measured on the built-in speaker and microphone, playing Nova's cached
lines at normal volume:

| Stream | Level of Nova's voice (RMS) | Frames the detector called speech |
|---|---|---|
| Plain microphone | 196–240 | 11–29% (64% in one run) |
| Echo-cancelled, noise suppression on | 3–5 (35 dB less) | 0% |
| Echo-cancelled, noise suppression off | 26–100 (10–15 dB less) | 0–4% |

After the restart the default microphone was unchanged, the log shows "Barge-in is on",
and the startup greeting did not trip a false alarm. 13 tests in
`tests/test_barge_in.py`; the suite is at 1054 passing.

**Alternatives rejected.**

- *Use the echo-cancelled stream for all listening.* Simpler, but its noise suppression
  changes how a voice sounds, and the voiceprint was enrolled on the plain microphone.
  If the owner's score dropped below the bar, Nova would stop hearing its owner at all.
  So ordinary listening stays on the plain stream, and the cancelled one is used only
  while Nova talks.
- *Turn noise suppression off to keep the voice natural.* The measurement above: the
  echo reduction falls from 35 dB to 10–15 dB.
- *Load the echo canceller into the system's PipeWire (`pactl load-module`, or a drop-in
  config).* It would outlive Nova and could become other apps' default input. A private
  process dies with Nova and changes no setting.
- *Loudness alone as the trigger.* Cannot tell speech from a door or from residual echo.
- *No recovery from a false alarm.* Then every cough ends a reply for good, and barge-in
  is worse than not having it.

**Undo.** `[speech] barge_in = false` in `config.toml`, then restart. Any failure to
start the canceller already falls back to the old behaviour and says so in the log.

**Open.**

- Nobody has spoken over Nova yet. Whether the owner's voice comes through the cancelled
  stream loud enough (the floor is RMS 80) needs one live try.
- When voice ID is not enrolled and no wake word is said, an interruption stops Nova and
  then Nova resumes. That is deliberate (otherwise anyone in the room gives commands),
  but it may feel odd.
- Where a cut-off line resumes is a guess from speaking rate (13 characters a second),
  leaning early.

## 2026-11-13 — The Linux port committed in nine grouped commits

**Status:** shipped (`6e9c559` … `ae58231` on `linux-port`).

**Was it broken?** Yes, as a process risk. 122 modified and 91 untracked files had been
uncommitted since 2026-11-09, including all of `assistant/linux/`, `permissions.py`,
`research/`, `mail/` and `clarify/`. One bad checkout would have lost the port.

**Decision.** Commit by area: Linux desktop layer, audio, window and canvas, automation
and pointing, agents and research, clarify and mail, controller and wiring, docs, built
canvas. The pieces import each other, so the intermediate commits are not each a working
tree; the suite was green before the first and after the last.

**Left out on purpose:** `docs/Aakshant_Kumar_ML_Resume_v2.pdf` (personal, unrelated to
the port), `.impeccable/review/*.png` (screenshots that may show personal content) and
`automations/pending/play_song.toml` (a proposal still waiting for "keep that
automation").

## 2026-11-13 — The built canvas stays in git

**Status:** kept as it was.

**Was it broken?** No. A review the same day suggested untracking
`assistant/ui/canvas_dist/`. That was wrong: the README promises a fresh clone needs no
Node, and `packaging/nova.spec` bundles the folder. The cost is one noisy commit per
rebuild, which is cheaper than a clone that cannot start.

## 2026-12-21 — A downloaded Windows copy clears its own download mark

**Status:** written; not yet run on Windows.

**Was it broken?** Yes, badly. `Nova.exe` from the 0.1.1 zip stopped at start with "Failed
to resolve Python.Runtime.Loader.Initialize". Explorer copies the zip's "from the internet"
mark (Zone.Identifier) onto every file it extracts, and .NET Framework refuses to load a
marked DLL. The release check missed it twice over: it started Nova with `--text`, which
opens no window, and its copy was never downloaded, so nothing was marked.

**Decision.** Before pywebview loads, the packaged Windows build removes the mark from the
DLLs in its own `pythonnet`, `clr_loader` and `webview` folders (`windows/nova_windows/unblock.py`).
The release workflow now marks the DLLs itself, opens the window, and fails if WebView2
never starts.

**Not chosen:** telling people to press Unblock before extracting (nobody reads that until
it has failed), or an installer (worth having with code signing, too much for this fix).

## 2026-12-23 — Windows and Linux each have their own folder

**Status:** written, and checked on Linux; not yet run on Windows.

**Was it broken?** In places, and nobody could say where. Platform checks were spread
through some forty shared files, so each fix for one system could miss the other. On Linux,
stopping a project's preview server called Windows' `taskkill`, and an app link from a web
page called `os.startfile`; both fail there. On Windows, opening a finished report, opening
a file from the canvas, resuming a coding session and showing a local file in Chrome ran
Linux commands.

**Decision.** Each system has its own folder at the top of the repository, `windows/` and
`linux/`: its Python (`nova_windows`, `nova_linux`, with the same module and function names),
automations, requirements, packaging and tests. The shared program stays in `assistant/`,
and `assistant/host.py` is the only file that asks which system this is. Each download holds
the shared program and one of the two folders; both build scripts stop if they find the other. Each side lists what it does in `features.py`; the shared code asks
that list before using a feature, and `nova features` and docs/platforms.md print it.

**Second pass, the same day** (owner: "nothing should be shared except for core"). These had
stayed in the shared part though only one system could use them: the bash terminal and its
command rules (now `linux/nova_linux/driver/`, reached as `host.driver`), the fallback
ladders (`<system>/ladders.toml`), sections 1 to 9 of AGENTS.md (`<system>/AGENTS.md`), and
the wording of a few tool descriptions and messages. The Windows ladders and notes are the
last ones used there, from git. What the terminal had that isn't about bash stayed shared:
`agents/brain.py`, `agents/current.py`, `tomledit.py` and `secrets_guard.mentions_secret`.

**Not chosen:** two folders inside `assistant/` (the first version, the same day): tidy code,
but both systems still shipped in both downloads (owner). Two repositories or two branches:
every shared fix would have to be made twice.

**Automations:** Spotify, Calculator, the Claude app and Antigravity differ per system, so
they moved to `<system>/automations/`; the Windows ones are the last versions that ran there,
from git. Nova loads its system's folder as well as `automations/`, where a file of the same
name wins, so a fix the owner keeps still replaces the original.

**Behaviour that changed:** the calls above now use the system's own. Every agent session now
gets its own system's quick reference, also inside this repository, where AGENTS.md no longer
holds it. On Linux "show it in the folder" says Files, not File Explorer, and brainstorm
recaps go to the Documents folder the system names. `[ladders] file` is empty by default; an
old value that names the moved file still works. The Windows build now ships `commands.toml`,
which it had been missing. macOS, which had a few leftover
branches and never a working version, now stops at start and says so.

**Evidence:** `tests/test_platforms.py` (no platform check outside `host.py`, neither side
imports the other, both offer what the shared code calls, the page matches the list). Every
Windows module is loaded on Linux by the tests; what it does there is unverified.

**Open:** a run on Windows, by the release workflow or by hand.
