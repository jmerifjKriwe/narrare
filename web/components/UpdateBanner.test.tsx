// @vitest-environment jsdom
/**
 * The shell's update surfaces: the persistent banner under the topbar, the
 * start toast, and the release-notes modal. The shell's own hook is mocked to
 * read the query cache (the test seeds the start answer), so the dismissal's
 * `setQueryData` is what hides the strip — the production path, not a local
 * flag. The API client is mocked at its module boundary; catalogs are real.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/updates", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/updates")>();
  const { useQuery } = await import("@tanstack/react-query");
  return {
    ...actual,
    // The start ask is the app's; here the cache is the only source, so a test
    // seeds the answer and a dismissal's setQueryData re-renders the banner.
    useUpdateCheck: () =>
      useQuery({
        queryKey: actual.UPDATE_KEY,
        queryFn: () => Promise.reject(new Error("the test seeds the cache")),
        enabled: false,
        staleTime: Infinity,
      }),
  };
});

vi.mock("../lib/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api/client")>();
  return {
    ...actual,
    client: {
      GET: vi.fn(),
      POST: vi.fn(),
      PATCH: vi.fn(),
      PUT: vi.fn(),
      DELETE: vi.fn(),
    },
  };
});

import { ApiError } from "../lib/api/errors";
import { applyLocale } from "../lib/locale";
import { ShellOverlayProvider, useShellOverlaysOpen } from "../lib/shellOverlays";
import { apiMock, reply, strictReply } from "../lib/test/api";
import { UPDATE_KEY, type UpdateRead } from "../lib/updates";
import { FOCUS } from "../ui/card";
import { resetAnnouncedUpdates, UpdateBanner } from "./UpdateBanner";

const api = apiMock();

const AVAILABLE: UpdateRead = {
  current_version: "0.5.0",
  latest_version: "v999.0.0",
  update_available: true,
  release_notes:
    "# Die Neuerungen\n\n## Notes\n\n- Der Banner zeigt neue Versionen.\n\nEin **Satz** mit `code`.\n\n<script>alert(1)</script>",
  release_url: "https://example.test/release",
  dismissed: false,
  checked_at: "2026-11-24T10:00:00Z",
};

const UNAVAILABLE: UpdateRead = {
  ...AVAILABLE,
  update_available: false,
  latest_version: null,
  release_notes: null,
  release_url: null,
};

const DISMISSED: UpdateRead = {
  ...AVAILABLE,
  update_available: false,
  dismissed: true,
};

/**
 * Render the banner over a fresh cache. No answer seeds nothing — the pending
 * / failed face the start check shows. The `main` element is the shell's one
 * landmark (`ChromeFrame`), the focus fallback when a dismissed strip takes its
 * opener with it.
 */
function renderBanner(answer?: UpdateRead, client?: QueryClient) {
  const queryClient = client ?? new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (answer !== undefined) queryClient.setQueryData(UPDATE_KEY, answer);
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(
      QueryClientProvider,
      { client: queryClient },
      createElement(
        ShellOverlayProvider,
        null,
        // The shell's real landmark: programmatic focus target, not a tab
        // stop (ChromeFrame's main).
        createElement("main", { id: "main", tabIndex: -1 }),
        createElement(OverlayState),
        children,
      ),
    );
  const view = render(createElement(UpdateBanner), { wrapper });
  return { queryClient, ...view };
}

/** The shell's overlay flag, read beside the strip — the seam the writing page
 *  consumes (#1135). */
function OverlayState() {
  return createElement(
    "output",
    { "data-testid": "overlay-state" },
    useShellOverlaysOpen() ? "open" : "closed",
  );
}

async function openNotes(): Promise<HTMLElement> {
  fireEvent.click(screen.getByRole("button", { name: "Release notes" }));
  return screen.findByRole("dialog");
}

beforeEach(() => {
  applyLocale("en");
  resetAnnouncedUpdates();
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.useRealTimers();
  applyLocale(null);
});

