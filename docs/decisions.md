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
