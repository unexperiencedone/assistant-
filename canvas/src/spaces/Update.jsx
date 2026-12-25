import { useState } from "react";
import { postJSON } from "./api.js";

/** A newer stable Nova is out (assistant/updates.py). Never installs by itself. */
export default function Update({ release }) {
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  if (!release?.version) return null;
  const act = async (action) => {
    setBusy(true);
    const answer = await postJSON("/api/update", { action }).catch(() => ({ ok: false }));
    setBusy(false);
    setSaid(answer.ok ? "" : answer.said || "That didn't work. Try again.");
  };
  return (
    <section className="m-update" role="status" aria-labelledby="update-name">
      <h2 id="update-name">Nova {release.version} is ready</h2>
      <p className="have">You have {release.current}. Your settings, keys and history stay.</p>
      {release.notes?.length ? <ul>{release.notes.map((note) => <li key={note}>{note}</li>)}</ul> : null}
      <div className="acts">
        <button type="button" className="m-btn spot" disabled={busy} onClick={() => act("get")}>Get it</button>
        <button type="button" className="m-btn" disabled={busy} onClick={() => act("notes")}>What's new</button>
        <button type="button" className="m-btn" disabled={busy} onClick={() => act("later")}>Later</button>
      </div>
      <button type="button" className="skip-it" disabled={busy} onClick={() => act("skip")}>Skip this version</button>
      {said ? <p className="said-so">{said}</p> : null}
    </section>
  );
}
