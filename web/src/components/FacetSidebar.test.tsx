// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { FacetSidebar } from "./FacetSidebar";

afterEach(cleanup);

describe("FacetSidebar", () => {
  it("lists a selected term that ranks below the collapsed limit", () => {
    const terms = Array.from({ length: 12 }, (_, i) => ({ term: `term ${i}`, count: 12 - i, selected: i === 11 }));
    render(
      <FacetSidebar
        groups={["setting"]}
        facets={{ setting: terms }}
        selection={{ setting: ["term 11"] }}
        onToggle={() => {}}
        onClear={() => {}}
      />,
    );
    const boxes = screen.getAllByRole<HTMLInputElement>("checkbox");
    const labelOf = (box: HTMLInputElement) => box.parentElement?.querySelector("span")?.textContent;
    expect(boxes.map(labelOf)).toEqual([
      "term 0",
      "term 1",
      "term 2",
      "term 3",
      "term 4",
      "term 5",
      "term 6",
      "term 7",
      "term 11",
    ]);
    expect(boxes.filter((box) => box.checked).map(labelOf)).toEqual(["term 11"]);
    expect(screen.getByRole("button", { name: "Show all 12" })).toBeTruthy();
  });
});
