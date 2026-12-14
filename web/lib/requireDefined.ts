/**
 * A value a caller has already proven present, bound without a condition:
 * loop bounds, literal lengths and regex captures name their absent case in
 * the type only, and a guard spelled out at every such site spends a branch
 * no test can take. The absent case is unreachable by construction — when a
 * proof stops holding, this fails loudly at the site instead of letting an
 * `undefined` travel onward typed as present.
 */
export function requireDefined<T>(value: T | undefined, message: string): T {
  if (value === undefined) throw new Error(message);
  return value;
}
