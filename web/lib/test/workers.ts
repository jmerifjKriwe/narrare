/**
 * How many test files Vitest runs at once. CI keeps the two-worker cap from
 * T5 (`docs/superpowers/plans/2026-11-22-web-unit-flakes.md`); local runs
 * used to fall back to Vitest's own default (cores - 1), which on a four-core
 * box left the runner's main process and any foreign work no room — under
 * that contention single tests crossed their 5000 ms budget (#1072).
 *
 * A local run therefore claims half the machine's available parallelism, so
 * the other half stays free for the main process and whatever else runs on
 * the box. The cap scales with the machine (eight cores → four workers)
 * instead of being a fixed two. Isolation is untouched: this only bounds how
 * many isolated files run at the same time.
 *
 * `NARRE_WEB_TEST_WORKERS` may lower the cap, never raise it: the point is
 * headroom, and a run that grabs more than its share is the failure again. A
 * value that is not a positive integer (`4x`, `2.9`, `0`, `-2`) is ignored
 * rather than parsed up to its numeric prefix.
 */
export function testWorkers(
  env: { CI?: string | undefined; NARRE_WEB_TEST_WORKERS?: string | undefined },
  parallelism: number,
): number {
  const cap = env.CI ? 2 : Math.max(1, Math.floor(parallelism / 2));
  const requested = Number(env.NARRE_WEB_TEST_WORKERS ?? "");
  return Number.isInteger(requested) && requested > 0 ? Math.min(requested, cap) : cap;
}
