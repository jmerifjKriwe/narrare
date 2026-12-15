/**
 * The one language contract (D17, shelf row 12 / #892): the switcher UI,
 * the keyboard contract and the refusal restore, owned once in the shell.
 *
 * Four doors rode three capability-local copies of this contract — the
 * welcome's and the wizard header's pre-setup radio groups (the mirror
 * stands until the settings row exists), the provisioning step through the
 * header, and the shelf's post-setup row write. The app-wide chrome's
 * language chip is the fifth face (variante A, the light chrome draft's
 * tile 5 — the chip IS the switcher, not a passive indicator): it mounts
 * `LanguageChip` here, and the doors mount `LanguageSwitcher`, so a choice
 * made on any face is the same write, the same keyboard discipline and the
 * same honesty on refusal.
 *
 * The contract itself: a choice applies at once (the page speaks it before
 * the answer lands), then PATCHes the settings row. Before setup the row
 * cannot hold it — the structural 409 keeps the browser mirror
 * (`preSetupLocale.ts`), a landed write clears the mirror (the row is the
 * record from then on), and any other refusal restores the prior choice
 * and its mirror. Post-setup there is no mirror: the row is the record,
 * and every refusal — the 409 included — restores the prior language.
 * Success invalidates the cached settings row so the shell re-adopts the
 * written choice.
 *
 * The radio face keeps the doors' drafted geometry (the welcome's
 * separators, the wizard's compact pill) and the registry's order — the one
 * list the switcher, the settings cards and the manuscript segment read, so
 * no face keeps a code of its own. Its keyboard contract: arrows cycle and
 * wrap, Home/End jump to the ends, Space/Enter select; the move selects and
 * focuses, and the roving tabindex keeps the group one tab stop. The chip
 * face is a menu button (aria-haspopup="menu"): arrows walk the open menu
 * without choosing, Enter/Space/click choose and return focus to the
 * trigger, Escape closes innermost-first, an outside press closes without
 * stealing focus — the quick menu's popover discipline, on the draft's
 * tile-5 geometry.
 */
import {
  Fragment,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent,
} from "react";

import { client } from "./api/client";
import { registerCatalogReset } from "./catalog";
import { endonyms, localeOrder } from "./generated/catalogs";
import { useTranslation } from "./i18n";
import { useShellOverlay } from "./shellOverlays";
import {
  activateLocale,
  activeLocale,
  applyLocale,
  chosenLocale,
  subscribeLocale,
  targetLocale,
  type Locale,
} from "./locale";
import { readPreSetupLocale, storePreSetupLocale } from "./preSetupLocale";
import { queryClient, settingsReadRow, settingsRow, type SettingsPayload } from "./query";
import { requireDefined } from "./requireDefined";
import { Icon } from "../ui/icons";
import { useOptionalToast } from "../ui/toast";
import { FOCUS } from "../ui/card";

/**
 * The choice and the write, shared by every face. `preSetup` selects the
 * mirror contract (the welcome and the wizard, where the settings row does
 * not exist yet); the chrome's chip and the shelf's retired radio rode the
 * post-setup contract — the row is the record, no mirror.
 *
 * `next: null` is „Dem Browser folgen“ (the settings face's checkbox, W7):
 * the stored choice is dropped, the page turns to the browser's language at
 * once, and the write carries the schema's own null. The mirror contract has
 * no null face — pre-setup the mirror stands for a positive choice, so a
 * null there is a no-op — and a refusal restores the prior stored choice,
 * exactly like a language's refusal does.
 */
