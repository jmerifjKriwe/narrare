/**
 * The one markdown components map the shell's modal dialogs render
 * remote or source text through (`ReleaseNotesDialog` and
 * `HelpCentreDialog`): the project's type scale on the shell's tokens,
 * no typography plugin, and no raw-HTML plugin — react-markdown's
 * default escaping is the security boundary, so a `<script>` in a body
 * stays text.
 *
 * Two rendering rules travel with the map, because an `<img>` in a modal
 * body would fetch on open: an image becomes a link rather than an
 * `<img>` (the reader's click is the request), an image already inside
 * a link is that link's text (never a second, nested anchor), and a
 * source or href that sanitized to empty renders its children as text —
 * `href=""` would point at this page.
 *
 * The dialogs differ only in where the body's headings land: the
 * release dialog's title is the panel's first heading, so a raw `<h1>`
 * becomes the panel's second level (`headingOffset` 1, ranks 1–3 styled,
 * deeper ranks keep react-markdown's bare default); the help centre
 * stands a topic title between the dialog title and the body, so the
 * same ranks shift one level deeper (`headingOffset` 2) and deeper
 * ranks clamp at `<h6>`. The rank-3 size differs as the two dialogs
 * already diverged when the map was copied into the help centre — the
 * factory keeps each dialog's current face rather than silently
 * restyling either.
 */
import { createContext, createElement, useContext, type ReactNode } from "react";
import type { Components } from "react-markdown";

import { FOCUS } from "../ui/card";

/** Whether a markdown node is rendered inside a link: an image inside a
 *  link is that link's text, never a second, nested anchor. */
const INSIDE_LINK = createContext(false);

const HEADING_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6"] as const;
type HeadingTag = (typeof HEADING_TAGS)[number];

const RANK_ONE = "mb-3 mt-5 text-title font-semibold text-foreground first:mt-0";
const RANK_TWO = "mb-2 mt-5 text-emph font-semibold text-foreground first:mt-0";
const RANK_THREE_RELEASE = "mb-2 mt-4 text-label font-semibold text-foreground first:mt-0";
const RANK_THREE_HELP = "mb-2 mt-4 text-meta font-semibold text-foreground first:mt-0";
const DEEP_META = "mb-2 mt-3 text-meta font-semibold text-foreground first:mt-0";
const DEEP_EYEBROW = "mb-2 mt-3 text-eyebrow font-semibold text-foreground first:mt-0";

function renderHeading(tag: HeadingTag, className: string, children: ReactNode) {
  return createElement(tag, { className }, children);
}

/** A body image, never fetched on open: inside a link it is the link's
 *  text; outside one it is a link of its own, unless its source sanitized
 *  to empty — `href=""` would point at this page, so that image is text. */
function MarkdownImage({ alt, src }: { alt?: string | undefined; src?: string | undefined }) {
  const insideLink = useContext(INSIDE_LINK);
  const label = alt !== undefined && alt.trim() !== "" ? alt : (src ?? "");
  if (insideLink || src === undefined || src === "") {
    return <span>{label}</span>;
  }
  return (
    <a
      href={src}
      target="_blank"
      rel="noreferrer"
      className={`text-primary underline underline-offset-2 hover:text-foreground ${FOCUS}`}
    >
      {label}
    </a>
  );
}

export function markdownComponents(headingOffset: 1 | 2): Components {
  const tagFor = (rank: number): HeadingTag =>
    HEADING_TAGS[Math.min(rank + headingOffset, 6) - 1] as HeadingTag;
  return {
    h1: ({ children }) => renderHeading(tagFor(1), RANK_ONE, children),
    h2: ({ children }) => renderHeading(tagFor(2), RANK_TWO, children),
    h3: ({ children }) =>
      renderHeading(tagFor(3), headingOffset === 1 ? RANK_THREE_RELEASE : RANK_THREE_HELP, children),
    ...(headingOffset === 1
      ? {}
      : {
          h4: ({ children }: { children?: ReactNode }) => renderHeading(tagFor(4), DEEP_META, children),
          h5: ({ children }: { children?: ReactNode }) =>
            renderHeading(tagFor(5), DEEP_EYEBROW, children),
          h6: ({ children }: { children?: ReactNode }) =>
            renderHeading(tagFor(6), DEEP_EYEBROW, children),
        }),
    p: ({ children }) => (
      <p className="mb-3 text-body leading-relaxed text-foreground last:mb-0">{children}</p>
    ),
    ul: ({ children }) => (
      <ul className="mb-3 list-disc space-y-1 pl-5 text-body text-foreground">{children}</ul>
    ),
    ol: ({ children }) => (
      <ol className="mb-3 list-decimal space-y-1 pl-5 text-body text-foreground">{children}</ol>
    ),
    li: ({ children }) => <li className="leading-relaxed">{children}</li>,
    a: ({ href, children }) =>
      href === undefined || href === "" ? (
        <>{children}</>
      ) : (
        <INSIDE_LINK.Provider value={true}>
          <a
            href={href}
            target="_blank"
            rel="noreferrer"
            className={`text-primary underline underline-offset-2 hover:text-foreground ${FOCUS}`}
          >
            {children}
          </a>
        </INSIDE_LINK.Provider>
      ),
    code: ({ children }) => (
      <code className="rounded-[var(--radius-sm)] bg-surface-container-low px-1 py-0.5 font-mono text-meta text-foreground">
        {children}
      </code>
    ),
    img: MarkdownImage,
    pre: ({ children }) => (
      <pre className="mb-3 overflow-x-auto rounded-[var(--radius-sm)] bg-surface-container-low p-3 font-mono text-meta text-foreground">
        {children}
      </pre>
    ),
  };
}
