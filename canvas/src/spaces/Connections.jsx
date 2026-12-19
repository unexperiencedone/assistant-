import { useCallback, useEffect, useState } from "react";
import { getJSON, postJSON } from "./api.js";

// Connections: one ledger for everything Nova is plugged into. Accounts it reads, social
// apps it may read and post to, the brains it thinks with, its voice. Every row answers the
// same three questions: is it connected, what does Nova take from it, what may Nova do there.
// Keys are tried before they are kept and never shown again (assistant/connections.py);
// social apps are reached through the owner's own Chrome (assistant/social).

function KeyForm({ row, busy, onSave, onRemove }) {
  const [key, setKey] = useState("");
  const [confirm, setConfirm] = useState(false);
  return (
    <div className="m-conn-acts">
      <form
        className="m-conn-key"
        onSubmit={(event) => {
          event.preventDefault();
          if (key.trim()) onSave(key).then((ok) => ok && setKey(""));
        }}
      >
        <input
          type="password"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder={row.connected ? `Paste a new one to replace it` : `Paste it here`}
          aria-label={`${row.name} key or address`}
          autoComplete="off"
          spellCheck={false}
        />
        <button type="submit" className={`m-btn${row.connected ? "" : " spot"}`} disabled={busy || !key.trim()}>
          {busy ? "Trying it…" : row.connected ? "Replace" : "Connect"}
        </button>
      </form>
      {row.link ? (
        <a className="m-btn" href={row.link} target="_blank" rel="noreferrer">
          Where to get it
        </a>
      ) : null}
      {row.connected ? (
        confirm ? (
          <button type="button" className="m-btn" disabled={busy} onClick={() => onRemove().then(() => setConfirm(false))}>
            Yes, disconnect {row.name}
          </button>
        ) : (
          <button type="button" className="m-btn" disabled={busy} onClick={() => setConfirm(true)}>
            Disconnect
          </button>
        )
      ) : null}
    </div>
  );
}

function Switch({ on, label, disabled, onChange }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} className="m-switch" disabled={disabled} onClick={() => onChange(!on)}>
      <span aria-hidden="true">{on ? "On" : "Off"}</span>
    </button>
  );
}

const ago = (at) => {
  if (!at) return "not looked at yet";
  const minutes = Math.max(0, Math.round((Date.now() / 1000 - at) / 60));
  return minutes < 2 ? "read just now" : minutes < 90 ? `read ${minutes} min ago` : `read ${Math.round(minutes / 60)} h ago`;
};

function Row({ id, name, on, state, children, side, said, open }) {
  return (
    <li className={`m-ledger-row${on ? " on" : ""}`}>
      <div className="who">
        <h4 id={`conn-${id}`}>{name}</h4>
        <p className="state">{state}</p>
      </div>
      <div className="what">{children}</div>
      <div className="side">{side}</div>
      {open}
      {said ? (
        <p className="m-said-back" role="status">
          {said}
        </p>
      ) : null}
    </li>
  );
}