export function useLanguageChoice({ preSetup = false }: { preSetup?: boolean } = {}) {
  // Subscribing here is what makes a switch re-render every face at once —
  // one store, so the chip and the radios can never disagree. `chosen` is
  // the stored answer (null = the browser decides): the settings checkbox
  // reads its state off it, off the same store announcements.
  const locale = useSyncExternalStore(subscribeLocale, activeLocale, activeLocale);
  const chosen = useSyncExternalStore(subscribeLocale, chosenLocale, chosenLocale);
  // The failure sentence reads in the language on screen at the moment the
  // load fails — the one the reader still sees, since nothing was activated.
  const t = useTranslation();
  const toast = useOptionalToast();

  // The pre-setup mirror, adopted when the row holds no choice yet. The boot
  // has already hydrated it before its ready gate opened, so the first paint
  // is the mirror's language; a mount without that boot settles the
  // activation a microtask later.
  useLayoutEffect(() => {
    if (!preSetup || chosenLocale() !== null) return;
    const mirrored = readPreSetupLocale();
    // The mirror is a choice like any other: its catalog is loaded before
    // the language becomes active. The boot has usually hydrated it already,
    // so this resolves from the store without a request.
    if (mirrored !== null) void activateLocale(mirrored);
  }, [preSetup]);

  /** Apply and persist a choice — the one write every face makes. A
   *  language is already selected only when it is both the stored answer
   *  and the one on screen: after the boot's fallback the row can hold
   *  `fr` while the source shows, and a click on Français is a retry, not
   *  a dead click. The follow choice is selected while it is stored and
   *  its browser language is active; a null over a stored choice — and a
   *  stored choice over the follow — is the real change the write owes. */
  async function choose(next: Locale | null) {
    if (next === chosenLocale() && targetLocale(next) === activeLocale()) return;
    if (preSetup && next === null) return;
    // The choice stands in the settings caches at the click (#939): a save
    // whose click lands while the catalog is still on its way reads the row's
    // cache at that moment and must see the pending choice, never the
    // pre-switch answer. The reads already in flight are cancelled first
    // (#940) — an older answer landing after the patch would replace the
    // pending choice with pre-choice truth, and the cancellation's own revert
    // writes the pre-fetch state down, so the patch must come after it. The
    // abandoned answers' writes are dropped; the choice's own invalidation
    // refetch follows the write with the fresher truth. Every click is one
    // layer of the seam's own bookkeeping (see `beginLocaleLayer`): an unwind
    // later reveals the newest layer a write backs, never an abandoned row.
    void queryClient.cancelQueries({ queryKey: ["settings"] });
    const layer = beginLocaleLayer(next, preSetup);
    // A pre-setup language stands in the mirror until the row can hold it; a
    // post-setup browser-follow choice replaces a stale mirror with the row's
    // own null at the click, so the boot's re-run cannot read the leftover.
    if (preSetup && next !== null) storePreSetupLocale(next);
    if (!preSetup && next === null) storePreSetupLocale(null);
    // The language becomes active only once its catalog is here: a failed or
    // superseded load activates nothing, so this choice writes nothing.
    const outcome = await activateLocale(next);
    if (outcome === "failed") {
      settleLocaleLayer(layer);
      // D9: a catalog that cannot load is a transient operation failure —
      // the toast's error tone, not a warning beside a success check.
      toast?.show(t("errors.languageUnavailable"), "error");
      return;
    }
    if (outcome === "superseded") {
      // A newer choice owns the caches and the mirror now; this layer is
      // abandoned and restores nothing.
      layer.status = "superseded";
      return;
    }
    layer.status = "inflight";
    try {
      // One chain of writes: each choice's request waits for the one before
      // it, so the server applies them in click order, and a rejected older
      // write does not block the latest.
      await enqueueSettingsWrite(async () => {
        const { response } = await client.PATCH("/api/settings", { body: { locale: next } });
        // Setup required: the row cannot hold the choice yet — the mirror
        // stands, and no settings refetch is owed (the row did not change).
        if (preSetup && response.status === 409) {
          landLocaleLayer(layer, { setupRequired: true });
          return;
        }
        if (!response.ok) throw new Error(`refused: ${response.status}`);
        landLocaleLayer(layer);
      });
    } catch {
      settleLocaleLayer(layer);
    }
  }

  return { locale, chosen, choose };
}

/**
 * The module's one write chain: every choice's `PATCH /api/settings` waits
 * for the one before it, so the server applies the choices in click order and
 * the last click is the row's value. A rejected older write is swallowed for
 * the chain's sake — the latest still goes out — while its own caller still
 * sees the rejection and restores what the refusal owes.
 */
let settingsWrite: Promise<unknown> = Promise.resolve();

function enqueueSettingsWrite<T>(task: () => Promise<T>): Promise<T> {
  const run = settingsWrite.then(task, task);
  settingsWrite = run.then(
    () => undefined,
    () => undefined,
  );
  return run;
}

