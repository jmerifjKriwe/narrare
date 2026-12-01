// @vitest-environment jsdom
/**
 * The shell's single Suspense boundary (#1034): a lazily loaded capability
 * chunk gets a named wait inside the one main landmark — never a blank
 * page. Standalone mode keeps the frame free of the router-dependent chrome
 * (the rail and the topbar are guarded out), so this file pins the boundary
 * and the landmark, not the chrome.
 */
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { applyLocale } from "@shell/lib/locale";
import { de } from "@shell/lib/test/catalogs";

import { ChromeFrame } from "./ChromeFrame";

/** A chunk that is still on the wire: a promise that never settles is the
 *  exact state the audit delayed. */
function Pending(): never {
  throw new Promise(() => {});
}

afterEach(() => {
  cleanup();
  applyLocale("en");
});

it("names the chunk's wait inside the one main landmark (#1034)", async () => {
  applyLocale("de");
  render(
    <ChromeFrame standalone>
      <Pending />
    </ChromeFrame>,
  );

  const wait = await screen.findByTestId("shell-route-loading");
  expect(wait.textContent).toContain(de["shell.loadingPage"]);
  // The wait is announced by a region that fills after mount; the empty
  // first markup that makes that a change is pinned in ShellStatus.test.tsx.
  await waitFor(() => expect(within(wait).getByRole("status").textContent).toBe(de["shell.loadingPage"]));
  // The page's landmark set never doubles while the chunk arrives.
  expect(screen.getAllByRole("main")).toHaveLength(1);
});
