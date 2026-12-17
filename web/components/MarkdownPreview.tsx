/**
 * The shell's Markdown preview face for capability surfaces: the shared
 * components map at the help centre's heading offset (2), so a capability
 * page previews Markdown exactly as the dialogs render it — and never
 * imports react-markdown across the resolution boundary itself.
 */
import ReactMarkdown from "react-markdown";

import { markdownComponents } from "./markdownComponents";

const MARKDOWN = markdownComponents(2);

export function MarkdownPreview({ children }: { children: string }) {
  return <ReactMarkdown components={MARKDOWN}>{children}</ReactMarkdown>;
}