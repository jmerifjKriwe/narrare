/**
 * The help centre dialog: the generated help registry (`help.ts` — the one
 * table the shell may read capabilities through) rendered as a modal on the
 * shell's modal discipline (`@shell/ui/modalKeys` — Tab wraps inside the
 * panel, Escape closes), the same discipline `ReleaseNotesDialog` keeps.
 *
 * The caller hands it a surface id; the topic list is `helpFor(surface,
 * locale)` in the active language, grouped by capability. The TopBar entry
 * passes the shared `help-centre` surface (every topic lists all 26);
 * a contextual door later passes its own surface and the same dialog lists
 * only that screen's topics. Selecting a topic loads its body through the
 * registry's lazy `?raw` import and renders it with `react-markdown` at its
 * defaults — no raw-HTML plugin, the default escaping is the security
 * boundary — styled by the same components map the release notes use, one
 * heading level deeper (the topic title stands between the dialog title
 * and the body's own headings). An image becomes a link rather than an
 * `<img>`, so opening the dialog never fetches on a topic's behalf.
 *
 * A topic with no translation in the active language arrives flagged
 * `fallback` (the registry answers the source language) and says so above
 * its body, instead of passing English off as the reader's language.
 *
 * Focus lands on the close button and returns to the opener on close or
 * unmount. The dialog is mounted only while it stands (the release-notes
 * discipline); `open` also stands it down when a caller keeps it mounted
 * and toggles visibility instead.
 */
