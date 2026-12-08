/**
 * The embedding half's slot in the connection step's frame. Task 8 ships the
 * frame and the gate; Task 9 replaces this placeholder body with the real
 * face — the two catalog cards from `GET /api/settings/embedding-catalog`,
 * the licence gate, the download, the green probe (boards 1–4 and 7 of the
 * `narrare-connection-step` round). Only the seam lives here already: the
 * face reports its green verdict upward through `onGreen`, and the step's
 * "Weiter" gate ANDs it with the LLM face's. The placeholder reports no
 * green, so the gate stays closed until the real face lands.
 */
export function EmbeddingFace({ onGreen: _onGreen }: { onGreen: (green: boolean) => void }) {
  return null;
}