export default function Connections() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [said, setSaid] = useState({});
  const [open, setOpen] = useState("");

  const load = useCallback((refresh = false) => {
    return getJSON(`/api/connections${refresh ? "?refresh=1" : ""}`)
      .then((d) => (setData(d), setError("")))
      .catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    load(true);
  }, [load]);

  // Sign-in checks run in the background on the PC: look again until they are back.
  const checking = (data?.providers ?? []).some((p) => p.checking);
  useEffect(() => {
    if (!checking) return undefined;
    const timer = setInterval(() => load(false), 2000);
    return () => clearInterval(timer);
  }, [checking, load]);

  const act = async (id, action, body = {}) => {
    setBusy(id);
    const result = await postJSON(`/api/connections/${action}`, { id, ...body }).catch((e) => ({ ok: false, said: String(e) }));
    if (result.providers) setData(result);
    setSaid((prev) => ({ ...prev, [id]: result.said || (result.ok ? "Done." : "That didn't work.") }));
    setBusy("");
    return result.ok;
  };

  const keyForm = (row) =>
    open === row.id ? (
      <KeyForm
        row={row}
        busy={busy === row.id}
        onSave={(key) => act(row.id, "key", { key }).then((ok) => (ok && setOpen(""), ok))}
        onRemove={() => act(row.id, "remove").then((ok) => (ok && setOpen(""), ok))}
      />
    ) : null;
  const opener = (row, label) => (
    <button type="button" className={`m-btn${row.connected ? "" : " spot"}`} aria-expanded={open === row.id} onClick={() => setOpen(open === row.id ? "" : row.id)}>
      {open === row.id ? "Close" : label}
    </button>
  );

  const plain = (row) => {
    const signin = row.kind === "signin";
    const state = row.checking && row.connected == null ? "Checking…" : row.connected ? "Connected" : row.installed === false ? "Not installed" : "Not connected";
    return (
      <Row
        key={row.id}
        id={row.id}
        name={row.name}
        on={row.connected}
        state={state}
        said={said[row.id]}
        open={signin ? null : keyForm(row)}
        side={
          signin ? (
            row.installed === false ? (
              <a className="m-btn spot" href={row.link} target="_blank" rel="noreferrer">
                Install
              </a>
            ) : (
              <button type="button" className={`m-btn${row.connected ? "" : " spot"}`} disabled={busy === row.id} onClick={() => act(row.id, "signin")}>
                {row.connected ? "Sign in again" : "Sign in"}
              </button>
            )
          ) : (
            opener(row, row.connected ? "Change" : "Connect")
          )
        }
      >
        <p>{row.role}</p>
        {row.connected && row.detail ? <p className="detail">{row.detail}</p> : null}
      </Row>
    );
  };

  const social = (row) => {
    const out = row.signed_in === false;
    const key = { ...row, connected: row.can_post, link: row.id === "devto" ? "https://dev.to/settings/extensions" : "https://support.discord.com/hc/en-us/articles/228383668-Intro-to-Webhooks" };
    const needsSignIn = out || (row.id === "linkedin" && !row.can_post);
    return (
      <Row
        key={row.id}
        id={row.id}
        name={row.name}
        on={row.signed_in}
        state={row.why || (row.signed_in ? ago(row.at) : out ? "Signed out in your Chrome" : "Can't tell yet")}
        said={said[row.id]}
        open={row.env ? keyForm(key) : null}
        side={
          <>
            {needsSignIn ? (
              <button type="button" className="m-btn" disabled={busy === row.id} onClick={() => act(row.id, "signin")}>
                Sign in
              </button>
            ) : null}
            {row.env ? opener({ ...key, connected: true }, row.can_post ? "Change" : "Set up") : null}
            <button type="button" className="m-btn" disabled={Boolean(busy)} onClick={() => act(row.id, "check")}>
              {busy === row.id ? "Looking…" : "Check"}
            </button>
          </>
        }
      >
        <div className="right">
          <Switch on={row.read} label={`Let Nova read ${row.name}`} disabled={busy === row.id} onChange={(on) => act(row.id, "switch", { what: "read", on })} />
          <p>
            <b>Read</b>
            {row.private ? `${row.unread ? `${row.unread} unread. ` : ""}Only the count is read, never messages.` : row.unread ? `${row.unread} unread. ${row.latest[0] ?? ""}` : (row.latest[0] ?? "What's new there, for your brief.")}
          </p>
        </div>
        <div className="right">
          <Switch on={row.post} label={`Let Nova draft posts for ${row.name}`} disabled={busy === row.id} onChange={(on) => act(row.id, "switch", { what: "post", on })} />
          <p>
            <b>Post</b>
            {row.how}
          </p>
        </div>
      </Row>
    );
  };

  const providers = data?.providers ?? [];
  const apps = data?.social ?? [];
  // Connected first; inside that, the table's own order.
  const inOrder = [...apps].sort((a, b) => (b.signed_in === true) - (a.signed_in === true));
  const sections = [
    { id: "accounts", en: "Accounts", hi: "खाते", rows: data?.accounts ?? [], draw: plain },
    { id: "social", en: "Social apps", hi: "सोशल", rows: inOrder, draw: social, note: "Nova reads these in your own Chrome, in a background tab that closes itself. Nothing is ever posted before you say yes to that one post." },
    { id: "brains", en: "Brains", hi: "दिमाग", rows: providers.filter((p) => p.brain), draw: plain },
    { id: "voice", en: "Voice", hi: "आवाज़", rows: providers.filter((p) => !p.brain), draw: plain },
  ];

  return (
    <div className="m-conns">
      <div className="m-head">
        <h2>Connections</h2>
        <p lang="hi">जुड़ाव</p>
      </div>
      {error ? <p className="m-empty">Couldn't read the connections: {error}</p> : null}
      {!data && !error ? <p className="m-empty">Reading your connections…</p> : null}
      {data && !data.ready ? (
        <div className="m-balloon m-conn-first">
          <p className="m-said">
            Nova needs at least one brain to think with. The quickest start is a free Groq key; sign in to Claude for the big jobs.
          </p>
        </div>
      ) : null}
      {sections.map((s) =>
        s.rows.length ? (
          <section key={s.id} aria-labelledby={`sec-${s.id}`}>
            <h3 className="m-ledger-head" id={`sec-${s.id}`}>
              {s.en} <span lang="hi">{s.hi}</span>
              <small>
                {s.rows.filter((r) => r.connected ?? r.signed_in).length} of {s.rows.length} connected
              </small>
            </h3>
            {s.note ? <p className="m-conn-note">{s.note}</p> : null}
            <ul className={`m-ledger ${s.id}`}>{s.rows.map(s.draw)}</ul>
          </section>
        ) : null,
      )}
      <p className="m-conn-note">Keys are kept in the .env file on this PC and are never shown again.</p>
    </div>
  );
}
