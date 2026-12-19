export const BASE = process.env.BASE;
export const URL = "https://unexperiencedone.github.io/assistant-/";
export const REPO = "https://github.com/unexperiencedone/assistant-";
export const DOWNLOADS = `${REPO}/releases/latest/download`;
export const took = (s) => (Math.round(s) === 1 ? "1 second" : s < 90 ? `${Math.round(s)} seconds` : `${Math.round(s / 60)} minutes`);
