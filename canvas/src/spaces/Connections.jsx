import { useCallback, useEffect, useState } from "react";
import { getJSON, postJSON } from "./api.js";

// Connections: everything Nova is plugged into. Accounts and social apps share one table,
// with the route drawn the way a map sheet draws roads (a double line reads and posts, a
// dashed one only reads, a dotted one is signed out); then the brains, then the voice.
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

const ROADS = { both: "Reads and posts", read: "Reads only", off: "Not signed in, or switched off" };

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

  const socialButtons = (row) => {
    const key = { ...row, connected: true };
    return (
      <>
        {row.id === "linkedin" && row.signed_in && !row.can_post ? (
          <button type="button" className="m-btn spot" disabled={busy === row.id} onClick={() => act(row.id, "signin")}>
            Sign in to post
          </button>
        ) : null}
        {row.env ? opener(key, row.can_post ? "Change" : "Set up") : null}
        <button type="button" className="m-btn" disabled={Boolean(busy)} onClick={() => act(row.id, "check")}>
          {busy === row.id ? "Looking…" : "Check"}
        </button>
      </>
    );
  };
  const linkFor = { devto: "https://dev.to/settings/extensions", discord: "https://support.discord.com/hc/en-us/articles/228383668-Intro-to-Webhooks" };
  const formFor = (row) => (row.env ? keyForm({ ...row, connected: row.can_post, link: linkFor[row.id] }) : null);

  // Both tables' rows, in one shape.
  const account = (row) => ({
    id: row.id,
    name: row.name,
    route: row.id === "gmail" ? "both" : "read",
    news: row.role,
    read: <span>Always</span>,
    post: <span>{row.id === "gmail" ? "After your yes" : "No"}</span>,
    how: row.detail,
    side:
      row.kind === "signin" ? (
        <button type="button" className="m-btn" disabled={busy === row.id} onClick={() => act(row.id, "signin")}>
          Sign in again
        </button>
      ) : (
        opener(row, "Change")
      ),
    form: row.kind === "signin" ? null : keyForm(row),
  });
  const app = (row) => ({
    id: row.id,
    name: row.name,
    route: !row.read && !row.post ? "off" : row.read && row.post && row.can_post ? "both" : "read",
    news: row.why || (row.private ? (row.unread ? `${row.unread} unread. Only the count is read.` : "Only the count is read") : row.unread ? `${row.unread} unread. ${row.latest[0] ?? ""}` : (row.latest[0] ?? "Nothing about you")),
    seen: ago(row.at),
    read: <Switch on={row.read} label={`Let Nova read ${row.name}`} disabled={busy === row.id} onChange={(on) => act(row.id, "switch", { what: "read", on })} />,
    post: <Switch on={row.post} label={`Let Nova draft posts for ${row.name}`} disabled={busy === row.id} onChange={(on) => act(row.id, "switch", { what: "post", on })} />,
    how: row.how,
    side: socialButtons(row),
    form: formFor(row),
  });
  const route = (r) => (
    <tbody key={r.id}>
      <tr>
        <th scope="row">{r.name}</th>
        <td className="way">
          <i className={`s-road ${r.route}`} role="img" aria-label={ROADS[r.route]} />
        </td>
        <td className="news">
          <span>{r.news}</span>
          {r.seen ? <small>{r.seen}</small> : null}
        </td>
        <td data-label="Read">{r.read}</td>
        <td data-label="Post">{r.post}</td>
        <td className="how">{r.how}</td>
        <td className="side">{r.side}</td>
      </tr>
      {r.form || said[r.id] ? (
        <tr className="more">
          <td colSpan={7}>
            {r.form}
            {said[r.id] ? (
              <p className="m-said-back" role="status">
                {said[r.id]}
              </p>
            ) : null}
          </td>
        </tr>
      ) : null}
    </tbody>
  );

  const providers = data?.providers ?? [];
  const apps = data?.social ?? [];
  const accounts = data?.accounts ?? [];
  const routes = [...accounts.filter((a) => a.connected).map(account), ...apps.filter((a) => a.signed_in).map(app)];
  const out = [...accounts.filter((a) => !a.connected), ...apps.filter((a) => !a.signed_in)];
  const sections = [
    { id: "brains", en: "Brains", rows: providers.filter((p) => p.brain) },
    { id: "voice", en: "Voice", rows: providers.filter((p) => !p.brain) },
  ];

  return (
    <div className="m-conns">
      <div className="m-head">
        <h2>Connections</h2>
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
      {data ? (
        <>
          <ul className="s-key" aria-label="What the lines mean">
            {Object.entries(ROADS).map(([id, label]) => (
              <li key={id}>
                <i className={`s-road ${id}`} aria-hidden="true" />
                {label}
              </li>
            ))}
          </ul>
          <table className="s-table s-routes">
            <thead>
              <tr>
                <th>App</th>
                <th>Route</th>
                <th>New for you</th>
                <th>Read</th>
                <th>Post</th>
                <th>How it posts</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            {routes.map(route)}
          </table>
          <p className="m-conn-note">Nova reads social apps in your own Chrome, in a background tab that closes itself. Nothing is posted before you say yes to that one post.</p>
          {out.length ? (
            <section aria-labelledby="sec-out">
              <h3 id="sec-out">Not signed in</h3>
              <ul className="s-offs">
                {out.map((row) => (
                  <li key={row.id}>
                    <i className="s-road off" aria-hidden="true" />
                    <b>{row.name}</b>
                    <span className="acts">
                      {row.kind === "key" ? (
                        opener(row, "Connect")
                      ) : (
                        <button type="button" className="m-btn" disabled={busy === row.id} onClick={() => act(row.id, "signin")}>
                          Sign in
                        </button>
                      )}
                      {row.kind ? null : (
                        <button type="button" className="m-btn" disabled={Boolean(busy)} onClick={() => act(row.id, "check")}>
                          {busy === row.id ? "Looking…" : "Check"}
                        </button>
                      )}
                    </span>
                    {row.kind === "key" ? keyForm(row) : null}
                    <small>{said[row.id] || row.why || (row.kind ? "" : row.signed_in === false ? "Signed out in your Chrome" : "Can't tell yet")}</small>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
          {sections.map((s) =>
            s.rows.length ? (
              <section key={s.id} aria-labelledby={`sec-${s.id}`}>
                <h3 id={`sec-${s.id}`}>{s.en}</h3>
                <ul className="m-ledger">{s.rows.map(plain)}</ul>
              </section>
            ) : null,
          )}
        </>
      ) : null}
      <p className="m-conn-note">Keys are kept in the .env file on this PC and are never shown again.</p>
    </div>
  );
}
