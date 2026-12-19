// The running parts, and what passes between them.
const PARTS = [
  ["in", "Your side", [["Microphone", "Voice to text, on this computer"], ["Windows and phone", "Typed requests and buttons"]]],
  ["mid", "Controller", [["Instant commands", "Fixed phrases"], ["Automations", "Saved steps"], ["Agents", "Models with tools"]]],
  ["out", "Hands", [["Files and index", "Find, open, write"], ["Apps and Chrome", "Press, type, read"], ["Terminal", "Checked commands"]]],
];
export default function System() {
  return (
    <figure className="system">
      <div className="cols">
        {PARTS.map(([id, name, rows]) => (
          <section key={id} className={id}>
            <h3>{name}</h3>
            <ul>{rows.map(([a, b]) => <li key={a}><b>{a}</b><span>{b}</span></li>)}</ul>
          </section>
        ))}
      </div>
      <div className="bus"><b>Event bus</b><i aria-hidden="true" /><span>Everything above announces what it does here. The windows, history, usage and voice all listen.</span></div>
    </figure>
  );
}
