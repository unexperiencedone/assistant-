// What the drawing behind the page should look like. The scroll writes it, the drawing reads it.
// form: 0 the button as a globe, 1 the five jobs as hills, 2 a screen, 3 strands.
export const stage = { form: 0, x: 0, y: 0, size: 1, yaw: 0, pitch: 0, ink: 1, hot: -1, covered: false };
export const SCENES = {
  open: { form: 0, x: 0.42, y: 0.04, size: 1.3, yaw: 0.2, pitch: 0.42, ink: 1 },
  jobs: { form: 1, x: -0.1, y: 0.2, size: 1.02, yaw: -0.16, pitch: 0.42, ink: 1 },
  film: { form: 2, x: 0, y: 0, size: 1, yaw: 0, pitch: 0, ink: 0.8 },
  after: { ink: 0.12 },
  way: { form: 3, x: 0.66, y: 0.6, size: 1.15, yaw: 0.1, pitch: 0.12, ink: 0.6 },
  claims: { form: 3, x: 0, y: 1.15, size: 1.1, yaw: 0.3, pitch: 0.2, ink: 0.25 },
  end: { form: 0, x: 0, y: -1.3, size: 2.35, yaw: 1.4, pitch: 0.5, ink: 1 },
};
