/**
 * The update check's interval, as the web states it.
 *
 * Mirrored from the settings schema's own bounds (`ge`/`le`, from the kernel
 * constants) and the kernel's product default: a capability never imports
 * another capability's Python, so the web keeps its copy.
 * `UpdatesSection.contract.test.ts` pins the bounds and the null-reset value
 * against the committed API document, so a backend change cannot leave this
 * mirror behind.
 */
export const UPDATE_INTERVAL_MIN = 1;
export const UPDATE_INTERVAL_MAX = 365;

/** The product default the row carries when the column is unset. */
export const UPDATE_INTERVAL_DEFAULT = 7;