/**
 * The settings cache entries a choice moves at once (#939): the strict
 * `["settings", "read"]` entry whenever it holds a row — both save
 * surfaces (the profile form, the GoalSetter) read it at click time — and
 * the chrome's tolerant `["settings"]` entry when IT carries a locale.
 * Only an entry that holds a row is patched: a choice invents no row (the
 * strict family holds real answers only), and a tolerant entry without a
 * locale — the outage's dressed nulls read exactly like a stored follow —
 * is left for the landed refetch to reconcile. A `null` choice is a real
 * assertion (the row now follows the browser) and moves the entries like
 * any other.
 *
 * Every click is one LAYER of this seam's bookkeeping, kept until it
 * settles or is dropped: its `next` and `previous` (the store's choice at the
 * click), the mirror it stands for, the rows it moved (prior
 * and patched) and its state — loading, applied with its write in flight,
 * landed, failed or superseded. The invariant the layers exist for: after
 * any settle the caches, `chosen`, the active language and the mirror show
 * the state the server holds or will hold once the writes still in flight
 * land — never a row no landed or in-flight write backs.
 */
type LocaleLayerStatus = "loading" | "inflight" | "landed" | "failed" | "superseded";

type LocaleLayer = {
  next: Locale | null;
  previous: Locale | null;
  priorMirror: Locale | null;
  mirror: Locale | null;
  moved: Array<{ key: readonly unknown[]; prior: unknown; patched: unknown }>;
  status: LocaleLayerStatus;
  invalidated: boolean;
};

let localeLayers: LocaleLayer[] = [];

// The test bed's reset must forget the choice seam's bookkeeping too, or a
// write one case left in flight could reveal a floor in the next.
registerCatalogReset(() => {
  localeLayers = [];
});

function liveLayer(status: LocaleLayerStatus): boolean {
  return status === "loading" || status === "inflight" || status === "landed";
}

function layerIndex(layer: LocaleLayer): number {
  return localeLayers.indexOf(layer);
}

function beginLocaleLayer(next: Locale | null, preSetup: boolean): LocaleLayer {
  // The state before this click: the store's choice, the mirror, and the
  // rows as they stand — every one of them what an unwind may return to.
  const previous = chosenLocale();
  const priorMirror = readPreSetupLocale();
  const mirror = preSetup && next !== null ? next : !preSetup && next === null ? null : priorMirror;
  const moved: Array<{ key: readonly unknown[]; prior: unknown; patched: unknown }> = [];
  const patch = (key: readonly unknown[], tolerant: boolean) => {
    const cached = queryClient.getQueryData<{ locale: string | null }>(key);
    if (cached === undefined) return;
    if (tolerant && cached.locale === null) return;
    const patched = { ...cached, locale: next };
    moved.push({ key, prior: cached, patched });
    queryClient.setQueryData(key, patched);
  };
  patch(["settings", "read"], false);
  patch(["settings"], true);
  // A dead layer is dropped only when no live layer sits above it: the dead
  // top's priors are always behind the cache (a hydration superseded it after
  // a refetch brought the row), so the next click may replace it as the floor;
  // a dead layer under a live one still carries that live layer's floor.
  let end = localeLayers.length;
  while (end > 0 && !liveLayer(requireDefined(localeLayers[end - 1], "language: locale layer").status)) end -= 1;
  localeLayers = localeLayers.slice(0, end);
  const layer: LocaleLayer = {
    next,
    previous,
    priorMirror,
    mirror,
    moved,
    status: "loading",
    invalidated: false,
  };
  localeLayers.push(layer);
  return layer;
}

/** A layer's write landed: it is truth. Every layer below it is dropped —
 *  their choices are superseded by a row the server holds — and the layer
 *  becomes the floor. Its invalidation is skipped only while a newer live
 *  layer stands above it; that debt is paid when the unwind reveals it. */
function landLocaleLayer(layer: LocaleLayer, { setupRequired = false } = {}): void {
  const index = layerIndex(layer);
  if (index < 0) return;
  if (setupRequired) {
    // The structural 409 is not a write: the row does not exist, so this
    // layer must not become a backing state a later refusal reveals. Remove
    // only this layer — a newer live layer above it keeps its own floor —
    // and touch neither the mirror nor the settings cache: the mirror and
    // `chosen` already hold the accepted pre-setup choice, the next click
    // captures them as its floor, and nothing the server holds changed.
    localeLayers = localeLayers.filter((candidate) => candidate !== layer);
    return;
  }
  layer.status = "landed";
  localeLayers = localeLayers.slice(index);
  // A landed write spends the mirror in both modes. When a newer live layer
  // stands above, the write is not allowed to touch the shared mirror now,
  // but the layer's own mirror debt is booked as spent so a later reveal
  // cannot write a stale mirror back.
  layer.mirror = null;
  if (localeLayers.slice(1).some((candidate) => liveLayer(candidate.status))) {
    layer.invalidated = true;
    return;
  }
  layer.invalidated = false;
  storePreSetupLocale(null);
  void queryClient.invalidateQueries({ queryKey: ["settings"] });
  // The landed row is the cache's truth now; no later unwind needs this
  // layer as a base, so the stack empties.
  localeLayers = [];
}

