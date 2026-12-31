import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { client, type SetupResult } from "@shell/lib/api/client";
import { BookCover } from "@shell/lib/cover/BookCover";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { activeLocale } from "@shell/lib/locale";
import { usePageTitle } from "@shell/lib/pageTitle";
import { queryClient } from "@shell/lib/query";
import { Icon } from "@shell/ui/icons";
import { buttonClassName } from "@shell/ui/button";

import { readPreSetupLocale, storePreSetupLocale } from "@shell/lib/preSetupLocale";
import { setupStatusQueryKey } from "@shell/lib/setupStatus";

import { peekSecrets, takeSecrets } from "../connectionSecrets";
import { useSetupStatus } from "../useSetupStatus";
import { WizardHeader } from "../WizardHeader";
import {
  basisComplete,
  demoDisplayTitle,
  findDemo,
  joinGenres,
  useWizardState,
  type AiRole,
  type DramaticForm,
} from "../wizardState";
import { FOCUS, SERIF } from "@shell/ui/card";

/**
 * The wizard's fourth step — the `setup-step4-bereitstellung-start` draft
 * ported 1:1 onto the shell's tokens (spec §6.2), with the two async panels
 * of `setup-states-reference` wired in: panel 3's binding checklist while the
 * one POST is in flight, and panel 4's honest failure card when it is refused.
 * This is the only step that writes: it posts the accumulated answers once,
 * and the checklist it renders afterwards is exactly the SetupResult's facts
 * — the effective genre, the localized form and role labels, the chapter
 * count the import/creation produced — never an invented number.
 *
 * The POST body is the wizardState at the address boundary: the title is
 * trimmed here (the address keeps the raw string a refresh would land on),
 * the demo path posts the archive's slug and title with no genre beside it,
 * the blank path joins the genre pills into the one ≤80-char string, and the
 * target always rides along. A 409 carries either the already-complete
 * sentence (the step invalidates the status and the shelf and routes to the
 * landing, never re-posting) or the not-ready entry's object detail (the
 * step stays put, names the state and the missing files, and keeps the keys
 * for a retry). The effect is ref-guarded so StrictMode's double mount still
 * posts exactly once.
 *
 * The locale seam lives here: once the POST lands and the settings row
 * exists, the pre-setup mirror is carried into it with a PATCH, then cleared.
 * A refused carry-over keeps the mirror (the wizard still speaks it) and a
 * seam failure never flips the bound phase — the book is bound either way.
 *
 * The bound face's two entry doors are the routes they name, scoped to the
 * novel the POST created: the writing workspace at `/novels/$novelId` and its
 * lore graph one step deeper. Both exist for every bound book, so the face
 * that reported the book ready never answers with a disabled control and a
 * "coming soon" — the back link to the shelf stays beside them.
 *
 * The one POST runs under a deadline (`PROVISIONING_TIMEOUT_MS`): a local
 * service binds a novel in seconds, so a minute of silence is a connection
 * that is gone, not work still running. The abort settles the fetch, the
 * failure card names the timeout as its cause, and the retry re-posts the
 * wizard's own parameters — the state never re-asks the user, and a repeat
 * that meets a committed first attempt answers 409 and routes to the shelf
 * instead of binding a second novel. A real unmount abandons the attempt the
 * same way (abort + deadline cleared) and drops its settlement, so a user who
 * navigates away leaves no request running on a face that no longer exists.
 * The abort is deferred one task there so StrictMode's simulated unmount can
 * cancel it — a dev double-mount must not kill its own POST.
 *
 * Deviations from the drafts, kept honest (the gap doc records them): the
 * hand-drawn book object is the shared BookCover at size `hero`; panel 4's
 * stopped checklist with its false check marks stays out because the POST is
 * atomic (nothing is half-bound); the binding progress bar carries no
 * percentage, and the bound face's „Bereit (100 %)" is the draft's own
 * completion label, not a measured metric. Two contrast corrections the E2E
 * axe gate measures: the context pill rides foreground ink on its highest
 * rung (the draft drew on-surface-variant; muted clears AA on the ground and
 * the card only), and the waiting checklist rows drop the draft's opacity-45
 * — the waiting face is the numbered ring and the mono „ausstehend", not
 * unreadable text.
 *
 * Token mapping (the draft's hexes → the shell's roles): bg-card-light →
 * surface-container-lowest, border-light → border, rule-light → rule,
 * outline-variant → outline-variant, text-muted-light/on-surface-variant →
 * muted, state-success → success, state-danger → danger, primary-container →
 * primary, surface-container-high → surface-container-high.
 */

