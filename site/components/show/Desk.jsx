// Nova's real windows, put together on one desktop.
import { BASE } from "@/lib/site";

const pic = (name, w, h, alt) => <img src={`${BASE}/shots/${name}.webp`} width={w} height={h} alt={alt} loading="lazy" />;
export default function Desk() {
  return (
    <div className="room">
      <div className="table">
        <div className="screen" />
        <div className="bar" aria-hidden="true"><i /><b>Nova</b><i /></div>
        <div className="piece main">{pic("now", 2000, 1250, "Nova's main window: a map of three projects, a table of where each one was left, and what is running.")}<p className="tag">The main window comes when you call, and goes</p></div>
        <div className="piece monitor">{pic("cut-monitor", 575, 287, "The monitor: the step Nova is on and how long it has taken.")}<p className="tag">The monitor shows the step it’s on</p></div>
        <div className="piece panel">{pic("cut-panel", 575, 815, "The small panel with a box to type in and the last things asked.")}<p className="tag">The panel takes a typed request</p></div>
        <div className="piece orb" aria-hidden="true"><svg viewBox="0 0 100 100">{[46, 39, 32.5, 26, 20, 14.5, 9, 4].map((r) => <ellipse key={r} cx={50 + (46 - r) * 0.12} cy={50 - (46 - r) * 0.08} rx={r} ry={r * 0.97} />)}</svg></div>
      </div>
    </div>
  );
}