/** The state before the oldest click still in the stack: its rows, its
 *  choice, its mirror. No write backs anything in the stack — the oldest
 *  layer may be a failed one that a live layer above left in place (H1). */
function revealLocaleFloor(): void {
  const floor = localeLayers[0];
  if (floor === undefined) return;
  for (const entry of floor.moved) queryClient.setQueryData(entry.key, entry.prior);
  applyLocale(floor.previous);
  storePreSetupLocale(floor.priorMirror);
  localeLayers = [];
}

/**
 * The floor asks the server once, directly through the client the write uses —
 * not the tolerant settings query, whose answer this path has to reconcile
 * into both entries itself. The live answer IS the reconciliation: on an ok
 * body it writes the row into both settings caches through the hooks' own
 * shapers (`settingsRow`, `settingsReadRow`), so the boot adopts it and no
 * second request is issued. A failed or refused request leaves the floor, the
 * toast and the page as they are. And
 * only when no live layer stands when the answer arrives: a click made while
 * the ask is out owns the state, and its own landing reconciles (round 2's I1
 * must not return through this door). A settings fetch that landed during the
 * ask owns the row too: the answer is the row as of its request, so an entry
 * whose fetch sequence advanced after that moment is fresher and the ask
 * writes nothing.
 */
async function askLocaleFloorOnce(): Promise<void> {
  // The moment the answer will speak for: each settings entry's fetch
  // sequence. A refetch that lands in the ask's own millisecond still
  // increments its counter, so sequence — not wall clock — decides whether
  // the ask was overtaken.
  const askedCounts = ([["settings"], ["settings", "read"]] as const).map((key) => ({
    key,
    count: queryClient.getQueryState(key)?.dataUpdateCount ?? 0,
  }));
  let response: Response;
  let data: SettingsPayload | undefined;
  try {
    ({ data, response } = await client.GET("/api/settings"));
  } catch {
    return;
  }
  if (!response.ok || !data) return;
  if (localeLayers.some((layer) => liveLayer(layer.status))) return;
  // A save or theme write in the window refetched and landed: that row is
  // fresher than this answer, and the answer may not put an older state back.
  // A refetch still in flight when the answer arrives does not count — its own
  // landing overtakes the write.
  const overtaken = askedCounts.some(
    ({ key, count }) => (queryClient.getQueryState(key)?.dataUpdateCount ?? 0) > count,
  );
  if (overtaken) return;
  // Each entry in the shape its own query function answers with — the same
  // shapers those functions use, so a field added to the row cannot be
  // silently missing here.
  queryClient.setQueryData(["settings"], settingsRow(data));
  queryClient.setQueryData(["settings", "read"], settingsReadRow(data));
}

/** The newest layer a write backs: its rows, its language, its mirror. Every
 *  layer above it is dropped (failed, superseded or unreachable). A landed
 *  backing is truth: the stack empties and its skipped refetch is paid. */
function revealLocaleLayer(backing: LocaleLayer): void {
  const index = layerIndex(backing);
  if (index < 0) return;
  for (const entry of backing.moved) queryClient.setQueryData(entry.key, entry.patched);
  applyLocale(backing.next);
  storePreSetupLocale(backing.mirror);
  localeLayers = localeLayers.slice(0, index + 1);
  if (backing.status !== "landed") return;
  localeLayers = [];
  if (backing.invalidated) {
    backing.invalidated = false;
    void queryClient.invalidateQueries({ queryKey: ["settings"] });
  }
}

/** A layer failed to load or its write was refused. It is abandoned wherever
 *  it sits, so an unwind above it walks past it. A newer live layer owns the
 *  state; otherwise the unwind reveals the newest backed layer, or the floor.
 *  The floor then asks the server once (see `askLocaleFloorOnce`), so a row
 *  another writer moved is reconciled whether the failure was a load or a
 *  write. */
