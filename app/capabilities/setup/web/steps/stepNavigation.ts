/** The radio groups' read of the next stop: resolve `next` in `order` and
 *  choose it, or choose nothing when there is no such stop. Returns the
 *  chosen id so the caller can move focus to it. */
export function chooseStepByIndex<T extends string>(
  order: readonly T[],
  next: number,
  choose: (id: T) => void,
): T | undefined {
  const id = order[next];
  if (id === undefined) return undefined;
  choose(id);
  return id;
}
