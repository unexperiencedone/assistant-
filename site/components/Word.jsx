import Link from "next/link";
import { ViewTransition } from "react";
import mark from "@/lib/made/wordmark";

export default function Word() {
  return (
    <ViewTransition name="word" share="word" default="none">
      <Link className="word" href="/" aria-label="Nova, home" transitionTypes={["back"]} dangerouslySetInnerHTML={{ __html: mark }} />
    </ViewTransition>
  );
}
