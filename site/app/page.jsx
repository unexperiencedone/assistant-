import Link from "next/link";
import { ViewTransition } from "react";
import Downloads from "@/components/Downloads";
import Features from "@/components/Features";
import Film from "@/components/Film";
import Journey from "@/components/Journey";
import Reach from "@/components/Reach";
import Relief from "@/components/Relief";
import Shot from "@/components/Shot";
import Word from "@/components/Word";
import { GROUPS, PAGES } from "@/lib/docs";
import { DOWNLOADS, REPO } from "@/lib/site";
import data from "@/jobs.json";

const contact = (process.env.NOVA_CONTACT || "").trim();

export default function Home() {
  return (
    <>
      <div className="top">
        <ViewTransition name="shell" share="shell" default="none"><div className="shell" /></ViewTransition>
        <header className="bar">
          <Word />
          <nav aria-label="Page">
            <a href="#features">Features</a>
            <a href="#journey">How it works</a>
            <Link href="/docs/" transitionTypes={["forward"]}>Guide</Link>
            <a href={REPO}>Source code</a>
          </nav>
        </header>
        <main id="main" className="hero">
          <div className="pitch">
            <h1>An assistant that gets on with it.</h1>
            <p>Nova lives on your computer. Tell it the goal, out loud or typed. It finds the files, reads the web and writes the document, and it asks before it deletes, installs or sends anything.</p>
            <Downloads />
            <p className="small">Free for noncommercial use. Windows 11, or Ubuntu with GNOME.</p>
          </div>
          <Relief jobs={data.jobs} />
          <p className="key">Each hill is a job from the film. The longer it took, the higher the hill.</p>
        </main>
      </div>

      <section className="jobs">
        <h2>Five jobs, one evening</h2>
        <Film jobs={data.jobs} />
      </section>

      <section id="reach" className="desk">
        <div className="lead2">
          <h2>One click or one shortcut away</h2>
          <p>Nova has no big window to keep open. It waits as a small button and an icon in the top bar, and comes when you call. <Link href="/docs/tray/" transitionTypes={["forward"]}>More about the tray, the windows and the keys</Link>.</p>
        </div>
        <Reach />
      </section>

      <section id="journey" className="way">
        <div className="lead2">
          <h2>Every request takes the shortest way</h2>
          <p>Nova brings in a model only when it needs one, and asks you before anything is deleted, installed or sent. Choose a request to see the way it went. <Link href="/docs/how-it-works/" transitionTypes={["forward"]}>Read how it works</Link>.</p>
        </div>
        <Journey />
      </section>

      <section className="shows">
        <article>
          <div>
            <h2>It asks before it touches things</h2>
            <p>Deleting a file, installing a program and sending a message all wait for you. Nova says one short question. The exact command is on the screen next to the buttons, so you know what a yes means.</p>
          </div>
          <Shot name="media/ask.png" w={900} h={540} alt="Nova's panel asking: May I move old-packing-list.txt to the Trash? Under it, the exact command and two buttons, Yes, run it and No." />
        </article>
        <article>
          <div>
            <h2>Its reports show their checking</h2>
            <p>{data.research} <Link href="/docs/research/" transitionTypes={["forward"]}>See how the checking works</Link>.</p>
          </div>
          <Shot name="media/report.png" w={900} h={600} alt="The end of a report Nova wrote, with the fact check that lists what was verified." />
        </article>
      </section>

      <section id="features" className="all">
        <div className="lead2">
          <h2>Everything it does</h2>
          <p>Each name opens the page of the guide that explains it.</p>
        </div>
        <Features />
      </section>

      <section id="install" className="install">
        <div className="lead2">
          <h2>Set it up</h2>
          <p>The guide has a picture for each step, from the download to signing in to your accounts.</p>
        </div>
        <ol className="setup">
          <li><b>Install it</b><span>On <Link href="/docs/install-ubuntu/" transitionTypes={["forward"]}>Ubuntu</Link> or <Link href="/docs/install-windows/" transitionTypes={["forward"]}>Windows</Link>. <a href={`${DOWNLOADS}/SHA256SUMS.txt`}>Checksums</a> are with the downloads.</span></li>
          <li><b>Add one free key</b><span>From Groq or NVIDIA, so Nova can think. <Link href="/docs/first-start/" transitionTypes={["forward"]}>Where to get it</Link>.</span></li>
          <li><b>Say “Nova”</b><span>Then what you want. <Link href="/docs/talking/" transitionTypes={["forward"]}>Things to say</Link>.</span></li>
          <li><b>Sign in to what you use</b><span>Gmail, calendar, Notion and your own Chrome, if you like. <Link href="/docs/accounts/" transitionTypes={["forward"]}>Connect accounts</Link>.</span></li>
        </ol>
        <Downloads />
      </section>

      <section className="plain">
        <h2>Good to know first</h2>
        <dl>
          <div><dt>What leaves your computer</dt><dd>Your voice is turned into text on your computer. What you ask, and what Nova reads to answer it, goes to the model you chose.</dd></div>
          <div><dt>What is off</dt><dd>Memory, phone control and posting for you stay off until you turn them on.</dd></div>
          <div><dt>How early this is</dt><dd>One person built Nova and uses it every day on Ubuntu 26.04. The Windows version is built and started automatically, but has had less real use lately.</dd></div>
          <div><dt>The voice in the film</dt><dd>That is an optional online voice. Without it, Nova speaks with one that runs on your computer.</dd></div>
        </dl>
      </section>

      <section className="index">
        <h2>The guide</h2>
        <div className="groups">
          {GROUPS.map((g) => (
            <div key={g.name}>
              <h3>{g.name}</h3>
              <ul>{PAGES.filter((p) => p.group === g.name).map((p) => <li key={p.slug}><Link href={p.href} transitionTypes={["forward"]}>{p.title}</Link></li>)}</ul>
            </div>
          ))}
        </div>
      </section>

      <footer>
        <div>
          <h2>Questions?</h2>
          {contact
            ? <p>Write to <a href={`mailto:${contact}`}>{contact}</a>, or <a href={`${REPO}/issues`}>open an issue</a>.</p>
            : <p><a href={`${REPO}/issues`}>Open an issue</a> and I’ll answer there.</p>}
        </div>
        <p className="small">Made by Aakshant Kumar. <a href={REPO}>Source code</a>, free for noncommercial use under <a href={`${REPO}/blob/linux-port/LICENSE.md`}>PolyForm Noncommercial 1.0.0</a>.</p>
      </footer>
    </>
  );
}
