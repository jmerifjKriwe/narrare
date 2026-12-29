/**
 * The entity dossier's rendered body — `entity-dossier/1` as React nodes.
 *
 * `entity.content` is canonical Markdown, never a paragraph to escape. This
 * component parses it through the shared pipeline, so the dossier, the card
 * excerpt, the graph snippet and search all read the same tree and the same
 * plain-text projection. Headings are shifted into the page's outline: the
 * highest remaining content heading maps to H3, the rest follow, so the
 * entity name (H2) stays the single parent.
 *
 * Links render as anchors with `rel="noopener noreferrer"`; the normalizer
 * already refused every scheme but http, https and mailto, and the renderer
 * refuses them a second time.
 */
import { useMemo, type ReactNode } from "react";

import {
  canonicalize,
  projectText,
  type Block,
  type Document,
  type Inline,
} from "@shell/lib/content";

/** The highest content heading renders as H3, under the dossier's name H2. */
const HEADING_BASE = 3;

const BODY = "space-y-2.5 text-body leading-relaxed text-foreground";

function headingLevels(document: Document): number[] {
  return document.children.flatMap((block) => (block.type === "heading" ? [block.level] : []));
}

function InlineNodes({ nodes }: { nodes: Inline[] }): ReactNode {
  return nodes.map((node, index) => {
    switch (node.type) {
      case "text":
        return <span key={index}>{node.value}</span>;
      case "break":
        return <br key={index} />;
      case "emphasis":
        return (
          <em key={index}>
            <InlineNodes nodes={node.children} />
          </em>
        );
      case "strong":
        return (
          <strong key={index}>
            <InlineNodes nodes={node.children} />
          </strong>
        );
      case "link":
        return (
          <a
            key={index}
            href={node.url}
            rel="noopener noreferrer"
            className="underline underline-offset-2 hover:text-foreground"
          >
            <InlineNodes nodes={node.children} />
          </a>
        );
      default:
      return null;
    }
  });
}

function Heading({ level, children }: { level: number; children: ReactNode }): ReactNode {
  const className = "font-semibold text-foreground";
  switch (level) {
    case 3:
      return <h3 className={className}>{children}</h3>;
    case 4:
      return <h4 className={className}>{children}</h4>;
    case 5:
      return <h5 className={className}>{children}</h5>;
    default:
      return <h6 className={className}>{children}</h6>;
  }
}

function BlockNodes({ blocks, minLevel }: { blocks: Block[]; minLevel: number }): ReactNode {
  return blocks.map((block, index) => {
    switch (block.type) {
      case "paragraph":
        return (
          <p key={index}>
            <InlineNodes nodes={block.children} />
          </p>
        );
      case "heading":
        return (
          <Heading key={index} level={Math.min(6, HEADING_BASE + Math.max(0, block.level - minLevel))}>
            <InlineNodes nodes={block.children} />
          </Heading>
        );
      case "thematicBreak":
        return <hr key={index} role="presentation" className="my-3 border-rule" />;
      case "blockquote":
        return (
          <blockquote key={index} className="border-l-2 border-rule pl-3 italic text-muted">
            <div className={BODY}>
              <BlockNodes blocks={block.children} minLevel={minLevel} />
            </div>
          </blockquote>
        );
      case "list": {
        const Tag = block.ordered ? "ol" : "ul";
        return (
          <Tag
            key={index}
            start={block.ordered ? block.start : undefined}
            className={`ml-5 space-y-1 ${block.ordered ? "list-decimal" : "list-disc"}`}
          >
            {block.items.map((item, itemIndex) => (
              <li key={itemIndex}>
                <div className={BODY}>
                  <BlockNodes blocks={item} minLevel={minLevel} />
                </div>
              </li>
            ))}
          </Tag>
        );
      }
      default:
      return null;
    }
  });
}

/** The rendered dossier body; callers decide the empty face from
 *  `dossierPlainText`, so an all-marker body never invents content. */
export function DossierBody({ content, name }: { content: string; name: string }) {
  const document = useMemo(
    () => canonicalize(content, "entity-dossier/1", { name }).document,
    [content, name],
  );
  const levels = headingLevels(document);
  const minLevel = levels.length === 0 ? 1 : Math.min(...levels);
  return (
    <div className={BODY}>
      <BlockNodes blocks={document.children} minLevel={minLevel} />
    </div>
  );
}

// Search runs this per entity on every keystroke; one bounded cache keeps
// the parse off the typing path without holding an unbounded canon.
const PLAIN_CACHE_LIMIT = 500;
const plainCache = new Map<string, string>();

/** The plain text every display/search surface reads instead of the raw body. */
export function dossierPlainText(content: string, name: string): string {
  const key = `${name}\u0000${content}`;
  const cached = plainCache.get(key);
  if (cached !== undefined) return cached;
  const value = projectText(content, "entity-dossier/1", { name });
  if (plainCache.size >= PLAIN_CACHE_LIMIT) plainCache.clear();
  plainCache.set(key, value);
  return value;
}

/** The card excerpt: the projection with its line structure collapsed. */
export function dossierExcerpt(content: string, name: string): string {
  return dossierPlainText(content, name).replace(/\s+/g, " ").trim();
}

/** The graph node's first line, from the projection — never a marker. */
export function dossierSnippet(content: string, name: string): string {
  const first = dossierPlainText(content, name)
    .split("\n")
    .map((line) => line.trim())
    .find((line) => line !== "");
  return first ?? "";
}
