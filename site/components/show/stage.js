// What the drawing behind the page should look like. The scroll writes it, the drawing reads it.
// Forms: 0 the button as a globe, 1 the five jobs as hills, 2 a screen, 3 strands. a turns into b as m goes to 1.
const PLAIN = { x: 0, y: 0, size: 1, yaw: 0, pitch: 0, ink: 1, dust: 0.5, ex: 0, ey: 0, name: 0 };
export const stage = { ...PLAIN, a: 0, b: 0, m: 1, hot: -1, covered: false, grow: [1, 1, 1, 1, 1] };
export const SCENES = {
  open: { ...PLAIN, form: 0, x: 0.5, y: 0.14, size: 1.62, yaw: 0.2, pitch: 0.42, dust: 0.85 },
  jobs: { form: 1, x: 0.1, y: 0.2, size: 1.02, yaw: -0.16, pitch: 0.42, ink: 1, dust: 1 },
  film: { form: 2, x: 0, y: 0, size: 1, yaw: 0, pitch: 0, ink: 0.8, dust: 0.7, ex: 0, ey: 0 },
  after: { ink: 0.12, dust: 0.2 },
  reach: { form: 3, x: 0.1, y: -1, size: 1.2, yaw: 0.25, pitch: 0.2, ink: 0.3, dust: 0.25 },
  way: { form: 3, x: 0.62, y: 0.6, size: 1.3, yaw: 0.1, pitch: 0.12, ink: 0.75, dust: 0.75 },
  aloft: { y: 1.25, ink: 0.45, dust: 0.5 },
  asks: { form: 0, x: 0.51, y: 0, size: 1.42, yaw: 0, pitch: 1.5, ink: 0.6, dust: 0.35 },
  claims: { form: 3, x: 0, y: 1.05, size: 1.2, yaw: 0.3, pitch: 0.2, ink: 0.3, dust: 0.4 },
  everything: { form: 1, x: 0.35, y: 0.1, size: 1.5, yaw: -0.5, pitch: 1.05, ink: 0.3, dust: 0.15 },
  install: { form: 3, x: 0, y: -1.05, size: 1.3, yaw: -0.3, pitch: 0.3, ink: 0.2, dust: 0.12 },
  end: { form: 0, x: 0, y: 0.1, size: 1.3, yaw: 1.4, pitch: 0.5, ink: 1, dust: 1 },
};
// Where the camera stands for each of the five jobs: close to the small hills, back for the last.
export const STANDS = [
  { ex: -2.3, ey: 0.4, size: 2.7, yaw: 0.25, pitch: 0.34, x: 0.36, y: 0.62 },
  { ex: -1.45, ey: -0.4, size: 2.5, yaw: -0.2, pitch: 0.36, x: 0.38, y: 0.62 },
  { ex: -0.55, ey: 0.4, size: 2.2, yaw: 0.3, pitch: 0.32, x: 0.4, y: 0.56 },
  { ex: 0.5, ey: -0.3, size: 1.8, yaw: -0.3, pitch: 0.28, x: 0.46, y: 0.42 },
  { ex: 0.9, ey: 0, size: 1.2, yaw: -0.2, pitch: 0.24, x: 0.14, y: 0.12 },
];
