export default function Keys({ of, hit }) {
  return <span className="keys" data-hit={hit || undefined}>{of.split("+").map((k) => <kbd key={k}>{k}</kbd>)}</span>;
}
