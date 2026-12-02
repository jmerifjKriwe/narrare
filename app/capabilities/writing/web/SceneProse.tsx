/** The ghost's pending face: the parsed `scene-prose/2` document, drawn with
 *  the same nodes acceptance inserts — never the raw authoring markers. */
import type { ReactNode } from "react";

import type { Block, Document, Inline } from "@shell/lib/content";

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

function BlockNode({ block }: { block: Block }) {
  switch (block.type) {
    case "paragraph":
      return (
        <p>
          <InlineNodes nodes={block.children} />
        </p>
      );
    case "thematicBreak":
      return <hr aria-hidden="true" className="my-4 border-rule" />;
    case "list":
      return (
        <>
          {block.ordered ? (
            <ol start={block.start} className="scene-prose-list">
              {block.items.map((item, index) => (
                <li key={index}>
                  {item.map((child, childIndex) => (
                    <BlockNode key={childIndex} block={child} />
                  ))}
                </li>
              ))}
            </ol>
          ) : (
            <ul className="scene-prose-list">
              {block.items.map((item, index) => (
                <li key={index}>
                  {item.map((child, childIndex) => (
                    <BlockNode key={childIndex} block={child} />
                  ))}
                </li>
              ))}
            </ul>
          )}
        </>
      );
    default:
      return null;
  }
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
        return <BlockNode key={index} block={block} />;
      })}
      {!lastIsParagraph ? trailing : null}
    </>
  );
}