function settleLocaleLayer(layer: LocaleLayer): void {
  layer.status = "failed";
  const index = layerIndex(layer);
  if (index < 0) return;
  if (localeLayers.slice(index + 1).some((candidate) => liveLayer(candidate.status))) return;
  const backing = localeLayers
    .slice(0, index)
    .reverse()
    .find((candidate) => candidate.status === "inflight" || candidate.status === "landed");
  if (backing !== undefined) {
    revealLocaleLayer(backing);
    return;
  }
  revealLocaleFloor();
  void askLocaleFloorOnce();
}

/** The radio face's drafted geometries — each door's port, kept verbatim. */
const RADIO_FACES = {
  welcome: {
    group: "flex items-center gap-1 rounded-[var(--radius-sm)] border border-border/60 bg-surface-container px-2 py-1",
    separators: true,
    active: "rounded-[var(--radius-sm)] bg-surface px-1.5 py-0.5 font-bold text-primary shadow-card",
    inactive: "px-1.5 py-0.5 text-muted transition-colors hover:text-foreground",
  },
  wizard: {
    group: "inline-flex rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-0.5 text-meta",
    separators: false,
    active: "rounded-[var(--radius-sm)] bg-surface-container-high px-2 py-0.5 font-semibold text-primary",
    inactive: "rounded-[var(--radius-sm)] px-2 py-0.5 text-muted transition-colors hover:text-foreground",
  },
} as const;

/**
 * The radio-group face — the welcome's and the wizard's switcher, one
 * component where two copies diverged. The variant carries the door's
 * drafted classes; the contract (order, names, keyboard, write) is shared.
 */
export function LanguageSwitcher({
  variant,
  preSetup = false,
}: {
  variant: keyof typeof RADIO_FACES;
  preSetup?: boolean;
}) {
  const t = useTranslation();
  const { locale, choose } = useLanguageChoice({ preSetup });
  const radioRefs = useRef<Partial<Record<Locale, HTMLButtonElement | null>>>({});
  const face = RADIO_FACES[variant];

  /** The radio group's keyboard contract: arrows cycle and wrap, Home/End
   *  jump to the ends, Space/Enter select; the move selects and focuses. */
  function radioKey(event: KeyboardEvent<HTMLButtonElement>, at: number) {
    const span = localeOrder.length;
    let next: number;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") next = (at + 1) % span;
    else if (event.key === "ArrowLeft" || event.key === "ArrowUp") next = (at - 1 + span) % span;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = span - 1;
    else if (event.key === " " || event.key === "Enter") next = at;
    else return;
    event.preventDefault();
    const code = requireDefined(localeOrder.at(next), "language: locale");
    void choose(code);
    radioRefs.current[code]?.focus();
  }

  return (
    <div role="radiogroup" aria-label={t("shell.language")} className={face.group}>
      {localeOrder.map((code, at) => (
        <Fragment key={code}>
          {face.separators && at > 0 ? (
            <span aria-hidden="true" className="text-outline-variant opacity-40">
              |
            </span>
          ) : null}
          <button
            type="button"
            role="radio"
            // The endonym names the radio for assistive tech — the visible
            // face stays the draft's compact code.
            aria-label={endonyms[code]}
            aria-checked={code === locale}
            tabIndex={code === locale ? 0 : -1}
            ref={(node) => {
              radioRefs.current[code] = node;
            }}
            onKeyDown={(event) => radioKey(event, at)}
            onClick={() => void choose(code)}
            className={`${code === locale ? face.active : face.inactive} inline-flex min-h-6 items-center ${FOCUS}`}
          >
            {code.toUpperCase()}
          </button>
        </Fragment>
      ))}
    </div>
  );
}

/**
 * The chrome's chip — variante A (D17): the topbar chip is the real
 * switcher, the light chrome draft's tile 5. The closed chip names the
 * active language (code and endonym); opening docks the draft's menu under
 * it, the active row checked. The write is the same post-setup contract
 * the shelf's radio rode — the row is the record, a refusal restores.
 */
