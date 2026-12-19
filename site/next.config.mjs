import createMDX from "@next/mdx";

// Served from https://unexperiencedone.github.io/assistant-/ as plain files.
const withMDX = createMDX({ options: { remarkPlugins: ["remark-gfm"] } });

export default withMDX({
  output: "export",
  basePath: "/assistant-",
  trailingSlash: true,
  pageExtensions: ["js", "jsx", "mdx"],
  images: { unoptimized: true },
  turbopack: { root: import.meta.dirname },
  env: { BASE: "/assistant-" },
});
