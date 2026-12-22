// Where the gallery points for argus-lens docs, and the "Captioned by" line built from recorded data.
//
// Lens's docs are not imported here: argus-handbook publishes them, at lens's `dev` (ADR-0016). Help links
// go to lens's README or docs/ files on GitHub at the source the gallery was baked with, so they match its
// captions: the release tag for a release, the commit for a dev build.
// A section that lens added later (`since`) links to the first release that has it when the bake is older,
// and a section that lens moved (`moved`) links to its new place from the release that moved it.

import type { CaptionParams, CaptionRecord } from "./types";

export const LENS_REPO = "https://github.com/smk762/argus-lens";
const PYPI = "https://pypi.org/project/argus-lens";
/** Lens's current docs, as argus-handbook publishes them from lens's `dev`. */
export const LENS_HANDBOOK = "https://docs.dragonhound.dev/packages/lens/";

interface SectionDef {
  anchor: string;
  title: string;
  /** The file in lens's repo; README.md when unset. */
  file?: string;
  /** The first lens release with this file and anchor, when it is newer than 0.7.0. */
  since?: string;
  /** Where the section lives from release `since` on, when lens moved it there. */
  moved?: { since: string; file: string; anchor: string };
}

/** Lens 0.16.0 rewrote its README as an overview and moved the reference sections to docs/ (argus-lens#171). */
const DOCS_SPLIT = "0.16.0";

/** Sections the UI links to, at the README anchors lens used from 0.7.0 until it moved them. */
export const LENS_SECTIONS = {
  overview: { anchor: "", title: "Overview" },
  assembly: { anchor: "what-the-assembly-pipeline-does", title: "What the assembly pipeline does" },
  features: {
    anchor: "features",
    title: "Features and backends",
    moved: { since: DOCS_SPLIT, file: "docs/backends.md", anchor: "" },
  },
  cli: { anchor: "cli", title: "Command-line interface", moved: { since: DOCS_SPLIT, file: "docs/usage.md", anchor: "cli" } },
  refine: {
    anchor: "refinement-llm-rewrite-validated",
    title: "Refinement (LLM rewrite, validated)",
    moved: { since: DOCS_SPLIT, file: "docs/refinement.md", anchor: "" },
  },
  xmp: { anchor: "immich", title: "XMP sidecars and Immich", moved: { since: DOCS_SPLIT, file: "docs/immich.md", anchor: "" } },
  captionResult: { anchor: "", title: "Caption result reference", file: "docs/caption-result.md", since: "0.11.0" },
  resultFields: { anchor: "fields", title: "Caption result fields", file: "docs/caption-result.md", since: "0.11.0" },
  resultMetadata: { anchor: "metadata", title: "Caption result metadata", file: "docs/caption-result.md", since: "0.11.0" },
  cliReference: { anchor: "", title: "CLI reference", file: "docs/cli.md", since: "0.11.0" },
} as const satisfies Record<string, SectionDef>;
export type LensSection = keyof typeof LENS_SECTIONS;

export interface LensSource {
  /** The version string recorded in index.json. */
  version: string;
  /** Git ref the docs links use: `v<version>` for a release, the commit for a dev build, else `dev`. */
  ref: string;
  /** Short commit sha, when the version carries one (setuptools-scm `+g<sha>`). */
  sha: string | null;
  /** True for a plain X.Y.Z release, which has a PyPI page and a tag. */
  release: boolean;
}

const RELEASE = /^\d+\.\d+\.\d+$/;
const SCM_SHA = /\+g([0-9a-f]{7,40})(?:\.|$)/;

export function lensSource(version: string | undefined | null): LensSource {
  const v = (version ?? "").trim();
  if (RELEASE.test(v)) return { version: v, ref: `v${v}`, sha: null, release: true };
  const sha = SCM_SHA.exec(v)?.[1] ?? null;
  return { version: v, ref: sha ?? "dev", sha: sha ? sha.slice(0, 7) : null, release: false };
}

const LEADING = /^(\d+)\.(\d+)\.(\d+)/;

/** True when *version*'s leading X.Y.Z is older than *since*; false when it has none (dev). */
function olderThan(version: string | undefined | null, since: string): boolean {
  const a = LEADING.exec((version ?? "").trim());
  const b = LEADING.exec(since);
  if (!a || !b) return false;
  for (let i = 1; i <= 3; i++) {
    if (Number(a[i]) !== Number(b[i])) return Number(a[i]) < Number(b[i]);
  }
  return false;
}

