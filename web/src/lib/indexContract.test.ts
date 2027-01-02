// The committed bakes against types.ts: every key a bake wrote is declared, and every required key is there.
// `fixture --check` keeps the fixture equal to what the current bake writes, so a field added, renamed or
// dropped in bake/ fails here until types.ts follows.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import {
  type CaptionBackends,
  type CaptionRecord,
  type Composed,
  type Exif,
  type Explain,
  type GalleryIndex,
  INDEX_VERSION,
  type Photo,
  type Subjects,
  type ThumbSource,
} from "./types";

/** Every key of T and whether T requires it. tsc rejects a list that differs from the type. */
type Keys<T> = { [K in keyof T]-?: T extends Record<K, T[K]> ? "required" : "optional" };
type KeyList = Record<string, "required" | "optional">;

const INDEX = {
  version: "required",
  generated_at: "required",
  source: "required",
  lens_version: "required",
  categories: "required",
  photos: "required",
  queue: "optional",
  caption_params: "optional",
} satisfies Keys<GalleryIndex>;

const PHOTO = {
  id: "required",
  sha256: "required",
  image: "required",
  thumb: "required",
  thumbs: "optional",
  xmp: "required",
  width: "required",
  height: "required",
  color: "required",
  caption: "required",
  explain: "required",
  compare: "required",
  facets: "required",
  exif: "required",
  provenance: "required",
} satisfies Keys<Photo>;

const THUMB = { src: "required", width: "required" } satisfies Keys<ThumbSource>;

const CAPTION = {
  final_caption: "required",
  caption_variants: "required",
  selected_category: "required",
  raw_tags: "required",
  raw_prose: "required",
  backend_name: "required",
  profile: "optional",
  version: "optional",
  refine: "optional",
  backends: "optional",
  monochrome: "optional",
  lens_version: "optional",
} satisfies Keys<CaptionRecord>;

const REFINE = {
  model: "optional",
  accepted: "optional",
  skipped: "optional",
} satisfies Keys<NonNullable<CaptionRecord["refine"]>>;

const BACKENDS = {
  tag: "optional",
  tag_model: "optional",
  prose: "optional",
  prose_model: "optional",
  prompt_preset: "optional",
} satisfies Keys<CaptionBackends>;

const EXPLAIN = {
  buckets: "required",
  compaction_notes: "required",
  subjects: "required",
  drift: "required",
} satisfies Keys<Explain>;

const BUCKETS = { tags: "required", prose: "required" } satisfies Keys<Explain["buckets"]>;

const SUBJECTS = {
  count: "required",
  multiple: "required",
  tag_count: "required",
  prose_count: "required",
  agree: "required",
  evidence: "required",
} satisfies Keys<Subjects>;

const COMPARE = { tags: "optional", prose: "optional", hybrid: "optional" } satisfies Keys<Photo["compare"]>;

const COMPOSED = { final_caption: "required", caption_variants: "required" } satisfies Keys<Composed>;

const EXIF = {
  camera: "optional",
  lens: "optional",
  focal_length_mm: "optional",
  focal_length_35mm: "optional",
  aperture: "optional",
  shutter: "optional",
  exposure_s: "optional",
  iso: "optional",
  taken_at: "optional",
  software: "optional",
} satisfies Keys<Exif>;

/** What is wrong with one object's keys. An absent optional object has nothing to check. */
function keyProblems(where: string, value: object | null | undefined, keys: KeyList): string[] {
  if (value == null) return [];
  return [
    ...Object.keys(value)
      .filter((key) => !Object.hasOwn(keys, key))
      .map((key) => `${where}.${key} is not in types.ts`),
    ...Object.keys(keys)
      .filter((key) => keys[key] === "required" && !Object.hasOwn(value, key))
      .map((key) => `${where}.${key} is required in types.ts but missing`),
  ];
}

/** Maps with open keys (facets, caption_variants, profile, provenance, caption_params) are not walked. */
function indexProblems(index: GalleryIndex): string[] {
  const problems = index.photos.flatMap((photo) => [
    ...keyProblems("photo", photo, PHOTO),
    ...(photo.thumbs ?? []).flatMap((thumb) => keyProblems("photo.thumbs[]", thumb, THUMB)),
    ...keyProblems("caption", photo.caption, CAPTION),
    ...keyProblems("caption.refine", photo.caption?.refine, REFINE),
    ...keyProblems("caption.backends", photo.caption?.backends, BACKENDS),
    ...keyProblems("explain", photo.explain, EXPLAIN),
    ...keyProblems("explain.buckets", photo.explain?.buckets, BUCKETS),
    ...keyProblems("explain.subjects", photo.explain?.subjects, SUBJECTS),
    ...keyProblems("compare", photo.compare, COMPARE),
    ...Object.values(photo.compare ?? {}).flatMap((composed) => keyProblems("compare.*", composed, COMPOSED)),
    ...keyProblems("exif", photo.exif, EXIF),
  ]);
  return [...new Set([...keyProblems("index", index, INDEX), ...problems])];
}

const read = (dir: string) =>
  JSON.parse(readFileSync(new URL(`../../public/${dir}/index.json`, import.meta.url), "utf-8")) as GalleryIndex;

describe("index.json against types.ts", () => {
  // The tape bake has fields the fixture never does (refine, monochrome, caption_params).
  it.each(["data", "data-tape"])("%s has only declared keys and every required one", (dir) => {
    const index = read(dir);
    expect(index.photos.length).toBeGreaterThan(0);
    expect(indexProblems(index)).toEqual([]);
  });

  // Only the fixture: the tape bake may stay on an older minor until it is re-baked.
  it("describes the version the bake writes", () => {
    expect(read("data").version).toBe(INDEX_VERSION);
  });

  it("reports an undeclared key and a missing one", () => {
    const index = read("data");
    const photo: Partial<Photo> = { ...index.photos[0] };
    delete photo.color;
    const changed = { ...index, photos: [{ ...photo, exif: { ...photo.exif, gps: 1 } }] } as unknown as GalleryIndex;
    expect(indexProblems(changed)).toEqual([
      "photo.color is required in types.ts but missing",
      "exif.gps is not in types.ts",
    ]);
  });
});
