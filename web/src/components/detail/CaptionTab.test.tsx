// @vitest-environment jsdom
import { readFileSync } from "node:fs";

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { GalleryIndex } from "@/lib/types";

import { CaptionTab } from "./CaptionTab";

const index = JSON.parse(readFileSync("public/data/index.json", "utf8")) as GalleryIndex;

afterEach(cleanup);

function useButtons(readOnly: boolean, onUse: (category: string) => void) {
  render(
    <CaptionTab
      photo={index.photos[0]}
      categories={index.categories}
      lensVersion={index.lens_version}
      terms={[]}
      applying={false}
      readOnly={readOnly}
      onUse={onUse}
    />,
  );
  return screen.getAllByRole<HTMLButtonElement>("button", { name: "Use as final" });
}

describe("CaptionTab", () => {
  it("cannot choose a final caption in the read-only demo", () => {
    const onUse = vi.fn();
    for (const button of useButtons(true, onUse)) fireEvent.click(button);
    expect(onUse).not.toHaveBeenCalled();
  });

  it("chooses one in a local gallery", () => {
    const onUse = vi.fn();
    fireEvent.click(useButtons(false, onUse)[0]);
    expect(onUse).toHaveBeenCalledOnce();
  });
});
