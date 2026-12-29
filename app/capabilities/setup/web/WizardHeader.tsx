import { Link } from "@tanstack/react-router";
import { Fragment } from "react";

import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { LanguageSwitcher } from "@shell/lib/language";
import { Icon } from "@shell/ui/icons";
import { FOCUS, SERIF } from "@shell/ui/card";

/**
 * The wizard's shared header chrome — one home for the bar the five ported
 * steps repeat. The review found three copies diverging, with the narrow-
 * screen wrap fix landed in only one; the brand and context line, the five-
 * step progress stepper, the DE|EN|FR switcher and the honestly disabled
 * help button now live here once, and each step mounts the header with its
 * own number. The switcher is the shared language contract's wizard face
 * (`@shell/lib/language`, D17 / #892) — the pre-setup mirror contract rides
 * the one home, not a copy here.
 *
 * The inner line wraps (`flex-wrap gap-y-2`): at narrow widths the longer
 * French brand line („Configuration du projet") pushed the right control
 * group past the viewport (scrollWidth 405 at 390px). Wrapping keeps every
 * control reachable on every step, in every catalog; on wide lines nothing
 * changes.
 *
 * The stepper speaks the drafts' three states: the steps before the active
 * one are done (the check, success, a Link back that keeps the wizard's
 * search), the active step wears `aria-current="step"` — step one keeps the
 * first draft's numbered-badge face, steps two, three and four the primary
 * pulse face, step five the binding draft's calm pill (a ringed chip with
 * the pulsing primary dot) — and the rest wait with their number. The last
 * step never links forward: nothing follows the binding.
 *
 * Task 10 (D2): the header owns the setup h1 — the brand wordmark in the
 * always-visible brand block is the one level-1 heading, and the step
 * heroes below demote to step titles. (Fix round, review I1: the
 * stepper nav is `hidden` below `md`, so a heading inside it would
 * leave phone-width views with no accessible h1 at all.) The landmark
 * carries an explicit `banner` role: the shell's one `<main>` wraps
 * every standalone route, which would scope a bare `<header>` to
 * generic content (the audit's banner-0 setup routes); the explicit role
 * names the wizard chrome for what it is, exactly one per setup view.
 *
 * While the binding POST is in flight the step locks the header (`locked`):
 * the done steps keep their check and label but stop being Links — disabled
 * items in the wizard's own disabled language (`cursor-not-allowed
 * opacity-50`), so no one walks back to edit answers the POST is already
 * committing. The switcher and help stay as they are.
 */

/** The five steps in the drafts' order; the done ones link back, keeping
 *  the search. The const keeps each `to` a literal the router checks. */
const STEPS = [
  { key: "setup.wizard.step1", to: "/setup/basis" },
  { key: "setup.wizard.step2", to: "/setup/structure" },
  { key: "setup.wizard.step3", to: "/setup/ai-rules" },
  { key: "setup.wizard.step4", to: "/setup/connection" },
  { key: "setup.wizard.step5", to: "/setup/provisioning" },
] as const satisfies readonly { key: MessageKey; to: string }[];

