import "./globals.css";
import { BASE, URL } from "@/lib/site";

const text = "Tell it the goal. It does the steps, and asks before it deletes, installs or sends. Free for Windows and Ubuntu.";
export const metadata = {
  metadataBase: URL,
  title: { default: "Nova, an assistant that lives on your computer", template: "%s · Nova" },
  description: text,
  icons: { icon: `${BASE}/mark.svg` },
  openGraph: { type: "website", title: "Nova, an assistant that lives on your computer", description: text, images: [`${URL}media/poster.jpg`] },
  twitter: { card: "summary_large_image" },
};
export const viewport = { themeColor: "#2f4a3e" };

export default function Layout({ children }) {
  return (
    <html lang="en" data-scroll-behavior="smooth">
      <body>
        <a className="skip" href="#main">Skip to the page</a>
        {children}
      </body>
    </html>
  );
}
