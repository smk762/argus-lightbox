// The lens doc links and the "Captioned by" line, checked against both committed bakes.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { checkIndex } from "./data";
import {
  LENS_HANDBOOK,
  LENS_SECTIONS,
  type LensSection,
  captionSettings,
  captionedBy,
  lensDocUrl,
  lensPypiUrl,
  lensSource,
  lensTreeUrl,
  refineSummary,
  stagesSummary,
} from "./lensDocs";
import type { GalleryIndex } from "./types";

const load = (dir: string) =>
  checkIndex(JSON.parse(readFileSync(new URL(`../../public/${dir}/index.json`, import.meta.url), "utf-8")) as GalleryIndex);

describe("lensSource", () => {
  it("links a release to its tag and PyPI page", () => {
    expect(lensSource("0.10.0")).toEqual({ version: "0.10.0", ref: "v0.10.0", sha: null, release: true });
    expect(lensPypiUrl("0.10.0")).toBe("https://pypi.org/project/argus-lens/0.10.0/");
    expect(lensTreeUrl("0.10.0")).toBe("https://github.com/smk762/argus-lens/tree/v0.10.0");
  });

  it("links a dev build to its commit, and not to a PyPI release", () => {
    const src = lensSource("0.10.1.dev11+gcfb16b3f1");
    expect(src).toMatchObject({ ref: "cfb16b3f1", sha: "cfb16b3", release: false });
    expect(lensSource("0.10.1.dev11+gcfb16b3.d20261113").ref).toBe("cfb16b3");
    expect(lensPypiUrl("0.10.1.dev11+gcfb16b3")).toBe("https://pypi.org/project/argus-lens/");
  });

  it("falls back to dev when the version says nothing usable", () => {
    expect(lensSource("").ref).toBe("dev");
    expect(lensSource(undefined).ref).toBe("dev");
    expect(lensSource("0.10.1.dev3").ref).toBe("dev");
    // A local build label (the tape's lens 0.10.0 plus PRs) names no commit, so it is not linked as 0.10.0.
    expect(lensSource("0.10.0+pr90.94")).toEqual({ version: "0.10.0+pr90.94", ref: "dev", sha: null, release: false });
  });

  it("builds README section links", () => {
    expect(lensDocUrl("refine", "0.10.0")).toBe(
      "https://github.com/smk762/argus-lens/blob/v0.10.0/README.md#refinement-llm-rewrite-validated",
    );
    expect(lensDocUrl("overview", "0.10.0")).toBe("https://github.com/smk762/argus-lens/blob/v0.10.0/README.md");
  });

  it("links the caption-result reference at the baked version, or its first release when older", () => {
    expect(lensDocUrl("resultMetadata", "0.13.0")).toBe(
      "https://github.com/smk762/argus-lens/blob/v0.13.0/docs/caption-result.md#metadata",
    );
    expect(lensDocUrl("resultFields", "0.11.0")).toBe(
      "https://github.com/smk762/argus-lens/blob/v0.11.0/docs/caption-result.md#fields",
    );
    // The fixture's 0.7.0 predates the reference, so it links the first release that has it.
    expect(lensDocUrl("captionResult", "0.7.0")).toBe(
      "https://github.com/smk762/argus-lens/blob/v0.11.0/docs/caption-result.md",
    );
    expect(lensDocUrl("cliReference", "0.10.1.dev11+gcfb16b3")).toBe(
      "https://github.com/smk762/argus-lens/blob/v0.11.0/docs/cli.md",
    );
    expect(lensDocUrl("cliReference", "0.12.1.dev2+gabc1234")).toBe(
      "https://github.com/smk762/argus-lens/blob/abc1234/docs/cli.md",
    );
    expect(lensDocUrl("resultMetadata", "")).toBe("https://github.com/smk762/argus-lens/blob/dev/docs/caption-result.md#metadata");
  });

  it("links a README section lens moved to docs/ at its new place from 0.16.0 on", () => {
    const blob = "https://github.com/smk762/argus-lens/blob";
    // Before the move: the README anchor, as at every release from 0.7.0.
    expect(lensDocUrl("cli", "0.15.0")).toBe(`${blob}/v0.15.0/README.md#cli`);
    expect(lensDocUrl("xmp", "0.11.0")).toBe(`${blob}/v0.11.0/README.md#immich`);
    // From 0.16.0: the docs/ page the section moved to.
    expect(lensDocUrl("cli", "0.16.0")).toBe(`${blob}/v0.16.0/docs/usage.md#cli`);
    expect(lensDocUrl("features", "0.16.0")).toBe(`${blob}/v0.16.0/docs/backends.md`);
    expect(lensDocUrl("refine", "0.17.2")).toBe(`${blob}/v0.17.2/docs/refinement.md`);
    expect(lensDocUrl("xmp", "0.16.1.dev4+gabc1234")).toBe(`${blob}/abc1234/docs/immich.md`);
    expect(lensDocUrl("refine", "")).toBe(`${blob}/dev/docs/refinement.md`);
    // A section that stayed in the README keeps its anchor.
    expect(lensDocUrl("assembly", "0.16.0")).toBe(`${blob}/v0.16.0/README.md#what-the-assembly-pipeline-does`);
  });
});

