/**
 * The unpopulated shelf — the `shelf-empty` draft's panel: the blank book
 * object under two soft glows, the du-tone invitation, and the two doors
 * (new book → Task 9's dialog, real; import → the import door, real since
 * contract 2.5, the same component the top bar mounts). The metrics strip above answers zero.
 *
 * The blank book is the draft's own object for the *absence* of a book —
 * ported as a static decoration (aria-hidden), not a BookCover: the cover
 * system speaks for real novels, and this one holds none. Its hover lift
 * is dropped (a hover would imply a clickability it lacks, the landing's
 * workroom precedent); its white rim is the cover system's dark-half rim,
 * transparent in light. The draft's „0 / 750" banner numbers are mock —
 * the shared banner placeholder stands neutral instead.
 *
 * The archive door (Task 8) is real — the `shelf-quick-menu` draft's
 * empty-shelf entry, a ghost text link that opens the list with
 * `include_archived` on, closing Task 7's carried gap (the archive was
 * unreachable from an empty active shelf). Once the archive has been asked
 * and holds nothing, the draft's own honest line answers („Keine ruhenden
 * Entwürfe") — never a dead door, never an invented count.
 */

import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import type { MouseEvent } from "react";
import { FOCUS, SERIF } from "@shell/ui/card";

import { ImportDoor, ImportDoorCard, type ImportDoorController } from "./ImportDoor";

/** The cover system's dark rim (BookCover's RIM): transparent in light. */
const RIM = "border-y border-r [border-color:var(--cover-rim)]";

/** The blank book — the draft's sepia object with its ribbon and seal. */
function BlankBook() {
  const t = useTranslation();
  return (
    <div
      aria-hidden="true"
      className={`relative my-6 flex h-72 w-48 shrink-0 flex-col justify-between overflow-hidden rounded-l-[var(--radius-sm)] rounded-r-[var(--radius-control)] bg-cover-sepia p-5 text-cover-sepia-ink [box-shadow:var(--cover-shadow)] ${RIM}`}
    >
      {/* The spine crease and the ribbon, the draft's own geometry. */}
      <div className="absolute inset-y-0 left-0 w-4 [background-image:var(--cover-crease-blank)]" />
      <div className="absolute right-8 top-0 h-14 w-4 rounded-b-[var(--radius-sm)] border-b border-primary/20 bg-secondary-container shadow-card" />
      <div className="relative z-10 pl-2 text-left">
        <span className="mb-1 block text-eyebrow uppercase tracking-widest opacity-70">
          {t("writing.shelf.empty.book.eyebrow")}
        </span>
        <div className="mb-3 h-0.5 w-8 bg-focus/80" />
        <span className="block text-meta italic opacity-70">{t("writing.shelf.empty.book.line")}</span>
      </div>
      <div className="relative z-10 my-auto flex flex-col items-center justify-center self-center pl-2 opacity-85">
        <div className="flex h-14 w-14 items-center justify-center rounded-full border border-dashed border-current/70">
          <Icon name="autoStories" size={28} />
        </div>
        <span className="mt-2 text-eyebrow uppercase tracking-widest">
          {t("writing.shelf.empty.book.leaf")}
        </span>
      </div>
      <div className="relative z-10 flex items-center justify-between pl-2 opacity-70">
        <span className="text-meta">{t("writing.shelf.empty.book.foot")}</span>
        <Icon name="editNote" size={16} />
      </div>
    </div>
  );
}

export function ShelfEmpty({
  archiveIncluded,
  onBrowseArchive,
  onNewBook,
  door,
}: {
  archiveIncluded: boolean;
  onBrowseArchive: () => void;
  onNewBook: (event: MouseEvent<HTMLButtonElement>) => void;
  door: ImportDoorController;
}) {
  const t = useTranslation();
  return (
    <section className="relative flex flex-col items-center justify-center overflow-hidden rounded-[var(--radius-surface)] border border-rule bg-surface-container-low p-6 text-center shadow-card lg:p-8">
      {/* The two soft glows — the draft's ambient depth, token pigments. */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -left-24 -top-24 h-80 w-80 rounded-full bg-cover-sepia opacity-5 blur-3xl"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-24 -right-24 h-80 w-80 rounded-full bg-primary opacity-5 blur-3xl"
      />
      <BlankBook />
      <div className="relative z-10 max-w-xl space-y-3">
        <h2 className={`${SERIF} text-3xl font-semibold tracking-tight text-primary`}>
          {t("writing.shelf.empty.title")}
        </h2>
        <p className={`${SERIF} text-body italic leading-relaxed text-muted`}>
          {t("writing.shelf.empty.body")}
        </p>
      </div>
      <div className="relative z-10 flex flex-wrap items-center justify-center gap-3 pt-4">
        {/* Task 9's dialog: the empty shelf's own door into the same modal
            the top bar opens — the page remembers it as the focus return. */}
        <button
          type="button"
          onClick={onNewBook}
          className={`inline-flex h-10 items-center gap-2 rounded-[var(--radius-control)] bg-primary px-5 text-label font-semibold text-primary-foreground shadow-card transition-opacity hover:opacity-95 ${FOCUS}`}
        >
          <Icon name="plus" size={18} />
          <span>{t("writing.shelf.newBook")}</span>
        </button>
        {/* The import door is real (2.5): the same door component the top
            bar mounts, over the ONE shared import state — the empty shelf's
            own way in. The panel keeps ONE door face consistent with its
            geometry: Panel A's idle card stands here while idle, and the
            trigger — the panel's prominent door — opens the picker
            straight away. When the door's card is opened at the top bar,
            the standing one steps aside: one face, never two. */}
        <ImportDoor
          label={t("writing.shelf.empty.import")}
          testId="shelf-import-empty-door"
          door={door}
          onTrigger={door.openPicker}
        />
      </div>
      {/* Panel B replaces Panel A while the one import runs: the standing
          card mounts only while idle, so no live browse control stands
          beside the busy face. */}
      {!door.cardOpen && !door.busy && (
        <div className="relative z-10 flex w-full justify-center pt-4">
          <ImportDoorCard testId="shelf-import-empty-door" door={door} />
        </div>
      )}
      {/* The archive door — real, the draft's ghost link. With the archive
          already asked and empty, the draft's own honest line stands. */}
      <div className="relative z-10 pt-4">
        {archiveIncluded ? (
          <p className="flex items-center justify-center gap-1.5 text-meta text-muted">
            <Icon name="archive" size={15} />
            <span>{t("writing.shelf.empty.archiveEmpty")}</span>
          </p>
        ) : (
          <button
            type="button"
            onClick={onBrowseArchive}
            className={`inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] px-3 py-1.5 text-label font-medium text-primary transition-colors hover:text-foreground hover:underline ${FOCUS}`}
          >
            <Icon name="archive" size={16} />
            <span>{t("writing.shelf.empty.archiveDoor")}</span>
            <Icon name="arrowRight" size={14} />
          </button>
        )}
      </div>
    </section>
  );
}
