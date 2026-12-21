// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CopyButton } from "./ui";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("CopyButton", () => {
  it("copies its text, says so, then goes back to its label", async () => {
    vi.useFakeTimers();
    const writeText = vi.fn(async () => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    render(<CopyButton text="a red door" />);

    await act(async () => void fireEvent.click(screen.getByRole("button", { name: "Copy" })));
    expect(writeText).toHaveBeenCalledWith("a red door");
    expect(screen.getByRole("button").textContent).toBe("Copied");

    act(() => void vi.advanceTimersByTime(1400));
    expect(screen.getByRole("button").textContent).toBe("Copy");
  });

  it("keeps its label when the clipboard is unavailable", async () => {
    vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockRejectedValue(new Error("denied")) } });
    render(<CopyButton text="a red door" />);

    await act(async () => void fireEvent.click(screen.getByRole("button")));
    expect(screen.getByRole("button").textContent).toBe("Copy");
  });
});
