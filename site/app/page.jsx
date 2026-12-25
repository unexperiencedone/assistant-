import Link from "next/link";
import { ViewTransition } from "react";
import "./home.css";
import Downloads from "@/components/Downloads";
import Facts from "@/components/Facts";
import Film from "@/components/Film";
import Journey from "@/components/Journey";
import Reach from "@/components/Reach";
import Word from "@/components/Word";
import Ask from "@/components/show/Ask";
import Desk from "@/components/show/Desk";
import Direct from "@/components/show/Direct";
import Everything from "@/components/show/Everything";
import Field from "@/components/show/Field";
import Name from "@/components/show/Name";
import Sound, { Hello } from "@/components/show/Sound";
import { GROUPS, PAGES } from "@/lib/docs";
import { home } from "@/lib/facts";
import { COMPANY, DOWNLOADS, FILM, MAKER, PAPER, REPO, TEXT, TITLE, took, URL } from "@/lib/site";
import data from "@/jobs.json";

const contact = (process.env.NOVA_CONTACT || "").trim();
const image = { url: `${URL}og.png`, width: 1200, height: 630, alt: "Nova, a voice assistant that does the work on your computer" };
export const metadata = {
  title: { absolute: TITLE },
  description: TEXT,
  alternates: { canonical: URL },
  openGraph: { type: "website", siteName: "Nova", locale: "en_US", url: URL, title: TITLE, description: TEXT, images: [image] },
  twitter: { card: "summary_large_image", creator: "@Aakshant_in", title: TITLE, description: TEXT, images: [image] },
};

const QUESTIONS = [
  ["What leaves my computer?", "Your voice is turned into text on your computer. What you ask, and what Nova reads to answer it, goes to the model you chose."],
  ["What does it cost?", "Nova is free for noncommercial use. It needs one key from Groq or NVIDIA to think, and a free one is enough."],
  ["What does it do without asking?", "It finds, opens, reads and writes. Deleting a file, installing a program and sending a message all wait for your yes. Memory, phone control and posting for you stay off until you turn them on."],
  ["Which computers does it run on?", "Ubuntu with GNOME, and Windows 11. One person built Nova and uses it every day on Ubuntu 26.04. The Windows version now has nearly all the same features, tried on a Windows 11 laptop, but has had less daily use."],
  ["Which voice is that?", "The lines on this page were recorded beforehand with an online voice Nova can use. Without one, Nova speaks with a voice that runs on your computer."],
];
const Guide = ({ to, children }) => <Link href={`/docs/${to}`} transitionTypes={["forward"]}>{children}</Link>;
const Wall = ({ from }) => <div className="wall" data-from={from} aria-hidden="true">{Array.from({ length: 8 }, (_, i) => <i key={i} />)}</div>;

