/**
 * The one document-reload door (#1034). A route that failed cannot be
 * repaired from inside the React tree: a lazy chunk's failed module import
 * stays cached, and the boundary's children keep their element identity —
 * only a fresh document re-asks. The shell's error face is the caller; the
 * seam is a function so its unit test does not have to navigate jsdom.
 */
export function reloadDocument(): void {
  window.location.reload();
}
