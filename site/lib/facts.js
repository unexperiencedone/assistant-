// What the pages tell search engines, as schema.org data. Only things that are true and
// visible on the site: no ratings, no reviews, no numbers of users.
import { PAGES } from "./docs";
import groups from "./features.json";
import { COMPANY, DOWNLOADS, FILM, MAKER, NAME, PAPER, RELEASE, REPO, TEXT, TITLE, URL } from "./site";

const id = (name) => ({ "@id": `${URL}#${name}` });
const person = { "@type": "Person", ...id("maker"), name: MAKER.name, alternateName: MAKER.hindi, url: MAKER.site, jobTitle: "Co-founder and VP Tech", worksFor: id("company"), sameAs: [MAKER.site, MAKER.github, MAKER.linkedin, MAKER.x] };
const company = { "@type": "Organization", ...id("company"), name: COMPANY.name, url: COMPANY.site, founder: id("maker"), brand: { "@type": "Brand", name: NAME, logo: `${URL}icon-512.png` } };
const site = { "@type": "WebSite", ...id("site"), name: NAME, alternateName: "Nova voice assistant", url: URL, inLanguage: "en", description: TEXT, publisher: id("company"), image: `${URL}og.png` };
const film = { "@type": "VideoObject", ...id("film"), name: "Nova does five jobs in one evening", description: "Nova finds a file, sets a reminder, asks before deleting, writes a 10-day study plan and writes a fact-checked research report. Recorded on a demo computer.", thumbnailUrl: [`${URL}media/poster.jpg`], uploadDate: "2026-12-19T22:00:00+05:30", duration: "PT2M35S", contentUrl: `${URL}media/nova-demo.mp4`, sameAs: FILM, inLanguage: "en" };
const app = {
  "@type": "SoftwareApplication", ...id("app"), name: NAME, description: TEXT, url: URL, image: `${URL}og.png`, screenshot: [`${URL}shots/now.webp`, `${URL}shots/desk-work.webp`],
  applicationCategory: "UtilitiesApplication", operatingSystem: "Windows 11, Ubuntu (GNOME)", softwareVersion: RELEASE.version, releaseNotes: `${REPO}/releases/tag/v${RELEASE.version}`, downloadUrl: [`${DOWNLOADS}/Nova-Setup.exe`, `${DOWNLOADS}/Nova-Setup.deb`],
  offers: { "@type": "Offer", price: "0", priceCurrency: "USD" }, license: "https://polyformproject.org/licenses/noncommercial/1.0.0", isAccessibleForFree: true,
  featureList: groups.flatMap((g) => g.items.map((f) => f.name)), author: id("maker"), creator: id("maker"), publisher: id("company"), softwareHelp: `${URL}docs/`, sameAs: [REPO, PAPER, MAKER.story], subjectOf: id("film"),
};
export const home = (questions) => ({ "@context": "https://schema.org", "@graph": [
  site, person, company, app, film,
  { "@type": "WebPage", ...id("page"), url: URL, name: TITLE, description: TEXT, isPartOf: id("site"), about: id("app"), primaryImageOfPage: `${URL}og.png` },
  { "@type": "FAQPage", ...id("questions"), mainEntity: questions.map(([q, a]) => ({ "@type": "Question", name: q, acceptedAnswer: { "@type": "Answer", text: a } })) },
] });
export const guide = (slug) => {
  const page = PAGES.find((p) => p.slug === slug);
  const at = `${URL}${page.href.slice(1)}`;
  const trail = [["Nova", URL], ["Guide", `${URL}docs/`], ...(slug ? [[page.title, at]] : [])];
  return { "@context": "https://schema.org", "@graph": [
    { "@type": "TechArticle", headline: page.title, description: page.lead, url: at, mainEntityOfPage: at, image: `${URL}og.png`, inLanguage: "en", author: { "@type": "Person", name: MAKER.name, url: MAKER.site }, publisher: { "@type": "Organization", name: COMPANY.name, url: COMPANY.site }, isPartOf: { "@type": "WebSite", name: NAME, url: URL }, about: { "@type": "SoftwareApplication", name: NAME, applicationCategory: "UtilitiesApplication", operatingSystem: "Windows 11, Ubuntu (GNOME)" } },
    { "@type": "BreadcrumbList", itemListElement: trail.map(([name, item], i) => ({ "@type": "ListItem", position: i + 1, name, item })) },
  ] };
};
