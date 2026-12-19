import Link from "next/link";

export default function Missing() {
  return (
    <main id="main" className="missing">
      <h1>There’s nothing at this address.</h1>
      <p>The page may have moved. The <Link href="/docs/">guide</Link> has a search, and the <Link href="/">front page</Link> has the downloads.</p>
    </main>
  );
}
