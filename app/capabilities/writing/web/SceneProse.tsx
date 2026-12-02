/** The ghost's pending face: the parsed `scene-prose/1` document, drawn with
 *  the same nodes acceptance inserts — never the raw authoring markers. */
import type { ReactNode } from "react";

import type { Document, Inline } from "@shell/lib/content";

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
          <span key={index}>
            <InlineNodes nodes={node.children} />
          </span>
        );
    }
  });
}

export function SceneProse({
  document,
  trailing,
}: {
  document: Document;
  trailing?: ReactNode;
}) {
  const last = document.children.length - 1;
  const lastIsParagraph = document.children[last]?.type === "paragraph";
  return (
    <>
      {document.children.map((block, index) => {
        if (block.type === "paragraph") {
          return (
            <p key={index}>
              <InlineNodes nodes={block.children} />
              {index === last ? trailing : null}
            </p>
          );
        }
        if (block.type === "thematicBreak") {
          return <hr key={index} aria-hidden="true" className="my-4 border-rule" />;
        }
        return null;
      })}
      {!lastIsParagraph ? trailing : null}
    </>
  );
}
