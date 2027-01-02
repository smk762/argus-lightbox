// The baked index contract (bake/src/lightbox_bake/index.py). `caption` keeps
// argus-lens's CaptionResult field names so a live /caption response fits the
// same shape.

export type Category = string;

export interface CaptionRecord {
  final_caption: string;
  caption_variants: Record<string, string>;
  selected_category: string;
  raw_tags: string;
  raw_prose: string;
  backend_name: string;
  profile?: Record<string, unknown>;
  version?: number;
  /** Present when lens rewrote the assembled caption, or skipped that rewrite. */
  refine?: { model?: string; accepted?: string[]; skipped?: string };
  /** Index 1.3+: which models made the caption (lens 0.17+'s `metadata.backends`). A side lens left null is absent. */
  backends?: CaptionBackends;
  /** Index 1.4+: lens found no colour in the photo, so assembly folded colour tags into `monochrome`. */
  monochrome?: true;
  /** Index 1.5+: the lens release that wrote the caption. The index's own `lens_version` is the one that recomposed it. */
  lens_version?: string;
}

/** Lens's `metadata.backends`: stage names, model ids and the openai-compat prompt preset (`"custom"` for literal text). */
export interface CaptionBackends {
  tag?: string;
  tag_model?: string;
  prose?: string;
  prose_model?: string;
  prompt_preset?: string;
}

export interface Subjects {
  count: number | null;
  multiple: boolean;
  tag_count: number | null;
  prose_count: number | null;
  agree: boolean;
  evidence: string[];
}

export interface Explain {
  buckets: { tags: Record<string, string[]>; prose: Record<string, string[]> };
  compaction_notes: string[];
  subjects: Subjects | null;
  drift: boolean;
}

export interface Composed {
  final_caption: string;
  caption_variants: Record<string, string>;
}

export interface Exif {
  camera?: string;
  lens?: string;
  focal_length_mm?: number;
  focal_length_35mm?: number;
  aperture?: number;
  shutter?: string;
  exposure_s?: number;
  iso?: number;
  taken_at?: string;
  software?: string;
}

/** One grid thumbnail rendition (index 1.2+): a path in the data dir and its pixel width. */
export interface ThumbSource {
  src: string;
  width: number;
}

export interface Photo {
  id: string;
  sha256: string;
  image: string;
  thumb: string;
  /** Index 1.2+: grid thumbnails narrowest first, for `srcset`; the last one is `thumb`. */
  thumbs?: ThumbSource[];
  xmp: string;
  width: number;
  height: number;
  color: string;
  caption: CaptionRecord;
  explain: Explain;
  compare: Partial<Record<"tags" | "prose" | "hybrid", Composed>>;
  facets: Record<string, string[]>;
  exif: Exif;
  provenance: Record<string, string>;
}

export interface GalleryIndex {
  version: string;
  generated_at: string;
  source: "fixture" | "tape" | "folder" | string;
  lens_version: string;
  categories: Category[];
  photos: Photo[];
  /** Folder bakes: images not in `photos` yet. Absent once a fixture or tape bake is written. */
  queue?: number;
  /** Index 1.1+: the run settings every caption was recorded with, when all photos agree. */
  caption_params?: CaptionParams;
}

/** Run settings recorded with a caption (cortex `caption.params`). Every field is optional. */
export interface CaptionParams {
  tag_model?: string;
  prose_model?: string;
  /** A lens prompt preset name, or the literal prompt text. */
  prose_prompt?: string;
  /** Lens's default preset at the recorded version, when the run used another one. */
  prose_prompt_default?: string;
  refine_model?: string;
  [key: string]: unknown;
}

/** The index version these types describe: the bake's `INDEX_VERSION` (`indexContract.test.ts` compares them). */
export const INDEX_VERSION = "1.5";
export const SUPPORTED_INDEX_MAJOR = INDEX_VERSION.split(".")[0];

/** The per-photo fields only the detail view's Explain and Compare tabs read. */
export const DETAIL_FIELDS = ["explain", "compare"] as const;
export type DetailFields = Pick<Photo, (typeof DETAIL_FIELDS)[number]>;

/**
 * A photo as the gallery list carries it. A static export splits the index into `list.json`
 * (photos without the detail fields) and `detail/<id>.json` (the detail fields), so the grid,
 * search and facets load about half the bytes; a folder gallery serves full photos.
 */
export type ListPhoto = Omit<Photo, keyof DetailFields> & Partial<DetailFields>;

export interface ListIndex extends Omit<GalleryIndex, "photos"> {
  photos: ListPhoto[];
}

/** What the grid needs to draw a thumbnail: a list photo, or a card baked into the page. */
export interface GridPhoto {
  id: string;
  thumb: string;
  thumbs?: ThumbSource[];
  width: number;
  height: number;
  color: string;
  facets: Record<string, string[]>;
  exif: Pick<Exif, "camera">;
  provenance: { title?: string };
  caption: Pick<CaptionRecord, "final_caption" | "caption_variants">;
}

/** Index fields the page shows before the photo list loads. */
export type IndexMeta = Pick<
  GalleryIndex,
  "version" | "generated_at" | "source" | "lens_version" | "categories" | "caption_params"
>;
