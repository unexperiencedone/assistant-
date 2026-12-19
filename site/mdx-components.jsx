import Link from "next/link";
import { Children, cloneElement, isValidElement } from "react";
import Code from "@/components/Code";
import Sheet from "@/components/Sheet";
import { slug } from "@/lib/slug";

const text = (node) => Children.toArray(node).map((n) => (isValidElement(n) ? text(n.props.children) : n)).join("");
const kids = (node) => Children.toArray(node).filter(isValidElement);

// Each cell carries its column's name, so a phone can show a row as a block.
function Table({ children }) {
  const [head, body] = kids(children);
  const names = kids(kids(head.props.children)[0].props.children).map(text);
  const rows = kids(body.props.children).map((row) => cloneElement(row, {}, kids(row.props.children).map((cell, i) => cloneElement(cell, { "data-label": names[i] }))));
  return <div className={`wide ${names.length > 2 ? "many" : ""}`} tabIndex={0}><table>{head}{cloneElement(body, {}, rows)}</table></div>;
}

const parts = {
  wrapper: ({ children }) => <Sheet>{children}</Sheet>,
  h2: ({ children }) => <h2 id={slug(text(children))}>{children}</h2>,
  pre: ({ children }) => <Code>{children}</Code>,
  table: Table,
  a: ({ href, children }) => (href.startsWith("/") ? <Link href={href} transitionTypes={["forward"]}>{children}</Link> : <a href={href}>{children}</a>),
};
export const useMDXComponents = () => parts;
