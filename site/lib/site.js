export const BASE = process.env.BASE;
// The address search engines should keep. next.config.mjs works it out for each host.
export const URL = process.env.SITE_URL;
export const REPO = "https://github.com/unexperiencedone/assistant-";
export const DOWNLOADS = `${REPO}/releases/latest/download`;
// The newest stable version, for the note on the site. Change it once the release is published.
export const RELEASE = { version: "0.3.0", line: "A proper setup for Windows and Ubuntu, and Nova now tells you when there’s a new version." };
export const NAME = "Nova";
export const TITLE = "Nova: a voice assistant that does the work on your computer";
export const TEXT = "Say the goal and Nova does the steps: finds files, works in your apps, writes checked reports. It asks before it deletes or sends. For Windows and Ubuntu.";
export const MAKER = {
  name: "Aakshant Kumar", hindi: "आक्षांत कुमार",
  site: "https://aakshantkumar.vercel.app/",
  story: "https://aakshantkumar.vercel.app/work/nova",
  essay: "https://aakshantkumar.vercel.app/writing/nova",
  github: "https://github.com/unexperiencedone",
  linkedin: "https://www.linkedin.com/in/kumaraakshant",
  x: "https://x.com/Aakshant_in",
};
export const COMPANY = { name: "Kaiketsu Tech", site: "https://www.kaiketsutech.online/" };
export const PAPER = "https://doi.org/10.5281/zenodo.24026001";
export const FILM = "https://youtu.be/C1uZGmmoZqY";
export const took = (s) => (Math.round(s) === 1 ? "1 second" : s < 90 ? `${Math.round(s)} seconds` : `${Math.round(s / 60)} minutes`);