export function LanguageChip() {
  const t = useTranslation();
  const { locale, choose } = useLanguageChoice();
  const [open, setOpen] = useState(false);
  // The chip is a shell menu too: while it stands it owns Escape, and the
  // writing page's ghost must stand its capture-phase listener down (#1135).
  useShellOverlay(open);
  const menuId = useId();
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const itemRefs = useRef<Partial<Record<Locale, HTMLButtonElement | null>>>({});

  const activeAt = localeOrder.indexOf(locale);

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) triggerRef.current?.focus();
  }, []);

  /** Choose and close — the choice applies at once (the contract), the
   *  menu retires, and focus returns to the trigger that opened it. */
  function pick(code: Locale) {
    void choose(code);
    close(true);
  }

  // While the menu stands: Escape closes innermost-first, an outside press
  // closes without stealing focus — the quick menu's discipline.
  useEffect(() => {
    if (!open) return;
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      close(true);
    }
    function onDown(event: MouseEvent) {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open, close]);

  // Opening moves focus to the active row — the draft's checked lead. A
  // choice closes the menu, so the active row only moves while it stands
  // if another face switched the language — the focus follows the check.
  useEffect(() => {
    const code = activeAt >= 0 ? localeOrder.at(activeAt) : undefined;
    if (open && code !== undefined) itemRefs.current[code]?.focus();
  }, [open, activeAt]);

  /** The trigger's keyboard: ArrowDown/ArrowUp open the menu; Enter/Space
   *  are the button's own click. */
  function triggerKey(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    setOpen(true);
  }

  /** The menu's keyboard: arrows walk with wrap without choosing, Home/End
   *  jump, Enter/Space choose, Tab closes and advances past the trigger. */
  function itemKey(event: KeyboardEvent<HTMLButtonElement>, at: number) {
    const span = localeOrder.length;
    let next: number;
    if (event.key === "ArrowDown") next = (at + 1) % span;
    else if (event.key === "ArrowUp") next = (at - 1 + span) % span;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = span - 1;
    else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      pick(requireDefined(localeOrder.at(at), "language: locale"));
      return;
    } else if (event.key === "Tab") {
      // Close and hand focus back to the trigger; the default Tab action
      // then advances from it — the menu never traps the keyboard.
      close(true);
      return;
    } else return;
    event.preventDefault();
    const code = localeOrder.at(next);
    if (code !== undefined) itemRefs.current[code]?.focus();
  }

  return (
    <div ref={wrapperRef} className="relative">
      <button
        type="button"
        ref={triggerRef}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        // The visible face is part of the name (WCAG 2.5.3): the language
        // word and the chip's own code-and-endonym label.
        aria-label={`${t("shell.language")}: ${locale.toUpperCase()} (${endonyms[locale]})`}
        onClick={() => setOpen((previous) => !previous)}
        onKeyDown={triggerKey}
        className={`flex items-center gap-1.5 rounded-[var(--radius-sm)] px-2.5 py-1 font-mono text-meta ${
          open
            ? "border-2 border-primary bg-surface-container-lowest text-primary"
            : "border border-border bg-surface-container-lowest text-foreground transition-colors hover:border-outline-variant"
        } ${FOCUS}`}
      >
        {/* The chip's face keeps its code at every width; the endonym is the
            half a phone cannot afford (#1011 — the bar's rigid cluster). The
            name still spells both out, so the visible run stays inside it
            (WCAG 2.5.3). */}
        <span className="font-bold">
          {locale.toUpperCase()}
          <span className="hidden sm:inline"> ({endonyms[locale]})</span>
        </span>
        <Icon name={open ? "expandLess" : "chevronDown"} size={16} />
      </button>
      {open && (
        <div
          id={menuId}
          role="menu"
          aria-label={t("shell.language")}
          className="absolute right-0 top-full z-50 mt-1 w-[190px] space-y-1 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-1.5 shadow-overlay"
        >
          {localeOrder.map((code, at) => (
            <button
              key={code}
              type="button"
              role="menuitemradio"
              aria-checked={code === locale}
              ref={(node) => {
                itemRefs.current[code] = node;
              }}
              onKeyDown={(event) => itemKey(event, at)}
              onClick={() => pick(code)}
              className={`flex w-full items-center justify-between rounded-[var(--radius-sm)] px-2 py-1.5 text-left text-label ${
                code === locale
                  ? "bg-primary/10 font-semibold text-primary"
                  : "text-foreground transition-colors hover:bg-surface-container-low"
              } ${FOCUS}`}
            >
              <span>{endonyms[code]}</span>
              {code === locale ? (
                <Icon name="check" size={15} />
              ) : (
                <span className="font-mono text-meta text-muted">{code.toUpperCase()}</span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