export function WizardHeader({
  activeStep,
  locked = false,
}: {
  activeStep: 1 | 2 | 3 | 4 | 5;
  /** True while the binding POST is in flight: the done steps stop
   *  navigating, so the answers cannot be edited mid-commit. */
  locked?: boolean;
}) {
  const t = useTranslation();

  return (
    // Sticky, the drafts' surface-bright bar; the inner line wraps so the
    // right controls stay reachable in every catalog at every width.
    // biome-ignore lint/a11y/noInteractiveElementToNoninteractiveRole: the shell's <main> wraps this header, so the implicit banner role is lost — the explicit one keeps the landmark (setup E2E counts one banner).
    <header role="banner" className="sticky top-0 z-30 w-full bg-surface shadow-card">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 gap-y-2 px-6 py-3">
        {/* Brand & context */}
        <div className="flex items-center gap-2.5">
          <div
            className={`${SERIF} flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] bg-primary text-emph font-semibold text-primary-foreground`}
          >
            N
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-emph font-semibold tracking-tight text-foreground">
                {t("setup.welcome.wordmark")}
              </h1>
              <span aria-hidden="true" className="text-meta text-outline-variant">
                /
              </span>
              <span className="text-label font-medium text-muted">{t("setup.basis.context")}</span>
            </div>
            <p className="text-eyebrow uppercase tracking-wider text-muted">
              {t("setup.welcome.year", { year: new Date().getFullYear() })} •{" "}
              {t("setup.welcome.edition")}
            </p>
          </div>
        </div>

        {/* Stepper — done steps check back, the active one stands out, the
            rest wait; the states derive from the step that mounts us. */}
        <nav
          aria-label={t("setup.wizard.progress")}
          className="hidden items-center gap-1 rounded-[var(--radius-control)] border border-border bg-surface-container-low px-3 py-1.5 md:flex"
        >
          {STEPS.map((entry, at) => {
            const n = at + 1;
            return (
              <Fragment key={entry.key}>
                {at > 0 && (
                  <span aria-hidden="true" className="px-1 text-meta text-outline-variant">
                    ›
                  </span>
                )}
                {n < activeStep ? (
                  locked ? (
                    // Mid-bind the done steps stop navigating: the check and
                    // label stay, the wizard's disabled language draws the
                    // rest — no hover, no focus ring, nothing to activate.
                    <span
                      aria-disabled="true"
                      className="flex cursor-not-allowed items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1 text-label font-medium text-success opacity-50"
                    >
                      <Icon name="check" size={15} />
                      <span>{t(entry.key)}</span>
                    </span>
                  ) : (
                    <Link
                      to={entry.to}
                      search={true}
                      className={`flex items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1 text-label font-medium text-success transition-colors hover:bg-surface-container ${FOCUS}`}
                    >
                      <Icon name="check" size={15} />
                      <span>{t(entry.key)}</span>
                    </Link>
                  )
                ) : n === activeStep ? (
                  activeStep === 1 ? (
                    // Step one keeps the first draft's numbered-badge face.
                    <div
                      aria-current="step"
                      className="flex items-center gap-2 rounded-[var(--radius-sm)] bg-surface-container-lowest px-2.5 py-1 text-label font-semibold text-primary shadow-card"
                    >
                      <span className="flex h-5 w-5 items-center justify-center rounded-full bg-primary text-eyebrow font-bold text-primary-foreground">
                        {n}
                      </span>
                      <span>{t(entry.key)}</span>
                    </div>
                  ) : activeStep === 5 ? (
                    // Step five wears the binding draft's calm pill: the
                    // work is underway, the chip rings it rather than
                    // flooding it — the pulse is the only movement.
                    <div
                      aria-current="step"
                      className="flex items-center gap-1.5 rounded-full border border-outline-variant/70 bg-surface-container-lowest px-3 py-1 text-label font-semibold text-primary shadow-card"
                    >
                      <span aria-hidden="true" className="h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />
                      <span>{t(entry.key)}</span>
                    </div>
                  ) : (
                    <div
                      aria-current="step"
                      className="flex items-center gap-2 rounded-[var(--radius-sm)] bg-primary px-2.5 py-1 text-label font-semibold text-primary-foreground shadow-card"
                    >
                      <span aria-hidden="true" className="h-1.5 w-1.5 animate-pulse rounded-full bg-secondary-container" />
                      <span>{t(entry.key)}</span>
                    </div>
                  )
                ) : (
                  <span className="flex items-center gap-1.5 px-2 py-1 text-label text-muted">
                    <span className="flex h-4 w-4 items-center justify-center rounded-full border border-outline-variant text-eyebrow">
                      {n}
                    </span>
                    <span>{t(entry.key)}</span>
                  </span>
                )}
              </Fragment>
            );
          })}
        </nav>

        {/* Language switcher & controls */}
        <div className="flex items-center gap-3">
          {/* The shared language contract's wizard face (D17 / #892). */}
          <LanguageSwitcher variant="wizard" preSetup />
          <div aria-hidden="true" className="h-4 w-px bg-border" />
          {/* The handbook does not exist yet: honestly disabled (gap doc). */}
          <button
            type="button"
            disabled
            title={t("setup.basis.help")}
            aria-label={t("setup.basis.help")}
            className="flex h-8 w-8 cursor-not-allowed items-center justify-center rounded-[var(--radius-control)] text-muted opacity-50"
          >
            <Icon name="menuBook" size={18} />
          </button>
        </div>
      </div>
      {/* Skip-link destination: the shell skip link lands here on
          standalone routes — after every banner control — so the next
          Tab reaches step content, not the completed-step links. */}
      <span id="skip-destination" tabIndex={-1} className="sr-only" />
    </header>
  );
}
