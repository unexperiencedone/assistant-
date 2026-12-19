// What Nova said, as it wrote it: bold, inline code and short lists. Small on purpose: a
// whole document opens in the reader (Reader.jsx). React escapes the text, so nothing in a
// reply can become markup.

const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/;
const ITEM = /^\s*(?:[-*•]|\d{1,2}[.)])\s+(.*)$/;
const HEADING = /^\s*#{1,6}\s+(.*)$/;

function inline(text) {
  return text.split(INLINE).map((part, i) => {
    if (part.length > 4 && part.startsWith("**") && part.endsWith("**")) return <b key={i}>{part.slice(2, -2)}</b>;
    if (part.length > 2 && part.startsWith("`") && part.endsWith("`")) return <code key={i}>{part.slice(1, -1)}</code>;
    return part;
  });
}

export function plain(text) {
  return (text || "").split("\n").map((line) => line.replace(ITEM, "$1").replace(HEADING, "$1")).join(" ")
    .replace(/\*\*([^*]+)\*\*/g, "$1").replace(/`([^`]+)`/g, "$1").replace(/\s+/g, " ").trim();
}

export default function Said({ text, className = "m-said" }) {
  const blocks = [];
  for (const line of (text || "").split("\n")) {
    if (!line.trim()) continue;
    const item = line.match(ITEM);
    const last = blocks[blocks.length - 1];
    if (item && last?.items) last.items.push(item[1]);
    else if (item) blocks.push({ items: [item[1]] });
    else {
      const heading = line.match(HEADING);
      blocks.push(heading ? { text: `**${heading[1].replace(/\*\*/g, "")}**` } : { text: line });
    }
  }
  return (
    <div className={className}>
      {blocks.map((block, i) => (block.items
        ? <ul key={i}>{block.items.map((item, n) => <li key={n}>{inline(item)}</li>)}</ul>
        : <p key={i}>{inline(block.text)}</p>))}
    </div>
  );
}
