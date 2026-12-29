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
      default:
      return null;
    }
  });
}

function ParagraphNode({
  block,
  trailing,
}: {
  block: Extract<Block, { type: "paragraph" }>;
  trailing?: ReactNode;
}) {
  return (
    <p>
      <InlineNodes nodes={block.children} />
      {trailing}
    </p>
  );
}

function ListBlock({ block }: { block: Extract<Block, { type: "list" }> }) {
  const Tag = block.ordered ? "ol" : "ul";
  return (
    <Tag className="scene-prose-list" {...(block.ordered ? { start: block.start } : {})}>
      {block.items.map((item, index) => (
        <li key={index}>
          {item.map((child, childIndex) => (
            <BlockNode key={childIndex} block={child} />
          ))}
        </li>
      ))}
    </Tag>
  );
}

function BlockNode({ block }: { block: Block }) {
  switch (block.type) {
    case "paragraph":
      return <ParagraphNode block={block} />;
    case "thematicBreak":
      return <hr role="presentation" className="my-4 border-rule" />;
    case "list":
      return <ListBlock block={block} />;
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
      {document.children.map((block, index) =>
        block.type === "paragraph" ? (
          <ParagraphNode
            key={index}
            block={block}
            trailing={index === last ? trailing : undefined}
          />
        ) : (
          <BlockNode key={index} block={block} />
        ),
      )}
      {!lastIsParagraph ? trailing : null}
    </>
  );
}
