/**
 * The knowledge CRUD dialogs (W5 Task 4) — the editing layer the lore graph
 * and the dossiers mount, ported onto the modal discipline the writing
 * dialogs speak (TreeDialogs / NewBookDialog / LeaveGuardDialog): the form
 * weight for the edits (labelled fields, focus on the first answer, Tab wraps,
 * busy holds every close path, a refusal keeps the answers and names the
 * loss-free error with a retry) and the destructive calm for the deletes and
 * the merge (role="alertdialog", focus on the safe answer, Escape cancels,
 * the scrim does NOT dismiss, the consequence named before it happens). The
 * keyboard discipline rides the shell's one home (`@shell/ui/modalKeys`):
 * the trap and the wrap shared, the Escape answer each dialog's own, and a
 * held answer spoken instead of swallowed (#1024).
 *
 * The sources archive (W5 Task 6) mounts the same destructive family for
 * its document delete — one home for the discipline, the document's own
 * words (the chunk consequence) in the knowledge catalog.
 *
 * The DIRTY-STATE RULE the edits carry: pristine keeps the scrim/Escape close;
 * any typed change refuses both silent paths and holds the cross unavailable,
 * so only Abbrechen and Speichern answer while edits stand. The confirms carry
 * no typed prose — their choices are selections, and Escape cancels unless busy.
 *
 * Every mutation fires the REAL client call through the shell's query seam
 * (useUpdateEntity / useDeleteEntity / useAddRelation / useUpdateRelation /
 * useDeleteRelation / useMergeEntities); each invalidates on settling, so the
 * graph and the dossiers refetch the server's truth — no optimistic mutation,
 * the deterministic layout recomputes on the refetched rows. A 409 on an edge
 * is named as the duplicate it is (the mutation carries the status), never an
 * outage. Every close returns focus to the opener; a trigger the write itself
 * retired (a deleted row) is simply not focused, the shelf's own rule.
 *
 * New-entity creation (W9) moved to `entityCreate/` in Task 11; this module
 * keeps the shared modal frame it rides (`Modal`, `FormHeader`, `Spinner`,
 * `INPUT`, the schema's bounds) beside the edit, delete and merge family.
 *
 * The module imports no other capability (rule 1): the busy spinner and the
 * error line are re-owned here on the shell's tokens, the writing family's
 * geometry, speaking the knowledge catalog's own words.
 *
 * Test seams: the create dialog's stable hooks are `entity-create-…`
 * `data-testid`s, the house convention; they live beside the dialog in
 * `entityCreate/`.
 */

export { DeleteDocumentDialog } from "./documentDialogs";
export { DeleteEntityDialog, EditEntityDialog } from "./entityDialogs";
export { FormHeader, INPUT, Modal, NAME_MAX, RELATION_TYPE_MAX, Spinner } from "./dialogPrimitives";
export { CreateRelationDialog, DeleteRelationDialog, EditRelationDialog, MergeDialog } from "./relationDialogs";
