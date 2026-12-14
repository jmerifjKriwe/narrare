// @vitest-environment jsdom
/**
 * The feedback family (Task 4, D6): Skeleton, LoadingState, EmptyState
 * and ErrorState — the animate-pulse and role=alert pattern sources
 * standardised. The Spinner itself is pinned in spinner.test.tsx.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EmptyState, ErrorState, LoadingState, Skeleton } from "./feedback";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function stubMotion(matches: boolean) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({
      matches,
      media: "(prefers-reduced-motion: reduce)",
      addEventListener: () => {},
      removeEventListener: () => {},
    })),
  );
}

describe("Skeleton", () => {
  it("pulses as an aria-hidden placeholder", () => {
    const { container } = render(<Skeleton className="h-3 w-24" />);
    const bone = container.firstElementChild;
    expect(bone?.className).toContain("animate-pulse");
    expect(bone?.className).toContain("h-3");
    expect(bone?.getAttribute("aria-hidden")).toBe("true");
  });
});

describe("LoadingState", () => {
  it("speaks its label in a polite region and shows it", () => {
    stubMotion(false);
    render(<LoadingState label="Manuskript wird geladen …" />);
    expect(screen.getByRole("status").textContent).toContain("Manuskript wird geladen");
    // The visible line and the reader's copy carry the same sentence once each.
    expect(screen.getAllByText("Manuskript wird geladen …")).toHaveLength(2);
  });
});

describe("EmptyState", () => {
  it("carries title, description and the caller's action", () => {
    render(
      <EmptyState title="Keine Einträge" description="Noch nichts angelegt.">
        <button type="button">Anlegen</button>
      </EmptyState>,
    );
    expect(screen.getByText("Keine Einträge")).toBeTruthy();
    expect(screen.getByText("Noch nichts angelegt.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Anlegen" })).toBeTruthy();
  });
});

describe("ErrorState", () => {
  it("alerts with title and detail, and retries through the shared button", () => {
    const onRetry = vi.fn();
    render(
      <ErrorState title="Laden fehlgeschlagen" detail="Netzfehler" onRetry={onRetry} retryLabel="Erneut laden" />,
    );
    expect(screen.getByRole("alert").textContent).toContain("Laden fehlgeschlagen");
    expect(screen.getByText("Netzfehler")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Erneut laden" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("a busy retry disables", () => {
    render(<ErrorState title="Kaputt" onRetry={vi.fn()} retryLabel="Erneut" retryBusy />);
    expect((screen.getByRole("button", { name: "Erneut" }) as HTMLButtonElement).disabled).toBe(true);
  });
});