/** How long the one POST may stay unanswered before the step abandons it.
 *  The local service binds a novel in seconds; a minute of silence means the
 *  connection is gone, and the failed face's retry is the honest next step. */
export const PROVISIONING_TIMEOUT_MS = 60_000;

/** The three faces the step moves through: the POST in flight, the bound
 *  checklist, the refused binding. */
type Phase = "binding" | "bound" | "failed";

/** Why a binding failed: the service unreachable, an HTTP refusal whose
 *  status the cause line names, a request that outlived its deadline, or a
 *  not-ready catalogue entry whose state and missing files the wire carries. */
type Cause =
  | { kind: "network" }
  | { kind: "status"; status: number }
  | { kind: "timeout" }
  | { kind: "not-ready"; state: string; problems: string[] };

/** The not-ready 409's sentence data: an object detail carrying the install
 *  state and one problem per missing file. Returns null for the plain
 *  already-complete sentence (or any other body), so the caller keeps the
 *  two 409 shapes apart. */
function notReadyFacts(error: unknown): { state: string; problems: string[] } | null {
  if (typeof error !== "object" || error === null || Array.isArray(error)) return null;
  const detail = (error as { detail?: unknown }).detail;
  if (typeof detail !== "object" || detail === null || Array.isArray(detail)) return null;
  const facts = detail as Record<string, unknown>;
  if (
    typeof facts.detail !== "string" ||
    typeof facts.state !== "string" ||
    !Array.isArray(facts.problems) ||
    !facts.problems.every((problem): problem is string => typeof problem === "string")
  ) {
    return null;
  }
  return { state: facts.state, problems: facts.problems };
}

/** The already-complete 409's wire body: the sentence lives directly under
 *  detail, never as an object. */
function alreadyCompleteBody(error: unknown): boolean {
  if (typeof error !== "object" || error === null || Array.isArray(error)) return false;
  return typeof (error as { detail?: unknown }).detail === "string";
}

/** The five dramatic forms → their localized labels, the structure step's
 *  own keys. The ids are the backend Literals. */
const FORM_LABELS: Record<DramaticForm, MessageKey> = {
  "three-act": "setup.structure.form.threeAct.label",
  "heros-journey": "setup.structure.form.herosJourney.label",
  "save-the-cat": "setup.structure.form.saveTheCat.label",
  "five-act": "setup.structure.form.fiveAct.label",
  "seven-point": "setup.structure.form.sevenPoint.label",
};

/** The four partner roles → their localized labels, the AI-rules step's own
 *  keys. The ids are the backend Literals. */
const ROLE_LABELS: Record<AiRole, MessageKey> = {
  archivar: "setup.aiRules.role.archivar.label",
  lektor: "setup.aiRules.role.lektor.label",
  coautor: "setup.aiRules.role.coautor.label",
  sparring: "setup.aiRules.role.sparring.label",
};

/** A nullable result id → its localized label, or null when the answer is
 *  absent or unknown — the checklist answers with a dash, never a guess. */
function formLabel(id: string | null): MessageKey | null {
  return id !== null && id in FORM_LABELS ? FORM_LABELS[id as DramaticForm] : null;
}
function roleLabel(id: string | null): MessageKey | null {
  return id !== null && id in ROLE_LABELS ? ROLE_LABELS[id as AiRole] : null;
}