describe("UpdateBanner — the persistent strip", () => {
  it("renders nothing while the check is pending or failed", () => {
    renderBanner();

    expect(screen.queryByTestId("update-banner")).toBeNull();
    expect(screen.queryByTestId("update-toast")).toBeNull();
    expect(screen.queryByText(/is available/)).toBeNull();
  });

  it("renders nothing when the check fails — never its sentence or status", async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const failure = new ApiError("x", { status: 503 });
    await expect(
      queryClient.fetchQuery({
        queryKey: UPDATE_KEY,
        queryFn: () => Promise.reject(failure),
        retry: false,
      }),
    ).rejects.toBe(failure);
    renderBanner(undefined, queryClient);

    // The check is a convenience: offline shows nothing, never an error
    // face or the failure's own English/status.
    expect(screen.queryByTestId("update-banner")).toBeNull();
    expect(screen.queryByTestId("update-toast")).toBeNull();
    expect(document.body.textContent).not.toContain("update check failed");
    expect(document.body.textContent).not.toContain("503");
  });

  it("stands silent when no newer release is available", () => {
    renderBanner(UNAVAILABLE);

    expect(screen.queryByTestId("update-banner")).toBeNull();
    expect(screen.queryByTestId("update-toast")).toBeNull();
    expect(screen.queryByText(/is available/)).toBeNull();
  });

  it("names the version and opens the notes from its door", async () => {
    renderBanner(AVAILABLE);

    const banner = screen.getByTestId("update-banner");
    // The strip is not a live region: the toast alone announces availability.
    expect(banner.getAttribute("role")).toBeNull();
    expect(banner.getAttribute("aria-live")).toBeNull();
    expect(within(banner).getByText("Narrare v999.0.0 is available")).toBeTruthy();
    expect(within(banner).getByRole("button", { name: "Release notes" })).toBeTruthy();
    expect(within(banner).getByRole("button", { name: "Later" })).toBeTruthy();

    const dialog = await openNotes();
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(within(dialog).getByRole("heading", { name: "What changed in v999.0.0" })).toBeTruthy();
  });

  it("Later defers the strip for this page load, without a wire write", () => {
    renderBanner(AVAILABLE);

    fireEvent.click(screen.getByRole("button", { name: "Later" }));

    expect(screen.queryByTestId("update-banner")).toBeNull();
    expect(screen.queryByTestId("update-toast")).toBeNull();
    expect(api.POST).not.toHaveBeenCalled();
  });
});

describe("UpdateBanner — the start toast", () => {
  it("announces once with role=status and clears after its moment", () => {
    vi.useFakeTimers();
    renderBanner(AVAILABLE);

    const toast = screen.getByTestId("update-toast");
    expect(toast.getAttribute("role")).toBe("status");
    expect(toast.getAttribute("aria-live")).toBe("polite");
    expect(toast.textContent).toContain("A newer release is available — v999.0.0");

    act(() => {
      vi.advanceTimersByTime(8000);
    });
    expect(screen.queryByTestId("update-toast")).toBeNull();
    // The banner is the standing surface; the notice's exit does not take it.
    expect(screen.getByTestId("update-banner")).toBeTruthy();
  });

  it("does not replay for a version it already announced, even after a remount", () => {
    vi.useFakeTimers();
    const first = renderBanner(AVAILABLE);
    expect(screen.getByTestId("update-toast")).toBeTruthy();
    act(() => {
      vi.advanceTimersByTime(8000);
    });
    first.unmount();

    renderBanner(AVAILABLE);

    expect(screen.queryByTestId("update-toast")).toBeNull();
  });
});

