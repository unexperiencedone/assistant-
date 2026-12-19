import Awareness from "../Awareness.jsx";
import Memory from "../Memory.jsx";
import Profile from "../Profile.jsx";
import Usage from "../Usage.jsx";
import Connections from "./Connections.jsx";

// What Nova knows about you, and what it is plugged into: one screen at a time, picked in
// the side menu (Rail.jsx).

export default function You({ tab, snapshot, onClose }) {
  return (
    <div className="m-space">
      {tab === "connections" ? (
        <Connections />
      ) : tab === "profile" ? (
        <Profile onClose={onClose} revision={snapshot?.profile?.revision} />
      ) : tab === "awareness" ? (
        <Awareness onClose={onClose} revision={snapshot?.awareness?.revision} />
      ) : tab === "usage" ? (
        <Usage onClose={onClose} revision={snapshot?.usage?.revision} />
      ) : (
        <Memory onClose={onClose} revision={snapshot?.afterthought?.revision} />
      )}
    </div>
  );
}
