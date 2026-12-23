import { BASE, NAME, TEXT } from "@/lib/site";
export const dynamic = "force-static";
export default function manifest() {
  return { name: NAME, short_name: NAME, description: TEXT, start_url: `${BASE}/`, scope: `${BASE}/`, display: "browser", background_color: "#10302a", theme_color: "#10302a",
    icons: [192, 512].map((n) => ({ src: `${BASE}/icon-${n}.png`, sizes: `${n}x${n}`, type: "image/png" })) };
}
