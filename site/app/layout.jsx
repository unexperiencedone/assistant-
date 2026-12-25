import localFont from "next/font/local";
import "./globals.css";
import Release from "@/components/Release";
import { BASE, MAKER, NAME, TEXT, TITLE, URL } from "@/lib/site";

const mona = localFont({ src: "./fonts/mona-sans.woff2", weight: "200 900", variable: "--font-mona", display: "swap", declarations: [{ prop: "font-stretch", value: "75% 125%" }] });

export const metadata = {
  metadataBase: URL,
  title: { default: TITLE, template: `%s · ${NAME}` },
  description: TEXT,
  applicationName: NAME,
  authors: [{ name: MAKER.name, url: MAKER.site }],
  creator: MAKER.name,
  publisher: "Kaiketsu Tech",
  category: "technology",
  robots: { index: true, follow: true, googleBot: { index: true, follow: true, "max-image-preview": "large", "max-video-preview": -1, "max-snippet": -1 } },
  verification: { google: process.env.GOOGLE_VERIFICATION || "ZmWGt-xPRrOJjnBHw3S3vGMJFsrQPhxio2hTBER0Pf0" },
  icons: { icon: [{ url: `${BASE}/icon.svg`, type: "image/svg+xml" }, { url: `${BASE}/icon-192.png`, sizes: "192x192", type: "image/png" }], apple: `${BASE}/apple-icon.png` },
};
export const viewport = { themeColor: "#10302a" };

export default function Layout({ children }) {
  return (
    <html lang="en" className={mona.variable} data-scroll-behavior="smooth">
      <body>
        <a className="skip" href="#main">Skip to the page</a>
        {children}
        <Release />
      </body>
    </html>
  );
}
