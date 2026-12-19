/**
 * The per-book quick menu — the `shelf-quick-menu` draft's four panels on
 * the shell's tokens, the filter popover's dialog discipline (Task 7).
 * One surface, two anchors: the grid card mounts it at the card's top-right
 * (the default wrapper), the hero mounts the very same menu in its header
 * row (`shelf-hero-menu`, #863) — only the wrapper's placement differs, so
 * the trigger, the popover, the confirm, the busy/error discipline and the
 * viewport clamp are shared, never duplicated. The hero never shows an
 * archived book (pickHero), so its menu always offers the three forward
 * actions; archiving the hero re-picks the next active book through the
 * same `["novels"]` refetch — no special case here.
 *
 * The „···" trigger (the draft's `more_vert`, a 28px target) opens a w-64
 * popover docked 4px under it: the „Buch-Optionen"
 * eyebrow, Duplizieren / Exportieren / Archivieren, a hairline, and the
 * honest meta line — „Letzter Export:" with the row's `last_exported_at`
 * localized, or the dash when none. An archived book swaps the header to
 * „Archivierte Optionen", the third row to Wiederherstellen (the primary
 * ink's hope signal), and the meta line to „Archiviert am:".
 *
 * Archivieren is reversible, never red: it opens the draft's confirm
 * popover („Ins Archiv stellen?", the book's own name in the body, ghost
 * Abbrechen + secondary Archivieren) — no modal, no alarm colour.
 * Wiederherstellen acts at once, the draft's symmetric return. While an
 * action runs the menu stays open, the acting row spins („… " + „Bitte
 * warten"), the rest wait dimmed. A refusal closes the menu and leaves the
 * draft's gentle error line under it — the muted danger as an accent rule
 * and symbol only, the loss-free message, and „Erneut versuchen", which
 * re-runs the action; an archive retry reopens its confirm first, clears the
 * notice and dispatches nothing until that confirm acts (#1015). Export
 * expands the format list under its row (the export-formats draft, Panel
 * A: ZIP, DOCX, ePub — the EXPORT_FORMATS table; PDF joins with its
 * writer); choosing a format
 * runs it with the Export row itself busy/disabled and the list closed
 * (Panel B), the menu stays open so the meta refetches, and the file lands
 * through the browser's download seam.
 *
 * Semantics: a non-modal dialog (`role="dialog"`, labelled, the trigger
 * `aria-haspopup`/`aria-expanded`/`aria-controls`); opening moves focus to
 * the first action (the confirm to its action button); Escape is staged
 * innermost-first (confirm → menu → trigger), an outside press closes
 * without stealing focus, and neither closes while an action is in flight.
 * The error line is a polite `role="alert"` on the card.
 *
 * Task 9: the surface now renders through the shared Menu (non-portal —
 * absolute in this wrapper as always) with its staged confirm, busy rows
 * and busy holds; this file keeps the writes, the error notice and the
 * caller-measured viewport clamp (fed to the panel via `panelStyle`).
 *
 * Icon faces (spec §6.9): the draft's Material names pin concepts, the app
 * keeps its own glyphs — content_copy → copy, inventory_2 → archive,
 * folder_zip → archive, description → document, expand_more → chevronDown,
 * unarchive → unarchive, more_vert → moreVert, download → export (the
 * pre-W0 export face), error_outline → warning (the set's failure face),
 * arrow/↺ → refresh; progress_activity is the shell's border spinner.
 */

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import type { Novel } from "@shell/lib/api/client";
import { formatDate } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import {
  EXPORT_FORMATS,
  exportAction,
  useArchiveNovel,
  useDuplicateNovel,
  useExportNovel,
  type ExportAction,
} from "./writingQuery";
import { Icon, type IconName } from "@shell/ui/icons";
import { FOCUS } from "@shell/ui/card";
import { Menu, type MenuEntry } from "@shell/ui/menu";

/** The meta line's date face — the draft's „14. Feb. 2026" grammar. */
const DATE_OPTS = { day: "numeric", month: "short", year: "numeric" } as const;

/** A quick-menu action. The export formats are the one table in
 *  writingQuery (EXPORT_FORMATS) — each contributes its `export-<format>`
 *  action here; the expander row itself only opens the format list (draft
 *  Panel A). Archive and restore share the one PATCH. */
type Action = "duplicate" | ExportAction | "archive" | "restore";