// ADR-0016: the handbook publishes lens's docs at `dev`; help links stay at the baked version.
describe("lens docs stay version-matched", () => {
  it.each(["data", "data-tape"])("%s: every help link is pinned to the baked lens version, never the handbook", (dir) => {
    const version = load(dir).lens_version;
    for (const section of Object.keys(LENS_SECTIONS) as LensSection[]) {
      const url = lensDocUrl(section, version);
      expect(url).toContain(`/blob/${lensSource(version).ref}/`);
      expect(url.startsWith(LENS_HANDBOOK)).toBe(false);
    }
  });
});

describe("captioned by, from recorded data", () => {
  it("fixture: lens version and backend, no refine", () => {
    const index = load("data");
    const by = captionedBy(index.photos[0].caption, index.lens_version);
    expect(by).toMatchObject({ lensVersion: index.lens_version, backend: "hybrid", refineModel: null });
    expect(refineSummary(by)).toBeNull();
    expect(lensSource(index.lens_version).release).toBe(true);
  });

  it("tape: the models and refine model lens recorded", () => {
    const index = load("data-tape");
    const by = captionedBy(index.photos[0].caption, index.lens_version);
    expect(by).toMatchObject({ lensVersion: index.lens_version, backend: "hybrid", refineModel: "qwen3:8b" });
    expect(refineSummary(by)).toBe("refined by qwen3:8b");
    expect(stagesSummary(by)).toBe(
      'tags by xinyu1205/recognize-anything-plus-model (ram), prose by qwen3-vl:8b-instruct (openai-compat) with the "straightforward" prompt preset',
    );
  });

  it("says when a rewrite was rejected or skipped", () => {
    const base = { final_caption: "", caption_variants: {}, selected_category: "identity", raw_tags: "", raw_prose: "" };
    expect(refineSummary(captionedBy({ ...base, backend_name: "x", refine: { model: "m" } }, "1.0.0"))).toBe(
      "m's rewrite was not kept",
    );
    expect(refineSummary(captionedBy({ ...base, backend_name: "x", refine: { skipped: "no server" } }, "1.0.0"))).toBe(
      "LLM rewrite skipped (no server)",
    );
  });
});

describe("stagesSummary", () => {
  const base = { final_caption: "", caption_variants: {}, selected_category: "identity", raw_tags: "", raw_prose: "", backend_name: "hybrid" };

  it("names each stage's model and the prompt preset lens recorded", () => {
    const by = captionedBy(
      {
        ...base,
        backends: { tag: "ram", tag_model: "ram-plus", prose: "openai-compat", prose_model: "qwen3-vl:8b-instruct", prompt_preset: "straightforward" },
      },
      "0.17.0",
    );
    expect(stagesSummary(by)).toBe(
      'tags by ram-plus (ram), prose by qwen3-vl:8b-instruct (openai-compat) with the "straightforward" prompt preset',
    );
  });

  it("falls back to the stage name, calls literal prompt text custom, and is null for an older lens", () => {
    expect(stagesSummary(captionedBy({ ...base, backends: { prose: "openai-compat", prompt_preset: "custom" } }, "0.17.0"))).toBe(
      "prose by openai-compat with a custom prompt",
    );
    expect(stagesSummary(captionedBy(base, "0.16.0"))).toBeNull();
  });

  it("fixture: the stages the synthetic bake records", () => {
    const index = load("data");
    const hybrid = index.photos.find((p) => p.caption.backend_name === "hybrid");
    expect(hybrid && stagesSummary(captionedBy(hybrid.caption, index.lens_version))).toBe("tags by wd14, prose by florence2");
  });
});

describe("captionSettings", () => {
  it("names a preset and lens's default when they differ", () => {
    expect(
      captionSettings({
        tag_model: "RAM++",
        prose_model: "qwen3-vl:2b-instruct",
        prose_prompt: "straightforward",
        prose_prompt_default: "detailed",
        refine_model: "qwen3:4b-instruct",
      }),
    ).toBe(
      `Tags by RAM++. Prose by qwen3-vl:2b-instruct with lens's "straightforward" prompt preset (lens's default is "detailed"). Checked rewrite by qwen3:4b-instruct.`,
    );
  });

  it("calls literal prompt text custom, and says nothing without params", () => {
    expect(captionSettings({ prose_prompt: "Describe the photo plainly." })).toBe(
      "Prose by the prose model with a custom prompt.",
    );
    expect(captionSettings(undefined)).toBeNull();
    expect(captionSettings({})).toBeNull();
  });

  it("reads the tape's recorded settings", () => {
    const tape = load("data-tape");
    expect(captionSettings(tape.caption_params)).toContain(`"${tape.caption_params?.prose_prompt}" prompt preset`);
  });
});
