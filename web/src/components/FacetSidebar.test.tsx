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
        groups={["detail"]}
        facets={{ detail: terms }}
        selection={{ detail: ["term 11"] }}
        onToggle={() => {}}
        onClear={() => {}}
      />,
    );
    const checked = screen.getAllByRole<HTMLInputElement>("checkbox", { hidden: true }).filter((box) => box.checked);
    expect(checked.map((box) => box.parentElement?.textContent)).toEqual(["term 111"]);
    expect(screen.queryByText("term 10")).toBeNull();
  });
});