import {
  createContext,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from "react";
import ReactMarkdown, { type Components } from "react-markdown";

import { helpFor, type HelpTopic } from "../lib/generated/help";
import { useTranslation } from "../lib/i18n";
import { activeLocale } from "../lib/locale";
import { useShellOverlay } from "../lib/shellOverlays";
import { FOCUS } from "../ui/card";
import { Icon } from "../ui/icons";
import { useModalKeys } from "../ui/modalKeys";

/** Whether a markdown node is rendered inside a link (the release-notes
 *  rule): an image inside a link there is that link's text, never a second,
 *  nested anchor. */
const INSIDE_LINK = createContext(false);

/** A body image, never fetched on open: inside a link it is the link's
 *  text; outside one it is a link of its own, unless its source sanitized
 *  to empty — `href=""` would point at this page, so that image is text. */
function HelpImage({ alt, src }: { alt?: string; src?: string }) {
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

/** The body's components: the project's type scale on the shell's tokens,
 *  no typography plugin. The topic title is the body's first heading, so a
 *  raw `<h1>` in a topic becomes the panel's third level; deeper headings
 *  keep shifting one level per step and clamp at `<h6>`. */
const MARKDOWN: Components = {
  h1: ({ children }) => (
    <h3 className="mb-3 mt-5 text-title font-semibold text-foreground first:mt-0">{children}</h3>
  ),
  h2: ({ children }) => (
    <h4 className="mb-2 mt-5 text-emph font-semibold text-foreground first:mt-0">{children}</h4>
  ),
  h3: ({ children }) => (
    <h5 className="mb-2 mt-4 text-meta font-semibold text-foreground first:mt-0">{children}</h5>
  ),
  h4: ({ children }) => (
    <h6 className="mb-2 mt-3 text-meta font-semibold text-foreground first:mt-0">{children}</h6>
  ),
  h5: ({ children }) => (
    <h6 className="mb-2 mt-3 text-eyebrow font-semibold text-foreground first:mt-0">{children}</h6>
  ),
  h6: ({ children }) => (
    <h6 className="mb-2 mt-3 text-eyebrow font-semibold text-foreground first:mt-0">{children}</h6>
  ),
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
    <code className="rounded bg-surface-container-low px-1 py-0.5 font-mono text-meta text-foreground">
      {children}
    </code>
  ),
  img: HelpImage,
  pre: ({ children }) => (
    <pre className="mb-3 overflow-x-auto rounded bg-surface-container-low p-3 font-mono text-meta text-foreground">
      {children}
    </pre>
  ),
};

type BodyState = Readonly<
  | { key: string; body: string }
  | { key: string; error: true }
>;

/** The group heading for a capability id from the registry: the id's own
 *  word, capitalised — a data label like the topic titles, not shell copy. */
function groupLabel(capability: string): string {
  return capability.charAt(0).toUpperCase() + capability.slice(1);
}

export function HelpCentreDialog({
  surface,
  open,
  onClose,
  returnFocusTo,
}: {
  /** The registry surface whose topics this dialog lists. */
  surface: string;
  open: boolean;
  onClose: () => void;
  /** The opener's control; focus returns here on close. */
  returnFocusTo?: RefObject<HTMLElement | null>;
}) {
  const t = useTranslation();
  const headingId = useId();
  const panelRef = useRef<HTMLDivElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  // The dialog registers as a shell overlay only while it stands, so the
  // page under the chrome keeps its capture-phase Escape listener down.
  useShellOverlay(open);
  useModalKeys(panelRef, onClose, { enabled: open });

  useEffect(() => {
    if (!open) return;
    opener.current =
      returnFocusTo?.current ??
      (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    closeRef.current?.focus();
    return () => {
      // An opener the click already took with it leaves focus to fall to
      // the shell's one main landmark, never to <body>.
      const target = opener.current?.isConnected === true
        ? opener.current
        : document.getElementById("main");
      target?.focus();
    };
  }, [open, returnFocusTo]);

  // The active locale subscribes through useTranslation above; the registry
  // answers it (or the source language, flagged fallback) per topic.
  const locale = activeLocale();
  const topics = useMemo<readonly HelpTopic[]>(
    () => helpFor(surface, locale),
    [surface, locale],
  );

  const groups = useMemo(() => {
    const byCapability = new Map<string, HelpTopic[]>();
    for (const topic of topics) {
      const group = byCapability.get(topic.capability);
      if (group === undefined) byCapability.set(topic.capability, [topic]);
      else group.push(topic);
    }
    return [...byCapability.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  }, [topics]);

  const [pickedId, setPickedId] = useState<string | null>(null);
  // The default selection is the first topic on screen — the first group
  // as displayed, not helpFor's cross-capability order.
  const selected =
    topics.find((topic) => topic.id === pickedId) ?? groups[0]?.[1]?.[0] ?? null;
  const selectedId = selected?.id ?? null;

  // Bodies arrive through the registry's lazy imports; a loaded body is
  // cached per locale and topic id so re-selecting it does not ask again
  // and a language switch never serves the previous language's text. A
  // load that lands after the reader moved on (or closed) is dropped.
  const bodyCache = useRef(new Map<string, string>());
  const [bodyState, setBodyState] = useState<BodyState | null>(null);
  // Re-activating the selected topic while its body stands in the error
  // state bumps the attempt counter, which re-runs the load effect below —
  // the error pane is a retry, never a dead end. A failed load is never
  // cached, so the retry asks again.
  const [attempt, setAttempt] = useState(0);

  // biome-ignore lint/correctness/useExhaustiveDependencies: attempt is the deliberate re-run key, not a value the body reads — re-activating a topic in its error state retries its load.
  useEffect(() => {
    if (!open || selectedId === null) return;
    const topic = topics.find((candidate) => candidate.id === selectedId);
    if (topic === undefined) return;
    const cacheKey = `${locale}:${topic.id}`;
    const cached = bodyCache.current.get(cacheKey);
    if (cached !== undefined) {
      setBodyState({ key: cacheKey, body: cached });
      return;
    }
    let cancelled = false;
    topic.load().then(
      (body) => {
        if (cancelled) return;
        bodyCache.current.set(cacheKey, body);
        setBodyState({ key: cacheKey, body });
      },
      () => {
        if (!cancelled) setBodyState({ key: cacheKey, error: true });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [open, topics, selectedId, locale, attempt]);

  if (!open) return null;

  // The shown body is the one loaded for this locale and topic; anything
  // else (still loading, or a previous language's text) reads as loading.
  const shownKey = selectedId !== null ? `${locale}:${selectedId}` : null;
  const body = bodyState !== null && bodyState.key === shownKey ? bodyState : null;
  const bodyText = body !== null && "body" in body ? body.body : null;

  // A topic whose body opens with its own title as a heading would print
  // the title twice (the pane's heading, then the body's). Once the body
  // is in, the pane heading stands down and the body's own heading leads.
  const opensWithTitle = ((): boolean => {
    if (bodyText === null || selected === null) return false;
    const firstLine = bodyText
      .split("\n")
      .map((line) => line.trim())
      .find((line) => line !== "");
    const heading = firstLine?.match(/^#{1,6}\s+(.*)$/)?.[1]?.replace(/[*`]/g, "").trim();
    return heading !== undefined && heading === selected.title;
  })();

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <button
        type="button"
        aria-label={t("shell.help.close")}
        onClick={onClose}
        className="absolute inset-0 bg-scrim backdrop-blur-[1px]"
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={headingId}
        data-testid="help-centre-dialog"
        className="relative flex max-h-[85vh] w-full max-w-4xl flex-col rounded-lg border border-border bg-surface-container-lowest shadow-overlay"
      >
        <div className="flex items-start justify-between gap-4 border-b border-rule px-6 py-4">
          <h2 id={headingId} className="flex items-center gap-2 text-title font-semibold text-foreground">
            <span className="text-primary">
              <Icon name="menuBook" size={18} />
            </span>
            {t("shell.help.title")}
          </h2>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label={t("shell.help.close")}
            className={`shrink-0 rounded p-1 text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
          >
            <Icon name="cross" />
          </button>
        </div>

        {topics.length === 0 ? (
          <div className="px-6 py-4">
            <p className="text-body leading-relaxed text-foreground">{t("shell.help.empty")}</p>
          </div>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col md:flex-row">
            <nav
              aria-label={t("shell.help.title")}
              className="max-h-56 shrink-0 overflow-y-auto border-b border-rule px-4 py-4 md:max-h-none md:w-72 md:border-b-0 md:border-r"
            >
              {groups.map(([capability, groupTopics]) => (
                <div key={capability} className="mb-4 last:mb-0">
                  <h3 className="mb-1.5 px-2.5 text-meta font-semibold uppercase tracking-wider text-muted">
                    {groupLabel(capability)}
                  </h3>
                  <ul className="space-y-0.5">
                    {groupTopics.map((topic) => {
                      const active = topic.id === selectedId;
                      return (
                        <li key={topic.id}>
                          <button
                            type="button"
                            aria-current={active ? "true" : undefined}
                            onClick={() => {
                              if (topic.id === selectedId && body !== null && "error" in body) {
                                setAttempt((count) => count + 1);
                              } else {
                                setPickedId(topic.id);
                              }
                            }}
                            className={`w-full rounded px-2.5 py-1.5 text-left text-label transition-colors ${FOCUS} ${
                              active
                                ? "bg-surface-container font-semibold text-primary"
                                : "text-foreground hover:bg-surface-container-low"
                            }`}
                          >
                            {topic.title}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ))}
            </nav>

            <div
              tabIndex={0}
              className={`min-h-0 flex-1 overflow-y-auto px-6 py-4 ${FOCUS}`}
            >
              {selected !== null && !opensWithTitle && (
                <h3 className="mb-3 text-emph font-semibold text-foreground">{selected.title}</h3>
              )}
              {selected?.fallback === true && (
                <p className="mb-3 rounded border border-rule bg-panel px-2.5 py-1.5 text-meta text-muted">
                  {t("shell.help.fallback")}
                </p>
              )}
              {body === null ? (
                <p role="status" className="text-body leading-relaxed text-foreground">
                  {t("shell.help.loading")}
                </p>
              ) : "error" in body ? (
                <p role="alert" className="text-body leading-relaxed text-foreground">
                  {t("shell.help.error")}
                </p>
              ) : (
                <ReactMarkdown components={MARKDOWN}>{bodyText}</ReactMarkdown>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