export default function Home() {
  return (
    <div className="home">
      <Facts of={home(QUESTIONS)} />
      <ViewTransition name="shell" share="shell" default="none"><div className="shell ground" /></ViewTransition>
      <Field />
      <Direct />

      <header className="head">
        <Word />
        <nav aria-label="Page">
          <a href="#film-of">Film</a>
          <a href="#desk">On your screen</a>
          <a href="#everything">Everything it does</a>
          <Link href="/docs/" transitionTypes={["forward"]}>Guide</Link>
          <a href={REPO}>Source code</a>
        </nav>
      </header>

      <main id="main">
        <section className="open" data-scene="open">
          <div className="pitch">
            <h1 aria-label="Say the goal. Nova does the work.">{["Say", "the", "goal.", "Nova", "does", "the", "work."].map((w, i) => <b key={i} aria-hidden="true" data-break={i === 2 || undefined}><span>{w}</span> </b>)}</h1>
            <div className="under">
              <p>Nova is a voice assistant that lives on your computer. It finds the files, works in your apps, reads the web and writes the document. It asks before it deletes, installs or sends anything.</p>
              <div className="acts"><Downloads /><Hello /></div>
            </div>
          </div>
        </section>

        <section className="jobs" data-scene="jobs" aria-labelledby="jobs-h">
          <div className="hold">
            <h2 id="jobs-h">Five jobs, one evening. The longer it took, the higher the hill.</h2>
            <ol>
              {data.jobs.map((job) => (
                <li className="job" key={job.name}>
                  <p className="ask-of">“{job.said}”</p>
                  <p className="did"><b data-s={job.seconds}>{took(job.seconds)}</b><span>{job.did}</span></p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="film-of" className="film" data-scene="film" aria-label="The film">
          <h2 data-wide>Watch all five happen.</h2>
          <Film jobs={data.jobs} />
        </section>

        <section id="desk" className="desk" data-cover data-say="desk">
          <div className="hold">
            <h2>This is Nova on your screen.</h2>
            <Desk />
          </div>
        </section>
        <section className="reach-of" data-day data-scene="reach">
          <h2 data-wide>One click or one shortcut away.</h2>
          <Reach />
          <p className="aside">The guide has <Guide to="tray/">the tray, the windows and the keys</Guide>.</p>
        </section>

        <section id="journey" className="way" data-scene="way" data-say="route">
          <h2 data-wide>Every request takes the shortest way.</h2>
          <p className="lede">Nova brings in a model only when it needs one. Choose a request and follow it. <Guide to="how-it-works/">Read how it works</Guide>.</p>
          <Journey />
        </section>

        <section className="asks-first" data-day data-scene="asks" data-say="ask">
          <Wall from="center" />
          <div className="inner">
            <h2 data-wide>It asks before it touches things.</h2>
            <Ask />
            <p className="lede">One short question out loud, and the exact command on screen, so you know what a yes means. Try both answers. <Guide to="permissions/">What it asks first</Guide>.</p>
          </div>
        </section>

        <section className="claims" data-scene="claims">
          <div className="hold">
            <h2>Its reports show their checking.</h2>
            <div className="count">
              <div className="grid" role="img" aria-label="62 claims: 51 with support in the sources, 11 marked unverified.">{Array.from({ length: 62 }, (_, i) => <i key={i} data-open={i > 50 || undefined} />)}</div>
              <div className="sum">
                <p><b>62</b> claims in one report on heat pumps, checked against its 7 sources.</p>
                <p><b>51</b> had support, some after a correction.</p>
                <p><b>11</b> are marked “unverified” in the text and listed at the end with the reason.</p>
                <p className="aside"><Guide to="research/">See how the checking works</Guide></p>
              </div>
            </div>
          </div>
        </section>

        <section id="everything" className="everything" data-day data-scene="everything" data-say="more">
          <Wall from="end" />
          <div className="inner">
            <h2 data-wide>Everything it does.</h2>
            <Everything />
          </div>
        </section>

        <section id="install" className="install" data-day data-scene="install">
          <h2 data-wide>Four steps, then say its name.</h2>
          <ol className="steps">
            <li><b>Install it</b><span>On <Guide to="install-ubuntu/">Ubuntu</Guide> or <Guide to="install-windows/">Windows</Guide>. <a href={`${DOWNLOADS}/SHA256SUMS.txt`}>Checksums</a> are with the downloads.</span></li>
            <li><b>Add one free key</b><span>From Groq or NVIDIA, so Nova can think. <Guide to="first-start/">Where to get it</Guide>.</span></li>
            <li><b>Say “Nova”</b><span>Then what you want. <Guide to="talking/">Things to say</Guide>.</span></li>
            <li><b>Sign in to what you use</b><span>Gmail, calendar, Notion and your own Chrome, if you like. <Guide to="accounts/">Connect accounts</Guide>.</span></li>
          </ol>
          <div className="know">
            <h2>Good to know first</h2>
            <dl>{QUESTIONS.map(([q, a]) => <div key={q}><dt>{q}</dt><dd>{a}</dd></div>)}</dl>
          </div>
        </section>

        <section className="end" data-scene="end" data-say="end">
          <div className="hold">
            <h2>Say its name.</h2>
            <Name />
            <div className="take">
              <Downloads />
              <p className="small">Free for noncommercial use. Windows 11, or Ubuntu with GNOME.</p>
            </div>
          </div>
        </section>
      </main>

      <footer className="foot" data-cover>
        <div className="maker">
          <h2>Made by {MAKER.name}</h2>
          <p>Co-founder of <a href={COMPANY.site}>{COMPANY.name}</a>. He built Nova and uses it every day.</p>
          <ul>
            <li><a href={MAKER.site} rel="author">Portfolio</a></li>
            <li><a href={MAKER.essay}>The story of Nova</a></li>
            <li><a href={PAPER}>The preprint</a></li>
            <li><a href={FILM}>The film on YouTube</a></li>
            <li><a href={MAKER.github} rel="me">GitHub</a></li>
            <li><a href={MAKER.linkedin} rel="me">LinkedIn</a></li>
            <li><a href={MAKER.x} rel="me">X</a></li>
          </ul>
        </div>
        <nav className="groups" aria-label="Guide">
          {GROUPS.map((g) => (
            <div key={g.name}>
              <h3>{g.name}</h3>
              <ul>{PAGES.filter((p) => p.group === g.name).map((p) => <li key={p.slug}><Link href={p.href} transitionTypes={["forward"]}>{p.title}</Link></li>)}</ul>
            </div>
          ))}
        </nav>
        <p className="small">
          {contact ? <>Questions? Write to <a href={`mailto:${contact}`}>{contact}</a> or <a href={`${REPO}/issues`}>open an issue</a>. </> : <>Questions? <a href={`${REPO}/issues`}>Open an issue</a>. </>}
          <a href={REPO}>Source code</a> under <a href={`${REPO}/blob/main/LICENSE.md`}>PolyForm Noncommercial 1.0.0</a>.
        </p>
      </footer>
      <Sound />
    </div>
  );
}