export function ProvisioningStep() {
  const t = useTranslation();
  const navigate = useNavigate();
  const { state } = useWizardState("/setup/provisioning");
  // The hand-off flag the connection step's „Ohne KI fortfahren" wrote: not
  // an answer, a marker — read raw from the address, never through the
  // wizard's answer seam. The router's key is the flag's own spelling.
  const search = useSearch({ strict: false }) as Record<string, unknown>;
  const rawFlag = search["ohne-ki"];
  const withoutKi = rawFlag === 1 || rawFlag === "1";
  // `useTranslation` subscribes to the locale store, so this render-time read
  // follows a language switch; the POST below still binds the archive's title.
  const locale = activeLocale();
  // The status query suspends before any early return: a direct entry asks
  // it once, and the 409's invalidation refetches it while this step still
  // observes — the `/` gate then reads the fresh complete answer.
  useSetupStatus();
  const [phase, setPhase] = useState<Phase>("binding");
  const [result, setResult] = useState<SetupResult | null>(null);
  const [cause, setCause] = useState<Cause | null>(null);
  // The arrival decision, frozen once at mount — the lazy initializer runs
  // during the first render, before any paint, so a bounce never paints the
  // binding face and neither admit path can ever re-read the store: the
  // take-on-success empties it mid-bind, and a guard that re-read it would
  // bounce the user off the very face that just said their book exists.
  // `keyed` (the gate's ready mark) provisions the models; `ohneKi` (the
  // flag) continues without them — different bodies, both admitted.
  const [decision] = useState<"basis" | "connection" | "keyed" | "ohneKi">(() => {
    if (!basisComplete(state)) return "basis";
    if (peekSecrets().ready) return "keyed";
    if (withoutKi) return "ohneKi";
    return "connection";
  });
  // The bind-once guard: refs survive StrictMode's simulated remount, so the
  // dev double-mount still posts exactly once.
  const postedRef = useRef(false);
  // The attempt's abort seam lives in refs so the unmount cleanup can reach
  // it; `mountedRef` drops a settlement that arrives after the step is gone.
  const mountedRef = useRef(true);
  const controllerRef = useRef<AbortController | null>(null);
  const deadlineRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const deferredAbortRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  usePageTitle(t("setup.provisioning"));

  // A real unmount abandons the attempt: the open POST is aborted and its
  // deadline cleared, so no request and no timer outlive the step that showed
  // them, and the settlement it produces is dropped below.
  //
  // The abort is deferred one task on purpose: StrictMode's simulated unmount
  // re-runs this effect in the same commit and cancels the pending abort, so a
  // dev double-mount never kills its own POST; a real unmount leaves it
  // standing and nothing cancels it.
  useEffect(() => {
    mountedRef.current = true;
    if (deferredAbortRef.current !== null) {
      clearTimeout(deferredAbortRef.current);
      deferredAbortRef.current = null;
    }
    return () => {
      mountedRef.current = false;
      deferredAbortRef.current = setTimeout(() => {
        deferredAbortRef.current = null;
        controllerRef.current?.abort();
        if (deadlineRef.current !== null) {
          clearTimeout(deadlineRef.current);
          deadlineRef.current = null;
        }
      }, 0);
    };
  }, []);

  /** The one POST. Sets the binding face first, posts the wizardState at the
   *  boundary under the step's deadline, and on success renders the response's
   *  facts and runs the locale seam. A string-detail 409 means the instance is
   *  already complete and routes to the landing; an object-detail 409 is the
   *  not-ready entry, which stays on the failure card naming state and
   *  problems with the retry available. Any other refusal names its cause and
   *  offers the retry. A settlement that arrives after unmount is dropped: the
   *  user navigated away, the step owns no face to update any more. */
  const bind = useCallback(async () => {
    setPhase("binding");
    setCause(null);
    const archive = findDemo(state.demo);
    // The deadline covers the POST alone: the seam's courtesy PATCH after a
    // landed answer must not be able to abort a binding that already happened.
    const controller = new AbortController();
    controllerRef.current = controller;
    let timedOut = false;
    const deadline = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, PROVISIONING_TIMEOUT_MS);
    deadlineRef.current = deadline;
    /** The POST with the deadline cleared as soon as it settles — a landed
     *  answer leaves no timer behind to abort anything later. */
    const post = async () => {
      // The keys ride the store, never the address: read for the body, and
      // taken (read-and-clear) only when the POST commits — a refused
      // binding keeps them for the retry, a landed one leaves nothing of
      // the secret behind.
      const secrets = peekSecrets();
      // The connection step's answer, stated exactly one way — the arrival
      // decision admitted a keyed connection, so the body provisions the
      // models from the address's answers and the store's keys; otherwise
      // the body states the „ohne KI" exception. The flag rides as a
      // boolean either way (the wire type has no third state); the schema's
      // model validator admits exactly one of the two fields.
      const connection =
        decision === "keyed"
          ? {
              llm: {
                // Under exactOptionalPropertyTypes an unset preset omits the
                // key instead of carrying undefined into the POST body —
                // absent is the wire's own meaning of "no preset".
                ...(state.preset !== null && state.preset !== "custom" ? { preset_id: state.preset } : {}),
                kind: state.llmKind ?? "openai-chat",
                base_url: state.llmUrl.trim() === "" ? null : state.llmUrl.trim(),
                api_key: secrets.llmKey ?? "",
                model: state.llmModel.trim(),
              },
              embedding:
                state.embedMode === "catalog"
                  ? { catalog_id: state.catalog ?? "" }
                  : {
                      base_url: state.embedUrl.trim(),
                      api_key: secrets.embedKey ?? "",
                      model: state.embedModel.trim(),
                      // Under exactOptionalPropertyTypes an unset truncation
                      // hint omits the key instead of carrying undefined
                      // into the POST body.
                      ...(state.embedDimensions !== null ? { dimensions: state.embedDimensions } : {}),
                    },
            }
          : undefined;
      try {
        return await client.POST("/api/setup", {
          body: {
            novel_title: archive !== null ? archive.title : state.title.trim(),
            // Absent stays absent on the wire: under exactOptionalPropertyTypes
            // every unset optional answer omits its key instead of carrying
            // undefined into the POST body.
            ...(archive !== null ? { demo: archive.slug } : {}),
            // The way forward, stated explicitly (Task 7's contract: never
            // neither) — the flag rides as a boolean either way, and the
            // schema's model validator admits exactly one of the two fields.
            ai_disabled: connection === undefined,
            ...(connection === undefined ? {} : { connection }),
            ...(archive === null && state.genrePills.length > 0
              ? { genre: joinGenres(state.genrePills) }
              : {}),
            target_words: state.targetWords,
            ...(state.typology !== null ? { author_typology: state.typology } : {}),
            ...(state.form !== null ? { dramatic_form: state.form } : {}),
            ...(state.aiRole !== null ? { ai_role: state.aiRole } : {}),
            ...(state.canon !== null ? { canon_strictness: state.canon } : {}),
          },
          signal: controller.signal,
        });
      } finally {
        clearTimeout(deadline);
        if (deadlineRef.current === deadline) deadlineRef.current = null;
      }
    };
    try {
      const { data, error, response } = await post();
      if (!mountedRef.current) return;
      if (response.status === 409) {
        const notReady = notReadyFacts(error);
        if (notReady !== null) {
          // The connection's catalogue entry is not ready: setup did not run
          // and the instance is not complete. Stay on the step, name the
          // state and the missing files, and keep the keys for the retry.
          setCause({ kind: "not-ready", ...notReady });
          setPhase("failed");
          return;
        }
        if (alreadyCompleteBody(error)) {
          // The instance is already complete: the landing, never a re-post.
          // Publish the fresh answer the `/` gate reads, refresh in the
          // background, and leave — never await a roundtrip the user has no
          // face for. The keys' story ends here too: nothing of the secret
          // outlives the store's read-and-clear.
          takeSecrets();
          queryClient.setQueryData(setupStatusQueryKey, true);
          void queryClient.invalidateQueries({ queryKey: setupStatusQueryKey });
          void queryClient.invalidateQueries({ queryKey: ["novels"] });
          void navigate({ to: "/" });
          return;
        }
      }
      if (!response.ok || !data) {
        // The binding was refused, the keys were not consumed: the store
        // keeps them for the retry's next read.
        setCause({ kind: "status", status: response.status });
        setPhase("failed");
        return;
      }
      // The POST committed the instance: the keys are taken (read-and-clear
      // — nothing of the secret outlives a successful bind), then the
      // answer the doors' gates read is published and the shelf and the
      // status refresh in the background. `setQueryData` is the bounded way
      // — awaiting a stalled refetch here would hold the user on a locked
      // spinner after the book already exists.
      takeSecrets();
      queryClient.setQueryData(setupStatusQueryKey, true);
      void queryClient.invalidateQueries({ queryKey: setupStatusQueryKey });
      void queryClient.invalidateQueries({ queryKey: ["novels"] });
      setResult(data);
      setPhase("bound");
      // The locale seam: the row exists now, so carry the pre-setup mirror
      // into it. A refusal keeps the mirror; a seam failure never flips the
      // bound phase — the book is bound either way.
      const mirrored = readPreSetupLocale();
      if (mirrored !== null) {
        try {
          const patch = await client.PATCH("/api/settings", { body: { locale: mirrored } });
          if (patch.response.ok) {
            storePreSetupLocale(null);
            void queryClient.invalidateQueries({ queryKey: ["settings"] });
          }
        } catch {
          // The carry-over is a courtesy, not the binding: keep the mirror.
        }
      }
    } catch {
      if (!mountedRef.current) return;
      setCause(timedOut ? { kind: "timeout" } : { kind: "network" });
      setPhase("failed");
    }
  }, [state, navigate, decision]);

  // The frozen decision drives the arrival, before any paint: the two
  // bounce targets navigate with the search intact (the answers ride along),
  // the admit path posts once. An empty deep link has no basis to bind, so
  // it falls back to step one — never a POST. A keyed connection without the
  // store's ready mark lost its keys (a reload emptied the store) — it
  // returns to the connection step, which re-asks for the keys and keeps
  // every non-secret answer in the address ("a reload asks for keys again,
  // not for the model", literally). The „ohne KI" flag passes — there are
  // no keys to re-ask.
  //
  // Binding automatically on arrival is BY DRAFT, and accepted by design:
  // in the local-first single-user model the URL is the user's own state —
  // the wizard itself writes it — so a crafted link holds no power the
  // wizard's own URLs don't. The 409 path guards repeats, and db-reset is
  // the local escape hatch.
  useEffect(() => {
    if (decision === "basis") {
      void navigate({ to: "/setup/basis", search: true, replace: true });
      return;
    }
    if (decision === "connection") {
      void navigate({ to: "/setup/connection", search: true, replace: true });
      return;
    }
    if (postedRef.current) return;
    postedRef.current = true;
    void bind();
  }, [decision, navigate, bind]);

  if (decision === "basis" || decision === "connection") return null;

  const archive = findDemo(state.demo);
  const facts = phase === "bound" ? result : null;
  // The book object and the hero title read the demo's localized display title
  // on the demo path (the POST still sends archive.title); otherwise the
  // response's facts once bound, else the trimmed blank-path title and first
  // genre pill — an untitled blank answers with the cover's own
  // „Unbenanntes Manuskript".
  const displayTitle =
    archive !== null
      ? demoDisplayTitle(archive, locale)
      : facts !== null
        ? facts.novel_title
        : state.title.trim() !== ""
          ? state.title.trim()
          : t("setup.basis.coverUntitled");
  const displayGenre =
    facts !== null ? facts.genre : archive !== null ? archive.genre : (state.genrePills[0] ?? null);

  // The bound checklist's meta slots: the effective genre and the localized
  // form label on item one, the role label on item three. An absent answer
  // is a dash, never an invented label.
  const form = formLabel(facts?.dramatic_form ?? null);
  const role = roleLabel(facts?.ai_role ?? null);
  const item1Meta = [facts?.genre, form !== null ? t(form) : null].filter(Boolean).join(" • ") || "—";
  const item3Meta = role !== null ? t(role) : "—";

  const disabledButton =
    "inline-flex cursor-not-allowed items-center justify-center gap-2 rounded-[var(--radius-control)] px-4 py-2 text-label font-medium opacity-50";

  return (
    // The draft's body: full-bleed, pinned ends, the selection pair in tokens.
    // The shell owns the one <main> landmark; this is its content.
    <div className="flex min-h-screen w-full flex-col justify-between selection:bg-secondary-container selection:text-secondary-container-foreground">
      {/* 1. Header & stepper — the wizard's shared chrome, step five active;
          the lock rides the same phase that disables the CTAs below */}
      <WizardHeader activeStep={5} locked={phase === "binding"} />

      {/* 2. The book stage: context pill, cover + meta column, the actions */}
      <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col items-center justify-center px-6 py-8">
        {/* Context & template hint */}
        <div className="mb-5 flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-outline-variant/60 bg-surface-container-highest px-3 py-1 text-eyebrow tracking-wide text-foreground">
            <Icon name="autoStories" size={14} />
            {archive !== null
              ? t("setup.provisioning.contextDemo", {
                  genre: archive.genre,
                  title: demoDisplayTitle(archive, locale),
                })
              : t("setup.provisioning.contextBlank")}
          </span>
        </div>

        {/* The central book stage */}
        <section className="mb-6 w-full rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest p-8 shadow-card md:p-10">
          <div className="grid grid-cols-1 items-center gap-8 md:grid-cols-12">
            {/* The book object — the shared cover system at hero size */}
            <div className="flex justify-center md:col-span-4">
              <BookCover title={displayTitle} genre={displayGenre} size="hero" />
            </div>

            {/* Title, prose and the phase's own face */}
            <div className="space-y-3 md:col-span-8">
              {phase === "failed" ? (
                // Panel 4: the honest failure card. The POST is atomic, so
                // there is no stopped checklist with false check marks — the
                // card names the failure, keeps the inputs, and offers the
                // retry and the way back.
                <div
                  role="alert"
                  className="rounded-[var(--radius-control)] border border-border border-l-2 border-l-danger bg-surface-container-lowest p-4 shadow-card"
                >
                  <div className="flex items-center gap-2">
                    <span className="text-danger">
                      <Icon name="warning" size={18} />
                    </span>
                    <h2 className={`${SERIF} text-title font-bold leading-tight text-foreground`}>
                      {t("setup.provisioning.failedTitle")}
                    </h2>
                  </div>
                  <p className={`${SERIF} mt-1.5 text-body leading-relaxed text-muted`}>
                    {t("setup.provisioning.failedBody")}
                  </p>
                  {cause?.kind === "not-ready" ? (
                    <div className="mt-2 border-t border-rule pt-2 font-mono text-meta leading-tight text-muted">
                      <p>{t("setup.provisioning.cause.notReady", { state: cause.state })}</p>
                      {cause.problems.length > 0 ? (
                        <>
                          <p className="mt-2">{t("setup.provisioning.notReady.problems")}</p>
                          <ul className="mt-1 list-disc space-y-0.5 pl-5">
                            {cause.problems.map((problem, index) => (
                              <li key={`${index}-${problem}`}>{problem}</li>
                            ))}
                          </ul>
                        </>
                      ) : null}
                    </div>
                  ) : (
                    <p className="mt-2 border-t border-rule pt-2 font-mono text-meta leading-tight text-muted">
                      {cause?.kind === "status"
                        ? t("setup.provisioning.cause.status", { status: cause.status })
                        : cause?.kind === "timeout"
                          ? t("setup.provisioning.cause.timeout")
                          : t("setup.provisioning.cause.network")}
                    </p>
                  )}
                </div>
              ) : (
                <>
                  {/* The status line: bound is ready, binding is underway */}
                  {phase === "bound" ? (
                    <div className="flex items-center gap-2">
                      <span aria-hidden="true" className="inline-block h-2 w-2 rounded-full bg-success" />
                      <span className="text-label font-medium text-success">
                        {t("setup.provisioning.readyStatus")}
                      </span>
                    </div>
                  ) : (
                    <div className="flex items-center gap-2">
                      <span aria-hidden="true" className="inline-block h-2 w-2 animate-pulse rounded-full bg-primary" />
                      <span className="text-eyebrow font-semibold uppercase tracking-widest text-primary">
                        {t("setup.provisioning.loading.eyebrow")}
                      </span>
                    </div>
                  )}
                  <h2
                    className={`${SERIF} text-2xl font-normal tracking-tight text-primary md:text-hero md:leading-[38px]`}
                  >
                    {phase === "bound"
                      ? t("setup.provisioning.heroTitleBound", { title: displayTitle })
                      : t("setup.provisioning.heroTitleBinding")}
                  </h2>
                  <p className={`${SERIF} max-w-xl text-lg leading-relaxed text-muted`}>
                    {t("setup.provisioning.heroBody")}
                  </p>

                  {phase === "bound" ? (
                    // The bound checklist — exactly the SetupResult's facts.
                    <div className="space-y-2 pt-3">
                      <CheckRow
                        icon={<Icon name="checkCircle" size={18} />}
                        title={t("setup.provisioning.bound.item1")}
                        meta={item1Meta}
                      />
                      <CheckRow
                        icon={<Icon name="checkCircle" size={18} />}
                        title={
                          archive !== null
                            ? t("setup.provisioning.bound.item2")
                            : t("setup.provisioning.bound.item2Blank")
                        }
                        meta={t("setup.provisioning.bound.item2Status", { count: facts?.chapters ?? 0 })}
                      />
                      <CheckRow
                        icon={<Icon name="checkCircle" size={18} />}
                        title={t("setup.provisioning.bound.item3")}
                        meta={item3Meta}
                      />
                      <CheckRow
                        icon={<Icon name="checkCircle" size={18} />}
                        title={t("setup.provisioning.bound.item4")}
                        meta={t("setup.provisioning.bound.typography")}
                      />
                      {/* The completion bar — full, the draft's own label */}
                      <div className="pt-3">
                        <div className="mb-1.5 flex items-center justify-between text-meta">
                          <span className="font-medium text-muted">
                            {t("setup.provisioning.bound.complete")}
                          </span>
                          <span className="flex items-center gap-1 font-semibold text-success">
                            <Icon name="check" size={14} />
                            {t("setup.provisioning.bound.ready")}
                          </span>
                        </div>
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-container-high">
                          <div className="h-full w-full rounded-full bg-success" />
                        </div>
                      </div>
                    </div>
                  ) : (
                    // Panel 3: the binding checklist — two done, the third
                    // spinning, the last two waiting. No percentage anywhere.
                    <div className="space-y-2 pt-3">
                      <CheckRow
                        icon={<Icon name="checkCircle" size={18} />}
                        title={t("setup.provisioning.loading.item1")}
                        meta={t("setup.provisioning.loading.ready")}
                      />
                      <CheckRow
                        icon={<Icon name="checkCircle" size={18} />}
                        title={t("setup.provisioning.loading.item2")}
                        meta={
                          archive !== null
                            ? t("setup.basis.demoChapters", { count: archive.chapters })
                            : "—"
                        }
                      />
                      <div className="flex items-start gap-3 rounded-[var(--radius-control)] border border-primary/40 bg-primary/5 p-2.5">
                        <span
                          aria-hidden="true"
                          className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin rounded-full border border-primary border-t-transparent"
                        />
                        <div className="flex flex-1 flex-col justify-between gap-1 text-left sm:flex-row sm:items-center">
                          <span className="text-body font-medium text-primary">
                            {t("setup.provisioning.loading.item3")}
                          </span>
                          <span className={`${SERIF} animate-pulse text-meta italic text-primary`}>
                            {t("setup.provisioning.loading.item3Status")}
                          </span>
                        </div>
                      </div>
                      <PendingRow n={4} title={t("setup.provisioning.loading.item4")} pending={t("setup.provisioning.loading.pending")} />
                      <PendingRow n={5} title={t("setup.provisioning.loading.item5")} pending={t("setup.provisioning.loading.pending")} />
                      {/* Honest progress: a moving bar, no percentage */}
                      <div className="pt-3">
                        <div className="mb-1.5 flex items-center justify-between text-meta">
                          <span className={`${SERIF} italic text-muted`}>
                            {t("setup.provisioning.loading.sync")}
                          </span>
                        </div>
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-container-high">
                          <div className="h-full w-1/2 animate-pulse rounded-full bg-primary" />
                        </div>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </section>

        {/* 3. The actions, per phase */}
        {phase === "failed" ? (
          <div className="flex w-full flex-col items-center justify-between gap-4 pt-2 sm:flex-row">
            <Link
              to="/setup/basis"
              search={true}
              className={`inline-flex items-center gap-1.5 rounded-[var(--radius-control)] px-2 py-1.5 text-label font-medium text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
            >
              <span className="rotate-180">
                <Icon name="arrowRight" size={16} />
              </span>
              <span>{t("setup.provisioning.backToBasis")}</span>
            </Link>
            <button
              type="button"
              onClick={() => void bind()}
              className={`inline-flex w-full items-center justify-center gap-2 rounded-[var(--radius-control)] bg-primary px-5 py-2.5 text-label font-semibold text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 sm:w-auto ${FOCUS}`}
            >
              <Icon name="refresh" size={18} />
              <span>{t("setup.provisioning.retry")}</span>
            </button>
          </div>
        ) : phase === "bound" ? (
          // Bound: both entry doors name the route they always meant, scoped
          // to the novel this POST created — and the way home stays beside
          // them. The dead "coming soon" note is gone: a face that reports the
          // book ready offers no control it then refuses.
          <div className="w-full pt-2">
            <div className="flex flex-col items-center justify-between gap-4 sm:flex-row">
              <Link
                to="/"
                className={`inline-flex items-center gap-1.5 rounded-[var(--radius-control)] px-2 py-1.5 text-label font-medium text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
              >
                <span className="rotate-180">
                  <Icon name="arrowRight" size={16} />
                </span>
                <span>{t("setup.provisioning.cta.back")}</span>
              </Link>
              {facts === null ? null : (
                <div className="flex w-full flex-col items-center gap-3 sm:w-auto sm:flex-row">
                  <Link
                    to="/novels/$novelId/knowledge/graph"
                    params={{ novelId: facts.novel_id }}
                    className={`${buttonClassName({ variant: "secondary", size: "lg" })} w-full sm:w-auto`}
                  >
                    <span className="text-secondary">
                      <Icon name="hub" size={17} />
                    </span>
                    <span>{t("setup.provisioning.cta.lore")}</span>
                  </Link>
                  <Link
                    to="/novels/$novelId"
                    params={{ novelId: facts.novel_id }}
                    className={`${buttonClassName({ variant: "primary", size: "lg" })} w-full shadow-card sm:w-auto`}
                  >
                    <span>{t("setup.provisioning.cta.workspace")}</span>
                    <Icon name="arrowRight" size={18} />
                  </Link>
                </div>
              )}
            </div>
          </div>
        ) : (
          // Binding: both CTAs wait, no way back mid-bind.
          <div className="flex w-full flex-col items-center justify-end gap-3 pt-2 sm:flex-row">
            <button
              type="button"
              disabled
              className={`${disabledButton} w-full border border-border bg-surface-container-lowest text-foreground sm:w-auto`}
            >
              <span className="text-secondary">
                <Icon name="hub" size={17} />
              </span>
              <span>{t("setup.provisioning.cta.lore")}</span>
            </button>
            <button
              type="button"
              disabled
              className={`${disabledButton} w-full bg-primary text-primary-foreground sm:w-auto`}
            >
              <Icon name="clock" size={18} />
              <span>{t("setup.provisioning.cta.workspace")}</span>
            </button>
          </div>
        )}
      </div>

      {/* 4. The grounded footer */}
      <footer className="w-full border-t border-border bg-surface py-4">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-center gap-2 px-6 text-center text-meta text-muted sm:flex-row">
          <span className="text-outline">
            <Icon name="lock" size={15} />
          </span>
          <span>{t("setup.provisioning.footer.engine")}</span>
        </div>
      </footer>
    </div>
  );
}

/** One done row of the checklist: the success check, the title, and the
 *  meta slot on the right (the draft's two-column row). */
function CheckRow({ icon, title, meta }: { icon: ReactNode; title: string; meta: string }) {
  return (
    <div className="flex items-start gap-3 rounded-[var(--radius-control)] border border-outline-variant/40 bg-surface-container-low p-2.5">
      <span className="mt-0.5 shrink-0 text-success">{icon}</span>
      <div className="flex flex-1 flex-col justify-between gap-1 text-left sm:flex-row sm:items-center">
        <span className="text-body font-medium text-foreground">{title}</span>
        <span className="text-meta text-muted">{meta}</span>
      </div>
    </div>
  );
}

/** One waiting row of the binding checklist: the numbered ring, the muted
 *  title, and the mono „ausstehend" (panel 3's planned items). */
function PendingRow({ n, title, pending }: { n: number; title: string; pending: string }) {
  return (
    <div className="flex items-start gap-3 rounded-[var(--radius-control)] border border-outline-variant/30 bg-surface-container-low/50 p-2.5">
      <span className="mt-0.5 flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full border border-outline-variant font-mono text-eyebrow text-muted">
        {n}
      </span>
      <div className="flex flex-1 flex-col justify-between gap-1 text-left sm:flex-row sm:items-center">
        <span className="text-body font-medium text-muted">{title}</span>
        <span className="font-mono text-meta text-muted">{pending}</span>
      </div>
    </div>
  );
}