describe("ReleaseNotesDialog — the markdown and the two answers", () => {
  it("renders the release markdown through the components map, escaping raw HTML", async () => {
    renderBanner(AVAILABLE);
    const dialog = await openNotes();

    // The h1 becomes the panel's second-level heading, the h2 the next one.
    expect(within(dialog).getByRole("heading", { name: "Die Neuerungen" })).toBeTruthy();
    expect(within(dialog).getByRole("heading", { name: "Notes" })).toBeTruthy();
    expect(within(dialog).getByText("Der Banner zeigt neue Versionen.")).toBeTruthy();
    expect(within(dialog).getByText("Satz")).toBeTruthy();
    expect(within(dialog).getByText("code")).toBeTruthy();
    const link = within(dialog).getByRole("link", { name: "Open the release on GitHub" });
    expect(link.getAttribute("href")).toBe("https://example.test/release");

    // The security boundary: Markdown's raw HTML is text, never a live node.
    expect(dialog.querySelector("script")).toBeNull();
    expect(dialog.textContent).toContain("<script>");
  });

  it("renders an image in the release body as a link, never an <img>", async () => {
    renderBanner({
      ...AVAILABLE,
      release_notes: "![A screenshot](https://example.test/shot.png)",
    });
    const dialog = await openNotes();

    // No auto-fetch: the modal must not request a third-party URL on open.
    expect(dialog.querySelector("img")).toBeNull();
    const link = within(dialog).getByRole("link", { name: "A screenshot" });
    expect(link.getAttribute("href")).toBe("https://example.test/shot.png");
    expect(link.getAttribute("rel")).toBe("noreferrer");
  });

  it("renders a linked image's alt text once, never nested anchors", async () => {
    renderBanner({
      ...AVAILABLE,
      release_notes:
        "[![Build](https://img.shields.io/badge/build-passing.svg)](https://example.test/ci)",
    });
    const dialog = await openNotes();

    // The badge's own link is the one anchor; the image contributes its text.
    expect(dialog.querySelector("img")).toBeNull();
    expect(dialog.querySelectorAll("a a")).toHaveLength(0);
    const link = within(dialog).getByRole("link", { name: "Build" });
    expect(link.getAttribute("href")).toBe("https://example.test/ci");
  });

  it("renders an image with no source as text, not an anchor to this page", async () => {
    renderBanner({
      ...AVAILABLE,
      release_notes: "![No source]()",
    });
    const dialog = await openNotes();

    expect(dialog.querySelector("img")).toBeNull();
    expect(dialog.querySelector('a[href=""]')).toBeNull();
    expect(within(dialog).getByText("No source")).toBeTruthy();
  });

  it("renders a link with a sanitized href as text, not an anchor to this page", async () => {
    renderBanner({
      ...AVAILABLE,
      release_notes: "[Not a link](javascript:alert(1))",
    });
    const dialog = await openNotes();

    // The unsafe protocol becomes an empty href; the anchor must not survive.
    expect(dialog.querySelector('a[href=""]')).toBeNull();
    const text = within(dialog).getByText("Not a link");
    expect(text.closest("a")).toBeNull();
  });

  it("says so when the release has no body", async () => {
    renderBanner({ ...AVAILABLE, release_notes: null });
    const dialog = await openNotes();

    expect(within(dialog).getByText("No release notes were provided.")).toBeTruthy();
  });

  it("keeps the scroll region keyboard-focusable when the notes contain no links", async () => {
    renderBanner({ ...AVAILABLE, release_notes: "Plain release notes without any links." });
    const dialog = await openNotes();

    const scrollRegion = within(dialog).getByTestId("release-notes-body");
    expect(scrollRegion.getAttribute("tabindex")).toBe("0");
    expect(scrollRegion.className).toContain("focus-visible:ring-");
    scrollRegion.focus();
    expect(document.activeElement).toBe(scrollRegion);
  });

  it("Ignore this version posts the version, caches the answer and closes the strip", async () => {
    const { queryClient } = renderBanner(AVAILABLE);
    api.POST.mockImplementation(
      strictReply(reply.post("/api/updates/dismiss", 200, DISMISSED), {
        body: { version: "v999.0.0" },
      }),
    );
    const dialog = await openNotes();

    fireEvent.click(within(dialog).getByRole("button", { name: "Ignore this version" }));

    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/updates/dismiss", {
        body: { version: "v999.0.0" },
      }),
    );
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(screen.queryByTestId("update-banner")).toBeNull());
    expect(screen.queryByTestId("update-toast")).toBeNull();
    expect(queryClient.getQueryData(UPDATE_KEY)).toEqual(DISMISSED);
    // The dismissed strip took its opener with it: focus lands on the shell's
    // main landmark, never on <body>. The cleanup is a passive effect, so the
    // focus can land a beat after the dialog leaves the DOM.
    await waitFor(() =>
      expect(document.activeElement).toBe(document.getElementById("main")),
    );
  });

  it("a refused dismissal keeps the strip and the cached answer", async () => {
    const { queryClient } = renderBanner(AVAILABLE);
    const strictDismiss = strictReply(reply.post("/api/updates/dismiss", 200, DISMISSED), {
      body: { version: "v999.0.0" },
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strictDismiss(path, init);
      return Promise.reject(new Error("offline"));
    });
    const dialog = await openNotes();

    fireEvent.click(within(dialog).getByRole("button", { name: "Ignore this version" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(screen.getByTestId("update-banner")).toBeTruthy();
    expect(screen.getByText("Narrare v999.0.0 is available")).toBeTruthy();
    expect(queryClient.getQueryData(UPDATE_KEY)).toEqual(AVAILABLE);
    // The opener survived, so focus returns to it (the cleanup is passive).
    await waitFor(() =>
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "Release notes" })),
    );
  });

  it("Escape closes the modal and returns focus to its opener", async () => {
    renderBanner(AVAILABLE);
    const opener = screen.getByRole("button", { name: "Release notes" });
    fireEvent.click(opener);
    expect(screen.getByRole("dialog")).toBeTruthy();

    fireEvent.keyDown(document, { key: "Escape" });

    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(opener));
  });

  it("registers the open dialog as a shell overlay (#1135)", async () => {
    renderBanner(AVAILABLE);
    expect(screen.getByTestId("overlay-state").textContent).toBe("closed");

    await openNotes();
    // The shell flag stands while the dialog does, so the writing page's ghost
    // stands its capture-phase Escape down for this press.
    expect(screen.getByTestId("overlay-state").textContent).toBe("open");

    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.getByTestId("overlay-state").textContent).toBe("closed"));
  });

  it("a press on the scrim closes the modal, and the scrim is no tab stop", async () => {
    renderBanner(AVAILABLE);
    const dialog = await openNotes();

    // The Dialog scrim is a presentation surface, not a focusable close
    // button (spec §4 recorded delta): the panel holds both Close doors
    // (header cross and footer), no Close control stands outside it, and
    // a press on the scrim itself closes.
    const scrim = screen.getByTestId("dialog-scrim");
    expect(scrim.tagName).toBe("DIV");
    expect(scrim.getAttribute("tabindex")).toBeNull();
    expect(within(dialog).getAllByRole("button", { name: "Close" })).toHaveLength(2);
    fireEvent.mouseDown(scrim);

    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("ReleaseNotesDialog — the migration pins (Issue #1397 Task 10)", () => {
  const PANEL_CLASS =
    "relative flex max-h-[80vh] w-full max-w-xl flex-col rounded-[var(--radius-control)] border border-border bg-surface-container-lowest shadow-overlay [overscroll-behavior:contain]";
  const CROSS_CLASS = `shrink-0 rounded-[var(--radius-sm)] p-1 text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`;

  it("focus lands on the close cross when the dialog opens", async () => {
    renderBanner(AVAILABLE);
    const dialog = await openNotes();

    const cross = within(dialog).getAllByRole("button", { name: "Close" })[0];
    await waitFor(() => expect(document.activeElement).toBe(cross));
  });

  it("pins the exact panel, heading, cross, scroller and footer strings", async () => {
    renderBanner(AVAILABLE);
    const dialog = await openNotes();

    const panel = screen.getByTestId("release-notes-dialog");
    expect(panel.className).toBe(PANEL_CLASS);
    const labelledBy = dialog.getAttribute("aria-labelledby");
    const heading = labelledBy !== null ? document.getElementById(labelledBy) : null;
    expect(heading?.tagName).toBe("H2");
    expect(heading?.className).toBe("text-title font-semibold text-foreground");
    expect(heading?.parentElement?.className).toBe(
      "flex items-start justify-between gap-4 border-b border-rule px-6 py-4",
    );

    const cross = within(dialog).getAllByRole("button", { name: "Close" })[0];
    expect(cross?.className).toBe(CROSS_CLASS);
    expect(cross?.querySelector("svg")?.getAttribute("width")).toBe("16");

    const scroller = within(dialog).getByTestId("release-notes-body");
    expect(scroller.className).toBe(`overflow-y-auto px-6 py-4 ${FOCUS}`);
    expect(scroller.getAttribute("tabindex")).toBe("0");

    const footer = within(dialog)
      .getByRole("button", { name: "Ignore this version" })
      .parentElement?.parentElement;
    expect(footer?.className).toBe(
      "flex flex-wrap items-center justify-between gap-3 border-t border-rule px-6 py-4",
    );

    // The body scroller rides inside the pinned children region.
    expect(scroller.parentElement?.className).toBe("flex min-h-0 flex-1 flex-col");

    // The Dialog's scrim: the token scrim at the one blur plus the
    // overscroll gain, and no tab stop (spec §4 recorded delta) — the
    // Close buttons standing are the panel cross and the footer door.
    const scrim = screen.getByTestId("dialog-scrim");
    expect(scrim.tagName).toBe("DIV");
    expect(scrim.getAttribute("tabindex")).toBeNull();
    expect(scrim.className).toBe(
      "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]",
    );
    expect(
      screen
        .getAllByRole("button", { name: "Close" })
        .filter((button) => button.closest("[role='dialog']") === null),
    ).toHaveLength(0);
  });
});
