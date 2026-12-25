import { URL } from "./site.js";
// The guide's contents, in reading order. The side menu, the page headings, previous/next,
// search and the sitemap all come from this list.
export const GROUPS = [
  { name: "Set up", pages: [
    { slug: "", title: "Start here", lead: "What Nova is, what you need, and the order to do things in." },
    { slug: "features", title: "Everything it does", lead: "Every feature in one place, with a link to the page that explains it." },
    { slug: "install-ubuntu", title: "Install on Ubuntu", lead: "Open the setup, press Install, and log out and in once." },
    { slug: "install-windows", title: "Install on Windows", lead: "Open the setup, get past the unknown publisher box, and Nova is in your tray." },
    { slug: "first-start", title: "First start and keys", lead: "Nova needs one free key before it can think. Here is where to get it and where it goes." },
    { slug: "accounts", title: "Connect your accounts", lead: "Gmail, your calendar, Notion, your own Chrome, and the social apps. Each one is optional." },
  ] },
  { name: "Use it", pages: [
    { slug: "talking", title: "Talking to Nova", lead: "How to get its attention, what to say, and how to make it stop." },
    { slug: "tray", title: "The tray and small windows", lead: "Nova stays out of the way: an icon, a button, and three small windows you open when you want them." },
    { slug: "screens", title: "The main window", lead: "What each screen is for, with a picture of every one." },
    { slug: "permissions", title: "What it asks first", lead: "Which actions run straight away, which wait for your yes, and which never run." },
    { slug: "memory", title: "Memory and privacy", lead: "What Nova keeps, where it keeps it, and what leaves your computer." },
    { slug: "phone", title: "On your phone", lead: "Open Nova from your phone, and let it use the phone's torch, calls and messages." },
  ] },
  { name: "How it works", pages: [
    { slug: "how-it-works", title: "From request to result", lead: "The path a request takes, and the parts it passes through." },
    { slug: "research", title: "How research is checked", lead: "A report is built in fixed steps, and code does the checking wherever code can." },
    { slug: "computer", title: "Working on your computer", lead: "How Nova runs commands, presses buttons in apps and uses web pages." },
    { slug: "automations", title: "Automations it writes itself", lead: "A job you ask for often stops needing a model at all." },
  ] },
  { name: "Look up", pages: [
    { slug: "settings", title: "Settings and commands", lead: "The settings people change, and every command you can type." },
    { slug: "troubleshooting", title: "When something goes wrong", lead: "The usual problems and what fixes them." },
    { slug: "build", title: "Build it yourself", lead: "Run Nova from the source code, change it, and package it." },
  ] },
];
export const PAGES = GROUPS.flatMap((g) => g.pages.map((p) => ({ ...p, group: g.name, href: p.slug ? `/docs/${p.slug}/` : "/docs/" })));
export const at = (path) => {
  const clean = `${(path || "").replace(/\/+$/, "")}/`;
  return Math.max(0, PAGES.findIndex((p) => p.href === clean));
};
export const meta = (slug) => {
  const page = PAGES.find((p) => p.slug === slug);
  const url = `${URL}${page.href.slice(1)}`;
  const card = { title: `${page.title} · Nova`, description: page.lead, images: [{ url: `${URL}og.png`, width: 1200, height: 630, alt: "Nova, a voice assistant that does the work on your computer" }] };
  return { title: page.title, description: page.lead, alternates: { canonical: url }, openGraph: { type: "article", siteName: "Nova", locale: "en_US", url, ...card }, twitter: { card: "summary_large_image", creator: "@Aakshant_in", ...card } };
};
