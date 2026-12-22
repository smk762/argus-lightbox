// @vitest-environment jsdom
import { readFileSync } from "node:fs";

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { GalleryIndex, ListPhoto } from "@/lib/types";

import { MetadataTab } from "./MetadataTab";

const index = JSON.parse(readFileSync("public/data/index.json", "utf8")) as GalleryIndex;
const basePhoto = index.photos[0] as ListPhoto;

afterEach(cleanup);

describe("MetadataTab", () => {
  it("omits null EXIF values instead of rendering literal null text", () => {
    const exif = JSON.parse('{"camera":"Canon EOS R6","focal_length_mm":null,"aperture":null}');
    render(<MetadataTab photo={{ ...basePhoto, exif }} lensVersion={index.lens_version} />);
    expect(screen.getByText("Canon EOS R6")).toBeTruthy();
    expect(screen.queryByText(/null mm/)).toBeNull();
    expect(screen.queryByText(/ƒ\/null/)).toBeNull();
    expect(screen.queryByText("Focal length")).toBeNull();
    expect(screen.queryByText("Aperture")).toBeNull();
  });

  it("treats EXIF containing only null values as empty", () => {
    const exif = JSON.parse('{"focal_length_mm":null,"aperture":null}');
    render(<MetadataTab photo={{ ...basePhoto, exif }} lensVersion={index.lens_version} />);
    expect(screen.getByText("No EXIF in this image.")).toBeTruthy();
  });

  it("renders numeric EXIF focal length and aperture values", () => {
    render(
      <MetadataTab
        photo={{ ...basePhoto, exif: { focal_length_mm: 50, focal_length_35mm: 50, aperture: 1.8 } }}
        lensVersion={index.lens_version}
      />,
    );
    expect(screen.getByText("50 mm (50 mm eq.)")).toBeTruthy();
    expect(screen.getByText("ƒ/1.8")).toBeTruthy();
  });
});
