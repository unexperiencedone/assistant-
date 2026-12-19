// What a running job is on, in words: "Reading docs.aws.amazon.com", never
// "read page on url=https://...". The menu and the Running list both say it this way.

const value = (target, key) => {
  const found = (target || "").match(new RegExp(`(?:^|, )${key}=([^,]*)`));
  return found ? found[1].trim() : "";
};
const site = (target) => ((target || "").match(/https?:\/\/(?:www\.)?([^/\s,?#]+)/) || [])[1] || "";
const name = (target, key) => (value(target, key) || (target || "").replace(/^\w+=/, "")).split("/").pop().trim();
const cut = (text, n = 48) => (text.length > n ? `${text.slice(0, n - 1).trimEnd()}…` : text);

const SAY = {
  web_search: (t) => `Searching the web${t ? ` for ${cut(value(t, "query") || t)}` : ""}`,
  read_page: (t) => `Reading ${site(t) || "a page"}`,
  browse_open: (t) => `Opening ${site(t) || "a page"} in Chrome`,
  browse_read: () => "Reading the page in Chrome",
  read_file: (t) => `Reading ${cut(name(t, "path") || "a file")}`,
  find_items: (t) => `Looking for ${cut(value(t, "query") || t || "a file")}`,
  open_item: (t) => `Opening ${cut(value(t, "query") || t || "something")}`,
  write_word: (t) => `Writing ${cut(value(t, "title") || t || "a document")}`,
  write_report: () => "Writing the report",
  research_report: () => "Researching, then checking every claim",
  run_command: () => "Running a command",
  ask_user: () => "Waiting for your answer",
  schedule_add: () => "Adding it to your schedule",
};

export default function doing(job) {
  if (!job) return "";
  if (job.phase) return job.phase;
  const { tool, target } = job.command ?? {};
  if (!tool) return "Thinking it through";
  return SAY[tool] ? SAY[tool](target) : tool.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}
