// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { loadDetail, loadList, loadStatus } from "@/lib/data";
import type { PrerenderedGallery } from "@/lib/prerender";
import type { DetailFields, ListIndex, ListPhoto } from "@/lib/types";

import { Lightbox } from "./Lightbox";

vi.mock("@/lib/data", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/data")>();
  return {
    ...actual,
    loadList: vi.fn(),
    loadStatus: vi.fn(),
    loadDetail: vi.fn(),
  };
});

const mockedLoadList = vi.mocked(loadList);
const mockedLoadStatus = vi.mocked(loadStatus);
const mockedLoadDetail = vi.mocked(loadDetail);

function makePhoto(id: string, finalCaption: string): ListPhoto {
  return {
    id,
    sha256: id.repeat(16).slice(0, 64),
    image: `images/${id}.webp`,
    thumb: `thumbs/${id}.webp`,
    xmp: `xmp/${id}.xmp`,
    width: 800,
    height: 600,
    color: "#334455",
    caption: {
      final_caption: finalCaption,
      caption_variants: {
        pose_composition: finalCaption,
        setting: `setting caption for ${id}`,
      },
      selected_category: "pose_composition",
      raw_tags: "outdoors, daylight",
      raw_prose: finalCaption,
      backend_name: "hybrid:ram+florence2",
    },
    facets: { pose_composition: ["outdoors"] },
    exif: {},
    provenance: { title: `Photo ${id}` },
  };
}

function makeListIndex(photos: ListPhoto[], queue?: number): ListIndex {
  return {
    version: "1.5",
    generated_at: "2026-12-31T00:00:00+00:00",
    source: "folder",
    lens_version: "0.20.1",
    categories: ["pose_composition", "setting"],
    photos,
    ...(queue !== undefined ? { queue } : {}),
  };
}

function makeDetail(note: string): DetailFields {
  return {
    explain: {
      buckets: { tags: {}, prose: {} },
      compaction_notes: [note],
      subjects: null,
      drift: false,
    },
    compare: {},
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/");
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
  if (!HTMLDialogElement.prototype.close) {
    HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
      this.removeAttribute("open");
    };
  }
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("Lightbox", () => {
  it("clears the pending new-images button when applying a caption choice", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const p1 = makePhoto("aaaa1111aaaa1111", "first caption");
    const p2 = makePhoto("bbbb2222bbbb2222", "second caption");

    mockedLoadList
      .mockResolvedValueOnce(makeListIndex([p1], 1))
      .mockResolvedValueOnce(makeListIndex([p1, p2], 0));
    mockedLoadStatus.mockResolvedValue({
      queue: 0,
      count: 2,
      generated_at: "2026-12-31T00:00:05+00:00",
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ updated: [p1.id], skipped: [] }),
      }),
    );

    render(<Lightbox />);

    await waitFor(() => expect(screen.getByRole("button", { name: "Select page" })).toBeTruthy());

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Click here to show new images (1)" })).toBeTruthy(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Select page" }));
    fireEvent.click(screen.getByRole("button", { name: "Use for selected (1)" }));

    await waitFor(() => expect(mockedLoadList).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("button", { name: /Click here to show new images/i })).toBeNull();
  });

});
