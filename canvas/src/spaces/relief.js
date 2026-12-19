// The relief behind the project map: every project is a hill, as high as the time it took
// this week. Contour lines are traced from that height field (marching squares) and the
// river runs along its lowest ground, so nothing on the map is drawn by hand.

export const MAP_H = 320;
const STEP = 8;
const LEVELS = 17;

// Where hills may stand, as fractions of the sheet: the two busiest first, then by name, so
// a quiet project keeps its place from day to day.
const SLOTS = [
  [0.3, 0.44],
  [0.64, 0.37],
  [0.8, 0.66],
  [0.07, 0.86],
  [0.47, 0.88],
  [0.88, 0.15],
];

// A phone's width holds three names without one sitting on another.
const FEW = [
  [0.3, 0.26],
  [0.52, 0.58],
  [0.1, 0.86],
];

export function placeHills(projects, width) {
  const slots = width < 520 ? FEW : SLOTS;
  const fit = Math.max(0.5, Math.min(1, width / 900));
  const top = Math.max(1, ...projects.map((p) => p.seconds));
  // The two busiest stand well apart, so a big hill never swallows a middling one; the
  // rest keep a steady order.
  const tall = [...projects].sort((a, b) => b.seconds - a.seconds).slice(0, 2);
  const rest = projects.filter((p) => !tall.includes(p)).sort((a, b) => a.name.localeCompare(b.name));
  return [...tall, ...rest].slice(0, slots.length).map((p, i) => {
    const share = p.seconds / top;
    return { ...p, x: slots[i][0] * width, y: slots[i][1] * MAP_H, height: 16 + 78 * share, spread: (27 + 47 * Math.sqrt(share)) * fit };
  });
}

function field(hills) {
  return (x, y) => {
    let z = 2.4 * Math.sin(x / 61 + y / 83) + 2 * Math.cos(x / 97 - y / 47) + 1.1 * Math.sin(x / 23 + y / 31);
    for (const h of hills) {
      const dx = (x - h.x) / 1.3;
      const dy = y - h.y;
      z += h.height * Math.exp(-(dx * dx + dy * dy + 0.3 * dx * dy * Math.sin(h.x)) / (2 * h.spread * h.spread));
    }
    return z;
  };
}

/** One path per contour level, lowest first; every fourth is an index line, drawn heavier. */
export function contours(hills, width) {
  const at = field(hills);
  const cols = Math.ceil(width / STEP);
  const rows = Math.ceil(MAP_H / STEP);
  const g = Array.from({ length: rows + 1 }, (_, j) => Array.from({ length: cols + 1 }, (_, i) => at(i * STEP, j * STEP)));
  return Array.from({ length: LEVELS }, (_, n) => {
    const level = 7 + n * 5;
    let d = "";
    for (let j = 0; j < rows; j++) {
      for (let i = 0; i < cols; i++) {
        const [a, b, c, e] = [g[j][i], g[j][i + 1], g[j + 1][i + 1], g[j + 1][i]];
        const t = (p, q) => ((level - p) / (q - p)) * STEP;
        const x = i * STEP;
        const y = j * STEP;
        const cut = [];
        if (a > level !== b > level) cut.push([x + t(a, b), y]);
        if (b > level !== c > level) cut.push([x + STEP, y + t(b, c)]);
        if (e > level !== c > level) cut.push([x + t(e, c), y + STEP]);
        if (a > level !== e > level) cut.push([x, y + t(a, e)]);
        for (let k = 0; k + 1 < cut.length; k += 2) {
          d += `M${cut[k][0].toFixed(1)} ${cut[k][1].toFixed(1)}L${cut[k + 1][0].toFixed(1)} ${cut[k + 1][1].toFixed(1)}`;
        }
      }
    }
    return { level, index: n % 4 === 3, d };
  }).filter((line) => line.d);
}

/** The easiest way across the sheet from west to east: water finds the low ground. */
export function river(hills, width) {
  const at = field(hills);
  const gap = 16;
  const cols = Math.ceil(width / gap) + 1;
  const rows = Math.floor(MAP_H / gap) + 1;
  const cost = [];
  const from = [];
  for (let i = 0; i < cols; i++) {
    cost.push([]);
    from.push([]);
    for (let j = 0; j < rows; j++) {
      const here = Math.max(0, at(i * gap, j * gap) + 6) ** 1.6 + (j === 0 || j === rows - 1 ? 120 : 0);
      let best = i ? Infinity : 0;
      let back = j;
      for (let k = Math.max(0, j - 2); i && k <= Math.min(rows - 1, j + 2); k++) {
        const c = cost[i - 1][k] + Math.abs(j - k) * 5;
        if (c < best) [best, back] = [c, k];
      }
      cost[i].push(best + here);
      from[i].push(back);
    }
  }
  let j = cost[cols - 1].indexOf(Math.min(...cost[cols - 1]));
  const ys = [];
  for (let i = cols - 1; i >= 0; i--) {
    ys[i] = j * gap;
    j = from[i][j];
  }
  const smooth = ys.map((_, i) => {
    const near = ys.slice(Math.max(0, i - 3), i + 4);
    return near.reduce((a, b) => a + b, 0) / near.length + 5 * Math.sin(i / 2.4);
  });
  let d = `M${-gap} ${smooth[0].toFixed(1)}`;
  smooth.forEach((y, i) => {
    const px = (i - 1) * gap;
    const py = i ? smooth[i - 1] : y;
    d += `Q${px} ${py.toFixed(1)} ${px + gap / 2} ${((py + y) / 2).toFixed(1)}`;
  });
  return `${d}L${width + gap} ${smooth[cols - 1].toFixed(1)}`;
}
