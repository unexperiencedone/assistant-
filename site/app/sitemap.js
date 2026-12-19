import { PAGES } from "@/lib/docs";
import { URL } from "@/lib/site";

export const dynamic = "force-static";
export default function sitemap() {
  return [{ url: URL }, ...PAGES.map((p) => ({ url: `${URL}${p.href.slice(1)}` }))];
}
