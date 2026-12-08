import { useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { useTranslation } from "@shell/lib/i18n";
import { usePageTitle } from "@shell/lib/pageTitle";
import { AiOffDialog } from "@shell/ui/aiOffDialog";
import { Icon } from "@shell/ui/icons";

import { resetSecrets, setSecrets } from "../connectionSecrets";
import { useWizardState } from "../wizardState";
import { WizardHeader } from "../WizardHeader";
import { EmbeddingFace } from "./connection/EmbeddingFace";
import { LlmFace } from "./connection/LlmFace";

/**
 * The wizard's fifth step's frame — the connection step at
 * `/setup/connection` (spec §5.6, board 1 of the `narrare-connection-step`
 * round, the round's port requirements in
 * `docs/design/stitch/gaps/2026-12-07-connection-setup.md`): the editorial
 * intro, the language-model face, the embedding half and the action row.
 *
 * The gate is the step's one rule: "Weiter" stays honestly disabled until
 * the LLM probe is green AND the embedding face is green — there is no way
 * around it except the explicit one, „Ohne KI fortfahren" (Task 9's
 * confirmation; the boards' bottom-left link arrives with it). Proceeding
 * marks the secrets store ready, so the provisioning step may take the keys
 * (`connectionSecrets.ts`); the non-secret answers ride the address as on
 * every step. The boards' action row carries no back link — the stepper's
 * done steps link back — and no „Änderungen speichern" button: every change
 * applies immediately (the round's standing rules).
 */

/** The brand serif, the BookCover pattern: one stack, read from the token. */
const SERIF = "[font-family:var(--font-serif)]";

/** The shell's focus ring on every control this step offers. */
const FOCUS =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";

export function ConnectionStep() {
  const t = useTranslation();
  const navigate = useNavigate();
  const { state, update } = useWizardState("/setup/connection");
  const [llmGreen, setLlmGreen] = useState(false);
  const [embedGreen, setEmbedGreen] = useState(false);
  const [aiOffOpen, setAiOffOpen] = useState(false);
  usePageTitle(t("setup.connection"));
  const complete = llmGreen && embedGreen;

  // Arriving at the step asks for the key again: a reload empties the store
  // anyway, and the soft walk-back (the stepper's done links) remounts the
  // step without one — the mount clears keys and ready so a key the field no
  // longer shows cannot ride a later probe or the provisioning POST. The
  // non-secret answers survive in the address; only the secrets restart.
  useEffect(() => {
    resetSecrets();
  }, []);

  /** The gate opened: provisioning may take the keys. The store carries
   *  them across the route change; nothing of them ever touches the
   *  address — and a stale „ohne KI" flag is cleared, so the provisioning
   *  step provisions the connection this gate just verified. */
  function proceed() {
    setSecrets({ ready: true });
    void navigate({
      to: "/setup/provisioning",
      search: (prev: Record<string, unknown>) => ({ ...prev, "ohne-ki": undefined }),
    });
  }

  /** The explicit way out (board 8's confirmation): the acknowledged
   *  checkbox answered, the flag rides the address and the store says not
   *  ready — the provisioning step provisions with `ai_disabled`. */
  function proceedWithoutAi() {
    setAiOffOpen(false);
    setSecrets({ ready: false });
    void navigate({
      to: "/setup/provisioning",
      search: (prev: Record<string, unknown>) => ({ ...prev, "ohne-ki": 1 }),
    });
  }

  return (
    // The draft's body: full-bleed, pinned ends. The shell owns the one
    // <main> landmark; this is its content.
    <div className="flex min-h-screen w-full flex-col justify-between selection:bg-secondary-container selection:text-secondary-container-foreground">
      {/* 1. Header & stepper — the wizard's shared chrome, step four active */}
      <WizardHeader activeStep={4} />

      {/* 2. The editorial intro + the two faces, the board's narrower
          measure (max-w-5xl): a form step, not a two-column workspace. */}
      <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 px-6 pb-12 pt-8">
        <header>
          <p className="mb-1.5 text-eyebrow uppercase tracking-widest text-primary">
            {t("setup.connection.eyebrow")}
          </p>
          <h1
            className={`${SERIF} text-3xl font-normal leading-snug tracking-tight text-primary sm:text-4xl`}
          >
            {t("setup.connection.heroTitle")}
          </h1>
          <p className="mt-2 max-w-2xl text-body leading-relaxed text-muted">
            {t("setup.connection.heroBody")}
          </p>
        </header>

        {/* The language-model half: preset or own entry, URL, key, model,
            the by-value probe (LlmFace). */}
        <LlmFace state={state} update={update} onGreen={setLlmGreen} />

        {/* The embedding half's card — the boards' section shell with the
            face inside (catalogue cards or the endpoint form, the download
            with its progress, the by-value probe). */}
        <section
          aria-labelledby="connection-embed-title"
          className="rounded-xl border border-border bg-card p-6 shadow-sm"
        >
          <div className="mb-4 flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2
                id="connection-embed-title"
                className="text-title font-semibold tracking-tight text-foreground"
              >
                {t("setup.connection.embed.title")}
              </h2>
              <p className="mt-0.5 text-body text-muted">{t("setup.connection.embed.body")}</p>
            </div>
          </div>
          <EmbeddingFace state={state} update={update} onGreen={setEmbedGreen} />
        </section>

        {/* 3. The action row — the boards': the explicit way out at the
            left, the gated "Weiter" at the right. */}
        <div className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-start">
          <button
            type="button"
            id="without-ai"
            data-testid="without-ai"
            onClick={() => setAiOffOpen(true)}
            className={`py-1 text-label font-medium text-muted transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("setup.connection.withoutAi")}
          </button>
          <div className="flex w-full flex-col items-start gap-1.5 sm:w-auto sm:items-end">
            <button
              type="button"
              disabled={!complete}
              onClick={proceed}
              className={`group flex w-full items-center justify-center gap-2 rounded-lg px-5 py-2.5 text-label font-semibold tracking-wide shadow-sm transition-all sm:w-auto ${FOCUS} ${
                complete
                  ? "cursor-pointer bg-primary text-primary-foreground hover:opacity-95 hover:shadow"
                  : "cursor-not-allowed bg-surface-container-high text-muted shadow-none"
              }`}
            >
              <span>{t("setup.connection.continue")}</span>
              <span className="transition-transform group-hover:translate-x-0.5">
                <Icon name="arrowRight" size={18} />
              </span>
            </button>
            {!complete && (
              <p className="text-meta text-muted sm:text-right">{t("setup.connection.gateHint")}</p>
            )}
          </div>
        </div>
      </div>

      {/* The explicit exception's confirmation — board 8, one shared text
          with the AI-rules switch that arrives with PR 3d. */}
      {aiOffOpen && (
        <AiOffDialog
          openerId="without-ai"
          onClose={() => setAiOffOpen(false)}
          onContinue={proceedWithoutAi}
        />
      )}

      {/* 4. The grounded literary footer, the wizard's shared chrome */}
      <footer className="mt-auto w-full border-t border-border bg-surface-container-low py-4">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-2 px-6 text-meta text-muted sm:flex-row">
          <div className={`${SERIF} flex items-center gap-2 italic`}>
            <span>{t("setup.structure.footer.brand")}</span>
            <span aria-hidden="true">•</span>
            <span>{t("setup.structure.footer.tagline")}</span>
          </div>
          <div className="text-eyebrow uppercase tracking-widest text-muted">
            {t("setup.structure.footer.motto")}
          </div>
        </div>
      </footer>
    </div>
  );
}
