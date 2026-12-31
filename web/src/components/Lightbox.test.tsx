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
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /Click here to show new images/i })).toBeNull(),
    );
  });

  it("ignores a stale detail response that settles after a caption update", async () => {
    const p1 = makePhoto("aaaa1111aaaa1111", "first caption");
    const listIndex = makeListIndex([p1], 0);
    const initial: PrerenderedGallery = {
      meta: {
        version: listIndex.version,
        generated_at: listIndex.generated_at,
        source: listIndex.source,
        lens_version: listIndex.lens_version,
        categories: listIndex.categories,
      },
      total: 1,
      firstPage: [
        {
          id: p1.id,
          thumb: p1.thumb,
          width: p1.width,
          height: p1.height,
          color: p1.color,
          facets: p1.facets,
          exif: {},
          provenance: p1.provenance,
          caption: { final_caption: p1.caption.final_caption, caption_variants: {} },
        },
      ],
      facets: {},
    };

    const stale = deferred<DetailFields>();
    const fresh = deferred<DetailFields>();
    mockedLoadList
      .mockResolvedValueOnce(listIndex)
      .mockResolvedValueOnce(makeListIndex([makePhoto(p1.id, "setting caption for aaaa1111aaaa1111")], 0));
    mockedLoadDetail.mockReturnValueOnce(stale.promise).mockReturnValueOnce(fresh.promise);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ updated: [p1.id], skipped: [] }),
      }),
    );

    window.history.replaceState(null, "", `/?photo=${p1.id}`);
    render(<Lightbox initial={initial} />);

    await waitFor(() => expect(mockedLoadDetail).toHaveBeenCalledTimes(1));

    // Apply a caption update while the initial detail fetch is still in flight.
    fireEvent.click(screen.getByRole("button", { name: "Select page" }));
    fireEvent.click(screen.getByRole("button", { name: "Use for selected (1)" }));

    await waitFor(() => expect(mockedLoadDetail).toHaveBeenCalledTimes(2));

    // New detail resolves first, then the stale pre-update request settles later.
    await act(async () => {
      fresh.resolve(makeDetail("fresh-compaction-note"));
      await Promise.resolve();
    });
    await act(async () => {
      stale.resolve(makeDetail("stale-compaction-note"));
      await Promise.resolve();
    });

    fireEvent.click(screen.getByRole("tab", { name: "How it was built" }));
    expect(screen.getByText("fresh-compaction-note")).toBeTruthy();
    expect(screen.queryByText("stale-compaction-note")).toBeNull();
  });
});
