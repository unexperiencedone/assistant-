import createMDX from "@next/mdx";

// Two hosts. GitHub Pages serves the site from a folder, Vercel from the top of a domain.
// SITE_URL is the address search engines should keep; set it on both once there is one home.
const vercel = Boolean(process.env.VERCEL);
const base = vercel ? "" : "/assistant-";
const domain = process.env.VERCEL_PROJECT_PRODUCTION_URL;
const url = process.env.SITE_URL || (vercel && domain ? `https://${domain}` : "https://unexperiencedone.github.io/assistant-");

const withMDX = createMDX({ options: { remarkPlugins: ["remark-gfm"] } });

export default withMDX({
  output: "export",
  basePath: base,
  trailingSlash: true,
  pageExtensions: ["js", "jsx", "mdx"],
  images: { unoptimized: true },
  turbopack: { root: import.meta.dirname },
  env: { BASE: base, SITE_URL: `${url.replace(/\/+$/, "")}/` },
});