/** The table's actions are the quick menu's export family; the guard keeps
 *  the format rows one branch in the dispatch and the walk's classes. */
const isExportAction = (action: Action): action is ExportAction =>
  EXPORT_FORMATS.some((row) => exportAction(row.mode) === action);

/**
 * Hand a blob to the browser as a download: a temporary anchor with the
 * `download` attribute, clicked once, removed, its object URL revoked one
 * task later (the navigation reads the URL asynchronously). The pre-W0
 * interchange seam, kept — the archive lives in Downloads, not the page.
 */
function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function ShelfQuickMenu({
  novel,
  className = "absolute right-2 top-2 z-50",
}: {
  novel: Novel;
  /** The wrapper's anchor — the grid card's top-right by default; the hero
   *  passes `relative` to mount the same surface in its header row. The
   *  popover docks under the trigger and the clamp measures this wrapper,
   *  so every placement shares the one viewport discipline. */
  className?: string;
}) {
  const t = useTranslation();
  const [menuOpen, setMenuOpen] = useState(false);
  const [stagedKey, setStagedKey] = useState<string | null>(null);
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState<Action | null>(null);
  /** The export format list (draft Panel A): under the Export row, closed
   *  by default and closed again while a format runs (draft Panel B). */
  const [formatsOpen, setFormatsOpen] = useState(false);
  const triggerId = useId();
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const exportRowRef = useRef<HTMLButtonElement | null>(null);
  /** Export keeps the menu open, but its row was disabled while busy — the
   *  browser drops a disabled row's focus to the body. Once the ask settles
   *  and the row re-enables, focus returns to it so a keyboard reader is
   *  never stranded mid-menu. */
  const focusExportOnIdleRef = useRef(false);
  /** The popover overhangs its narrow card freely (the article carries no
   *  clip), but it must never leave the viewport: at the lg-band's leftmost
   *  column a right-aligned 256px menu would run off the left edge. Clamp
   *  its left edge into the viewport, measured from the trigger when a
   *  surface opens and on resize. `null` keeps the draft's right-0 anchor. */
  const [menuLeft, setMenuLeft] = useState<number | null>(null);

  const duplicate = useDuplicateNovel();
  const exportNovel = useExportNovel();
  const archive = useArchiveNovel();

  const archived = novel.archived_at != null;

  /** Close; `returnFocus` is the success path — an outside press leaves
   *  the focus where the reader put it (the Menu owns that path). A
   *  trigger unmounted by the refetch (the archived card left the grid) is
   *  simply not focused. */
  function close(returnFocus: boolean) {
    setMenuOpen(false);
    setStagedKey(null);
    setFormatsOpen(false);
    if (returnFocus) document.getElementById(triggerId)?.focus();
  }

  // Export's focus restore: the row re-enables when busy clears (this effect
  // runs after that render), so the focus lands on a live control, not the
  // disabled one the browser just blurred.
  useEffect(() => {
    if (busy === null && focusExportOnIdleRef.current) {
      focusExportOnIdleRef.current = false;
      exportRowRef.current?.focus();
    }
  }, [busy]);

  // Clamp the popover into the viewport — the leftmost lg-band card would
  // otherwise overhang off the left edge once the article's clip is gone.
  // Measured before paint (no flash at the wrong anchor), recomputed on
  // resize; the draft's right-aligned overhang stands wherever it fits.
  const surfaceVisible = menuOpen || error !== null;
  useLayoutEffect(() => {
    if (!surfaceVisible || wrapperRef.current === null) {
      setMenuLeft(null);
      return;
    }
    const compute = () => {
      const rect = wrapperRef.current?.getBoundingClientRect();
      if (!rect) return;
      const width = 256; // w-64
      const margin = 8;
      const desired = rect.right - width; // the draft's right-aligned anchor
      const clamped = Math.max(margin, Math.min(desired, window.innerWidth - width - margin));
      setMenuLeft(clamped - rect.left);
    };
    compute();
    window.addEventListener("resize", compute);
    return () => window.removeEventListener("resize", compute);
  }, [surfaceVisible]);

  /** Run an action: busy on its row, the menu open; success refetches the
   *  shelf (the hook invalidates `["novels"]`), a refusal leaves the card's
   *  error line. Export alone keeps the menu open — its meta line refreshes. */
  function run(action: Action) {
    setError(null);
    setBusy(action);
    const fail = () => {
      setBusy(null);
      setError(action);
      setMenuOpen(false);
      setStagedKey(null);
    };
    if (action === "duplicate") {
      duplicate.mutate(novel.id, {
        onSuccess: () => {
          setBusy(null);
          close(true);
        },
        onError: fail,
      });
    } else if (isExportAction(action)) {
      // The table defines every ExportAction, so the row is always found;
      // the guard is the checker's, never a runtime path.
      const row = EXPORT_FORMATS.find((candidate) => exportAction(candidate.mode) === action);
      if (row === undefined) return;
      setFormatsOpen(false);
      exportNovel.mutate(
        { novelId: novel.id, format: row.mode },
        {
          onSuccess: (data) => {
            downloadBlob(data.blob, data.filename);
            focusExportOnIdleRef.current = true;
            setBusy(null);
          },
          onError: fail,
        },
      );
    } else {
      archive.mutate(
        { novelId: novel.id, archived: action === "archive" },
        {
          onSuccess: () => {
            setBusy(null);
            close(true);
          },
          onError: fail,
        },
      );
    }
  }

  /** Where a refusal's loss-free line reads: every export format (the
   *  EXPORT_FORMATS table) shares the one export line, the rest map their
   *  own. */
  const errorKeyOf = (action: Action) =>
    isExportAction(action)
      ? "writing.shelf.menu.error.export"
      : ({
          duplicate: "writing.shelf.menu.error.duplicate",
          archive: "writing.shelf.menu.error.archive",
          restore: "writing.shelf.menu.error.restore",
        } as const)[action];

  /** The clamped horizontal anchor for every popover surface (menu,
   *  confirm, error notice) — they share the trigger's wrapper. */
  const surfaceStyle = menuLeft !== null ? { left: menuLeft, right: "auto" as const } : undefined;

  const staged = stagedKey !== null;
  const busyAny = busy !== null;
  const exportBusy = busy !== null && isExportAction(busy);

  /** One action row's label face — the draft's label geometry: the tone's
   *  icon span, then the label (the busy swap is the entry's busyLabel:
   *  the caller's ellipsis, the waiting word in the meta). */
  function rowLabel(icon: IconName, iconClass: string, text: string) {
    return (
      <span className="flex items-center gap-2.5">
        <span className={iconClass}>
          <Icon name={icon} size={16} />
        </span>
        {text}
      </span>
    );
  }

  const items: MenuEntry[] = [
    {
      type: "header",
      key: "eyebrow",
      content: archived ? t("writing.shelf.menu.titleArchived") : t("writing.shelf.menu.title"),
    },
    {
      key: "duplicate",
      label: rowLabel("copy", "text-muted", t("writing.shelf.menu.duplicate")),
      busy: busy === "duplicate",
      busyLabel: (
        <span className="font-medium text-foreground">{`${t("writing.shelf.menu.duplicate")} …`}</span>
      ),
      meta: busy === "duplicate" ? t("writing.shelf.menu.wait") : undefined,
      disabled: busyAny,
      keepOpenOnSelect: true,
      onSelect: () => run("duplicate"),
    },
    {
      key: "export",
      label: rowLabel("export", "text-muted", t("writing.shelf.menu.export")),
      busy: exportBusy,
      busyLabel: (
        <span className="font-medium text-foreground">{`${t("writing.shelf.menu.export")} …`}</span>
      ),
      meta: exportBusy ? (
        t("writing.shelf.menu.wait")
      ) : (
        <span
          aria-hidden="true"
          className={`inline-flex transition-transform ${formatsOpen ? "rotate-180" : ""}`}
        >
          <Icon name="chevronDown" size={14} />
        </span>
      ),
      // The row discloses the format list: its state must reach assistive
      // technology, not only the decorative chevron's rotation.
      expanded: formatsOpen,
      disabled: busyAny,
      keepOpenOnSelect: true,
      refCb: (node) => {
        exportRowRef.current = node;
      },
      onSelect: () => setFormatsOpen((open) => !open),
    },
    ...(formatsOpen && !exportBusy
      ? EXPORT_FORMATS.map((row) => ({
          key: exportAction(row.mode),
          label: rowLabel(row.icon, "text-muted", t(row.labelKey)),
          meta: <Icon name="export" size={14} />,
          disabled: busyAny,
          keepOpenOnSelect: true,
          onSelect: () => run(exportAction(row.mode)),
        }))
      : []),
    archived
      ? {
          key: "restore",
          label: rowLabel("unarchive", "text-primary", t("writing.shelf.menu.restore")),
          busy: busy === "restore",
          busyLabel: (
            <span className="font-medium text-foreground">{`${t("writing.shelf.menu.restore")} …`}</span>
          ),
          meta: busy === "restore" ? t("writing.shelf.menu.wait") : undefined,
          disabled: busyAny,
          keepOpenOnSelect: true,
          onSelect: () => run("restore"),
        }
      : {
          key: "archive",
          label: rowLabel("archive", "text-secondary", t("writing.shelf.menu.archive")),
          disabled: busyAny,
          confirm: {
            icon: (
              <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[var(--radius-sm)] border border-border bg-surface-container-low text-primary">
                <Icon name="archive" size={16} />
              </div>
            ),
            title: (
              <h4 className="text-label font-semibold leading-tight text-foreground">
                {t("writing.shelf.menu.confirm.title")}
              </h4>
            ),
            body: (
              <p className="mt-1 text-meta leading-snug text-muted">
                {t("writing.shelf.menu.confirm.body", { title: novel.title })}
              </p>
            ),
            confirmLabel: t("writing.shelf.menu.archive"),
            cancelLabel: t("writing.shelf.menu.confirm.cancel"),
            onConfirm: () => run("archive"),
            closeOnConfirm: false,
            initialFocus: "confirm",
            busy: busy === "archive",
          },
        },
    { type: "separator", key: "meta-separator" },
    {
      type: "content",
      key: "meta",
      content: (
        <div className="flex items-center justify-between px-2.5 py-1 text-meta text-muted">
          <span>{archived ? t("writing.shelf.menu.archivedAt") : t("writing.shelf.menu.lastExport")}</span>
          {archived ? (
            <span className="font-medium text-foreground">{formatDate(novel.archived_at as string, DATE_OPTS)}</span>
          ) : novel.last_exported_at != null ? (
            <span className="font-mono text-foreground">{formatDate(novel.last_exported_at, DATE_OPTS)}</span>
          ) : (
            <span className="font-mono">—</span>
          )}
        </div>
      ),
    },
  ];

  return (
    <div ref={wrapperRef} className={className}>
      <Menu
        role="dialog"
        label={
          staged
            ? t("writing.shelf.menu.confirm.title")
            : archived
              ? t("writing.shelf.menu.titleArchived")
              : t("writing.shelf.menu.title")
        }
        triggerLabel={t("writing.shelf.card.options")}
        triggerId={triggerId}
        triggerContent={<Icon name="moreVert" size={18} />}
        showTriggerIndicator={false}
        triggerClassName={({ open }) =>
          open
            ? `flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] border border-primary bg-surface text-primary shadow-card transition-colors ${FOCUS}`
            : `flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] border border-border bg-surface text-muted shadow-card transition-colors hover:text-foreground ${FOCUS}`
        }
        panelClassName={
          staged
            ? "absolute right-0 top-full z-50 mt-1 w-64 rounded-[var(--radius-surface)] border border-outline-variant bg-surface-container-lowest p-4 shadow-overlay"
            : "absolute right-0 top-full z-50 mt-1 w-64 rounded-[var(--radius-surface)] border border-outline-variant bg-surface-container-lowest p-1.5 shadow-overlay"
        }
        panelStyle={surfaceStyle !== undefined ? { ...surfaceStyle, width: 256 } : { width: 256 }}
        wrapperClassName="contents"
        headerEntryClassName="mb-1 border-b border-rule px-2.5 py-1 text-eyebrow font-semibold uppercase tracking-wider text-muted"
        separatorClassName="my-1 border-t border-rule"
        metaClassName="ml-auto text-meta text-muted"
        itemClassName={({ key, busy: rowBusy, disabled }) => {
          // Draft Panel A: the format rows sit indented in the container
          // tone under the opened Export row (the flat Menu rows carry the
          // strip's face; no wrapper div exists between them).
          const index = EXPORT_FORMATS.findIndex((row) => exportAction(row.mode) === key);
          if (index !== -1) {
            // The strip's rules ride the table's position: the first row
            // carries the top rule, the last the bottom, any count works.
            const edgeClass = [
              index === 0 ? "border-t border-rule" : "",
              index === EXPORT_FORMATS.length - 1 ? "border-b border-rule" : "",
            ]
              .filter(Boolean)
              .join(" ");
            const stateClass = disabled ? "opacity-40" : "";
            return `ml-3 flex w-[calc(100%-0.75rem)] items-center gap-2.5 rounded-[var(--radius-sm)] ${edgeClass} bg-surface-container-low px-2.5 py-1.5 text-left text-meta text-foreground transition-colors hover:bg-surface-container ${stateClass} ${disabled ? "cursor-not-allowed" : ""} ${FOCUS}`;
          }
          const toneClass =
            key === "restore"
              ? "bg-primary/5 font-medium text-primary hover:bg-primary/10"
              : key === "archive"
                ? "text-secondary hover:bg-surface-container"
                : key === "export" && formatsOpen
                  ? "bg-surface-container font-medium text-primary hover:bg-surface-container"
                  : "text-foreground hover:bg-surface-container";
          const stateClass = rowBusy ? "bg-surface-container opacity-60" : disabled ? "opacity-40" : "";
          return `flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-label transition-colors ${toneClass} ${stateClass} ${disabled ? "cursor-not-allowed" : ""} ${FOCUS}`;
        }}
        stageClassName="flex items-start gap-2.5"
        stageDoorsClassName="mt-3 flex items-center justify-end gap-2 border-t border-rule pt-2"
        cancelClassName={({ busy: stageBusy }) =>
          `rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-meta text-muted transition-colors hover:bg-surface-container-low ${FOCUS} ${stageBusy ? "cursor-not-allowed opacity-50" : ""}`
        }
        confirmClassName={({ busy: stageBusy }) =>
          `inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-primary/20 bg-surface-container-low px-3 py-1.5 text-meta font-semibold text-primary transition-colors hover:bg-secondary-container ${FOCUS} ${stageBusy ? "cursor-not-allowed opacity-60" : ""}`
        }
        closeDisabled={busyAny}
        triggerDisabled={busyAny}
        open={menuOpen}
        onOpenChange={(next) => {
          // Opening dismisses a standing error notice for good — engaging
          // the menu is the reader's answer to it, so it never reappears
          // stale on the next close.
          if (next) setError(null);
          if (!next) setFormatsOpen(false);
          setMenuOpen(next);
        }}
        stagedConfirmKey={stagedKey}
        onStagedConfirmKeyChange={setStagedKey}
        items={items}
      />

      {/* The gentle error line under the closed menu — the muted danger as
          an accent rule and symbol only, the loss-free message, the retry
          that returns to the action's own entry point. Archive's retry
          reopens the drafted confirm WITHOUT dispatching the PATCH and
          clears the notice for good (#1015): the confirmation protects every
          path, the retry included; only the confirm's own action archives,
          and a later cancel + close never resurrects the discarded line.
          Opening the menu clears the notice too (the trigger's onClick), so
          it is dismissed by retry or by engaging the menu — never stale on a
          later close. */}
      {error !== null && !menuOpen && (
        <div
          role="alert"
          style={surfaceStyle}
          className="absolute right-0 top-full z-40 mt-1 w-64 rounded-[var(--radius-control)] border border-rule border-l-2 border-l-danger bg-surface-container-lowest p-2.5 shadow-overlay"
        >
          <div className="flex items-start gap-1.5">
            <span className="mt-0.5 shrink-0 text-danger">
              <Icon name="warning" size={14} />
            </span>
            <div className="flex-1">
              <p className="text-meta leading-tight text-foreground">{t(errorKeyOf(error))}</p>
              <button
                type="button"
                onClick={() => {
                  // #1015: an archive retry returns to the confirm and stops
                  // — the PATCH waits for the explicit confirm action, so the
                  // confirmation protects the retry path too. The other
                  // actions have no confirm; their retry re-runs directly.
                  if (error === "archive") {
                    setError(null);
                    setStagedKey("archive");
                    setMenuOpen(true);
                    return;
                  }
                  setStagedKey(null);
                  setMenuOpen(true);
                  run(error);
                }}
                className={`mt-1 inline-flex min-h-6 items-center gap-1 text-meta font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
              >
                {t("writing.shelf.error.retry")}
                <Icon name="refresh" size={12} />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
