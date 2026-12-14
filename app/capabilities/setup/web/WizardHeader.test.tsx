// @vitest-environment jsdom
/**
 * The wizard's shared header chrome, driven through a real router (the
 * `Link` back-navigation needs one whose tree carries the wizard's paths):
 * the five-step stepper — done steps link back, the active one is marked,
 * the rest wait — and the locked face the provisioning step's POST uses.
 * The header is chrome; the contract here is the five steps, the states,
 * and the lock.
 */
import {
  createMemoryHistory,
  createRoute,
  createRootRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { cleanup, configure, render, screen, within } from "@testing-library/react";

// Full-suite load: renders RouterProvider; see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, describe, expect, it } from "vitest";

import { t } from "@shell/lib/i18n";

import { WizardHeader } from "./WizardHeader";

/** A minimal tree that carries the stepper's five `to` literals: the header
 *  renders against real Links, the steps' pages stay out of this file. */
function routerFor(activeStep: 1 | 2 | 3 | 4 | 5, locked = false) {
  const root = createRootRoute();
  const home = createRoute({
    getParentRoute: () => root,
    path: "/",
    component: () => <WizardHeader activeStep={activeStep} locked={locked} />,
  });
  const path = (p: string) =>
    createRoute({ getParentRoute: () => root, path: p, component: () => null });
  const tree = root.addChildren([
    home,
    path("/setup/basis"),
    path("/setup/structure"),
    path("/setup/ai-rules"),
    path("/setup/connection"),
    path("/setup/provisioning"),
  ]);
  return createRouter({ routeTree: tree, history: createMemoryHistory({ initialEntries: ["/"] }) });
}

function renderHeader(activeStep: 1 | 2 | 3 | 4 | 5, locked = false) {
  render(<RouterProvider router={routerFor(activeStep, locked)} />);
}

/** The stepper, awaited: the router's first paint lands a tick after mount. */
const stepper = async () =>
  await screen.findByRole("navigation", { name: t("setup.wizard.progress") });

afterEach(() => {
  cleanup();
});

describe("the wizard's stepper", () => {
  it("names the five steps in order", async () => {
    renderHeader(4);

    const nav = await stepper();
    for (const key of [
      "setup.wizard.step1",
      "setup.wizard.step2",
      "setup.wizard.step3",
      "setup.wizard.step4",
      "setup.wizard.step5",
    ] as const) {
      expect(within(nav).getByText(t(key))).toBeTruthy();
    }
  });

  it("marks the active step and links the done ones back", async () => {
    renderHeader(4);

    const nav = await stepper();
    // Step four is the connection step; it wears aria-current.
    expect(
      within(nav)
        .getAllByText(t("setup.wizard.step4"))
        .some((node) => node.closest('[aria-current="step"]') !== null),
    ).toBe(true);
    // The three done steps are Links that keep the search.
    for (const key of ["setup.wizard.step1", "setup.wizard.step2", "setup.wizard.step3"] as const) {
      const link = within(nav).getByRole("link", { name: t(key) });
      expect(link.getAttribute("aria-current")).toBeNull();
    }
    // Step five waits: named, but no link, no mark.
    expect(within(nav).getByText(t("setup.wizard.step5"))).toBeTruthy();
    expect(within(nav).queryByRole("link", { name: t("setup.wizard.step5") })).toBeNull();
  });

  it("the last step never links forward and the done ones wait under the lock", async () => {
    renderHeader(5, true);

    const nav = await stepper();
    // All four earlier steps are done — and locked: no link anywhere.
    for (const key of [
      "setup.wizard.step1",
      "setup.wizard.step2",
      "setup.wizard.step3",
      "setup.wizard.step4",
    ] as const) {
      expect(within(nav).queryByRole("link", { name: t(key) })).toBeNull();
      expect(within(nav).getByText(t(key)).closest('[aria-disabled="true"]')).not.toBeNull();
    }
    expect(
      within(nav)
        .getAllByText(t("setup.wizard.step5"))
        .some((node) => node.closest('[aria-current="step"]') !== null),
    ).toBe(true);
  });
});

describe("Task 10 — the WizardHeader owns the setup h1 (D2)", () => {
  it("the brand wordmark is the one level-1 heading inside the one banner", async () => {
    renderHeader(2);
    await stepper();
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(headings[0]!.textContent).toBe(t("setup.welcome.wordmark"));
    expect(screen.getAllByRole("banner")).toHaveLength(1);
  });

  it("the wordmark owns the h1 under the lock as well (step five active)", async () => {
    renderHeader(5, true);
    await stepper();
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(headings[0]!.textContent).toBe(t("setup.welcome.wordmark"));
  });

  it("renders the skip destination as the banner's last element (H2)", async () => {
    renderHeader(2);
    await stepper();
    const banner = screen.getAllByRole("banner")[0]!;
    const sentinel = banner.querySelector("#skip-destination");
    expect(sentinel).toBeTruthy();
    expect(banner.lastElementChild).toBe(sentinel);
    expect(sentinel?.getAttribute("tabindex")).toBe("-1");
  });
});
