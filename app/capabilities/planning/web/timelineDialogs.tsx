/**
 * The timeline CRUD dialogs (W6 Task 3) — the planning capability's editing
 * layer, ported onto the modal discipline the house dialogs speak (the
 * writing and knowledge families): the form weight for the create and the
 * edit (labelled fields, focus on the first answer, Tab wraps, busy holds
 * every close path, a refusal keeps the answers and names the loss-free
 * error with a retry) and the destructive calm for the delete
 * (role="alertdialog", focus on the safe answer, Escape cancels, the scrim
 * does NOT dismiss, the loss named before it happens). The keyboard
 * discipline is the shared Dialog's (`@shell/ui/dialog` over
 * `@shell/ui/modalKeys`): the trap and the wrap shared, the Escape answer
 * each dialog's own and a held one spoken instead of swallowed (#1024).
 *
 * The fields are the row's real ones only — the title (never blank, the
 * chapters' rule), the free-text date label with its hint, the
 * description, the optional chapter link, the free-text character names
 * (committed as chips on Enter, comma or blur — plain text, no KB
 * linkage; the pending draft rides the form's state so the dirty-close
 * guard sees it), and the manual position (empty = unordered, listed
 * last).
 * The create POSTs the whole writer-facing row; the edit PUTs ONLY the
 * dirtied fields — the client's mirror of the server's `model_fields_set`
 * contract, a carried null clearing the chapter link or the position
 * (TimelineEventChanges in the query seam). The edit carries the
 * destructive remove as the draft's inspector does; it hands the event to
 * the page, which opens the confirm.
 *
 * The module imports no other capability (rule 1): the frame is the
 * shared Dialog wearing this family's faces as slot content
 * (`timelinePrimitives`), the error line stays re-owned there on the
 * shell's tokens, and the words are the planning catalog's own.
 */

export { CreateEventDialog, DeleteEventDialog, EditEventDialog } from "./eventDialogs";