export function lensDocUrl(section: LensSection, version: string | undefined | null): string {
  const def: SectionDef = LENS_SECTIONS[section];
  const ref = def.since && olderThan(version, def.since) ? `v${def.since}` : lensSource(version).ref;
  const place = def.moved && !olderThan(version, def.moved.since) ? def.moved : def;
  return `${LENS_REPO}/blob/${ref}/${place.file ?? "README.md"}${place.anchor ? `#${place.anchor}` : ""}`;
}

export function lensTreeUrl(version: string | undefined | null): string {
  return `${LENS_REPO}/tree/${lensSource(version).ref}`;
}

/** The PyPI page for a release; the project page otherwise (dev builds aren't published). */
export function lensPypiUrl(version: string | undefined | null): string {
  const src = lensSource(version);
  return src.release ? `${PYPI}/${src.version}/` : `${PYPI}/`;
}

const text = (value: unknown): string | null => (typeof value === "string" && value.trim() ? value.trim() : null);

export interface CaptionedBy {
  /** The lens release that wrote the caption, when the bake recorded it (index 1.5+). */
  lensVersion: string | null;
  backend: string;
  /** The rewriter model, when lens recorded a refine outcome with one. */
  refineModel: string | null;
  /** Whether lens kept the rewrite for at least one variant. */
  refineAccepted: boolean;
  /** Why lens skipped the rewrite, when it says. */
  refineSkipped: string | null;
  /** Lens 0.17+: the stage that tagged the photo and the one that wrote the prose, each with its model when recorded. */
  tag: { stage: string; model: string | null } | null;
  prose: { stage: string; model: string | null } | null;
  /** The openai-compat prompt preset name, or `custom` for literal prompt text. */
  promptPreset: string | null;
}

/**
 * Who captioned this photo, from what the bake recorded and nothing else. The stages, models and prompt preset
 * come from lens 0.17's `metadata.backends`; a caption from an older lens has only the backend name (e.g. `hybrid`).
 */
export function captionedBy(caption: CaptionRecord): CaptionedBy {
  const refine = caption.refine;
  const b = caption.backends;
  const stage = (name: unknown, model: unknown) => {
    const named = text(name);
    return named ? { stage: named, model: text(model) } : null;
  };
  return {
    lensVersion: text(caption.lens_version),
    backend: caption.backend_name || "",
    refineModel: refine?.model || null,
    refineAccepted: (refine?.accepted?.length ?? 0) > 0,
    refineSkipped: refine?.skipped || null,
    tag: stage(b?.tag, b?.tag_model),
    prose: stage(b?.prose, b?.prose_model),
    promptPreset: text(b?.prompt_preset),
  };
}

/** One clause naming the recorded tag and prose models, or null when lens recorded no stages. */
export function stagesSummary(by: CaptionedBy): string | null {
  const name = (s: { stage: string; model: string | null }) => (s.model ? `${s.model} (${s.stage})` : s.stage);
  const parts: string[] = [];
  if (by.tag) parts.push(`tags by ${name(by.tag)}`);
  if (by.prose) {
    let prose = `prose by ${name(by.prose)}`;
    if (by.promptPreset === "custom") prose += " with a custom prompt";
    else if (by.promptPreset) prose += ` with the "${by.promptPreset}" prompt preset`;
    parts.push(prose);
  }
  return parts.length ? parts.join(", ") : null;
}

/** One clause for the refine outcome, or null when lens recorded none. */
export function refineSummary(by: CaptionedBy): string | null {
  if (by.refineSkipped) return `LLM rewrite skipped (${by.refineSkipped})`;
  if (!by.refineModel) return null;
  return by.refineAccepted ? `refined by ${by.refineModel}` : `${by.refineModel}'s rewrite was not kept`;
}

/**
 * How the gallery was captioned, from the run settings the bake recorded, or null when it recorded none.
 * A prompt with no spaces is a lens preset name; anything else is literal prompt text and is called custom.
 */
export function captionSettings(params: CaptionParams | null | undefined): string | null {
  if (!params) return null;
  const parts: string[] = [];
  const tagModel = text(params.tag_model);
  const proseModel = text(params.prose_model);
  const prompt = text(params.prose_prompt);
  const fallback = text(params.prose_prompt_default);
  const refineModel = text(params.refine_model);
  if (tagModel) parts.push(`Tags by ${tagModel}.`);
  if (proseModel || prompt) {
    let prose = `Prose by ${proseModel ?? "the prose model"}`;
    if (prompt && !/\s/.test(prompt)) {
      prose += ` with lens's "${prompt}" prompt preset`;
      if (fallback && fallback !== prompt) prose += ` (lens's default is "${fallback}")`;
    } else if (prompt) {
      prose += " with a custom prompt";
    }
    parts.push(`${prose}.`);
  }
  if (refineModel) parts.push(`Checked rewrite by ${refineModel}.`);
  return parts.length ? parts.join(" ") : null;
}
