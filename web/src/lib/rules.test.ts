// Must-nevers from INVARIANTS.md that are about code shape: colours come from tokens, no text is smaller than
// 12 px, and the explain view never reads CaptionResult.removed_phrases.
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = new URL("..", import.meta.url).pathname;
const VENDOR = new URL("../../vendor/dh/", import.meta.url).pathname;

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.(tsx?|css)$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) ? [path] : [];
  });
}

const files = sources(SRC).map((path) => ({ path: path.slice(SRC.length), text: readFileSync(path, "utf-8") }));
const code = files.filter((f) => !f.path.endsWith(".css"));
const css = files.filter((f) => f.path.endsWith(".css"));
const stripComments = (text: string) => text.replace(/\/\*[\s\S]*?\*\//g, "");
const uncommented = (text: string) => stripComments(text).replace(/^\s*\/\/.*$/gm, "");

// An arbitrary Tailwind text size (`text-[11px]`, `text-[.6rem]`) or a named size below the 12 px caption.
const SMALL_TW = /\btext-\[\.?\d|\btext-(?:2xs|3xs)\b/;

// Every definition of every custom property in this app's CSS and the vendored tokens it imports, to resolve var().
const vendorCss = readdirSync(VENDOR)
  .filter((name) => name.endsWith(".css"))
  .map((name) => readFileSync(join(VENDOR, name), "utf-8"));
function customProperties(texts: string[]): Map<string, string[]> {
  const props = new Map<string, string[]>();
  for (const text of texts) {
    for (const m of stripComments(text).matchAll(/(--[\w-]+)\s*:\s*([^;}]+)/g)) {
      props.set(m[1], [...(props.get(m[1]) ?? []), m[2].trim()]);
    }
  }
  return props;
}

// Split a function's arguments at its top-level commas.
function args(inner: string): string[] {
  const out = [""];
  let depth = 0;
  for (const ch of inner) {
    if (ch === "," && depth === 0) out.push("");
    else {
      depth += ch === "(" ? 1 : ch === ")" ? -1 : 0;
      out[out.length - 1] += ch;
    }
  }
  return out.map((a) => a.trim());
}

// The smallest size a font-size value can render at, in px (an em counted against the 16 px root). A var() takes
// its smallest definition, a clamp() its floor, a calc()/min()/max() its smallest length. null means the test can't
// tell (a %, a viewport unit, a keyword like `smaller`, an unknown var), which counts as a failure; `inherit` and
// the other global keywords set no size and give Infinity.
function smallestPx(value: string, props: Map<string, string[]>, seen: string[] = []): number | null {
  let v = value.replace(/\s*!important\s*$/, "").trim();
  if (/^(?:inherit|initial|unset|revert|revert-layer)$/.test(v)) return Infinity;
  // clamp(floor, preferred, ceiling) never renders below its floor.
  for (let m; (m = /\bclamp\(((?:[^()]|\([^()]*\))*)\)/.exec(v)); ) v = v.replace(m[0], args(m[1])[0] ?? "");
  const found: number[] = [];
  let bad = false;
  v = v.replace(/var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*))?\)/g, (_, name: string, fallback?: string) => {
    const defs = seen.includes(name) ? [] : (props.get(name) ?? (fallback ? [fallback] : []));
    const px = defs.map((d) => smallestPx(d, props, [...seen, name]));
    if (px.length === 0 || px.some((p) => p === null)) bad = true;
    else found.push(Math.min(...(px as number[])));
    return " ";
  });
  v = v.replace(/(?<![\w.-])(\d*\.?\d+)(px|r?em)\b/g, (_, n: string, unit: string) => {
    found.push(Number(n) * (unit === "px" ? 1 : 16));
    return " ";
  });
  let depth = 0;
  for (const ch of v) {
    if (ch === "(") depth += 1;
    else if (ch === ")") depth -= 1;
    if (depth < 0) return null;
  }
  // Only pure addition or min()/max() over known lengths stays bounded below by Math.min(...found).
  // Subtraction, multiplication, division, or unitless factors can shrink a length below 12 px.
  if (bad || depth !== 0 || v.replace(/\b(?:calc|min|max)\b|[()+,\s]/g, "") !== "" || found.length === 0) return null;
  return Math.min(...found);
}

// Every CSS font size: `font-size`, a `--text-*` token (not its `--text-*--line-height` companions), and the size in
// a `font` shorthand (the first length or function there: `font: 700 10px/1.2 sans-serif`).
function cssFontSizes(text: string, props: Map<string, string[]>): { where: string; px: number | null }[] {
  const decl = /(?:--text-[a-z0-9]+(?:-[a-z0-9]+)*|font-size)\s*:\s*([^;}]+)/g;
  const sizes = [...text.matchAll(decl)].map((m) => ({ where: m[0].trim(), px: smallestPx(m[1], props) }));
  const shorthand = /\bfont\s*:\s*([^;}]+)/g;
  const size = /(?<![\w.-])(?:\d*\.?\d+[a-z%]+|(?:var|calc|clamp|min|max)\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))/;
  for (const m of text.matchAll(shorthand)) {
    const token = size.exec(m[1])?.[0];
    if (token) sizes.push({ where: m[0].trim(), px: smallestPx(token, props) });
  }
  return sizes;
}

describe("token classes only", () => {
  it("has sources to check", () => {
    expect(code.length).toBeGreaterThan(10);
    expect(css.map((f) => f.path)).toContain("app/globals.css");
  });

  it("uses no raw colours in components or lib code", () => {
    // A quoted or bracketed hex (`"#336699"`, `bg-[#336699]`), a colour function, a quoted named colour
    // (`color: "red"`), or a Tailwind palette class (`text-white`, `bg-red-500/50`) instead of a token class.
    const named = "red|blue|green|black|white|gray|grey|silver|maroon|purple|fuchsia|lime|olive|yellow|navy|teal|aqua|orange|pink|transparent";
    const palette =
      "slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|black|white";
    const raw = new RegExp(
      [
        "[\"'`[(]#[0-9a-fA-F]{3,8}\\b",
        "\\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix)\\(",
        `["'\`](?:${named})["'\`]`,
        `\\b(?:bg|text|border|ring|fill|stroke|from|via|to|outline|decoration|shadow|accent|caret|divide|placeholder)-(?:${palette})(?:-\\d{2,3})?(?![\\w-])`,
      ].join("|"),
    );
    for (const bad of ['"#336699"', "bg-[#336699]", "rgb(0 0 0)", "color-mix(in srgb, x, y)", "hwb(0 0% 0%)", "lch(50% 0 0)",
      "color(display-p3 1 0 0)", 'color: "red"', "{ fill: 'transparent' }", "text-white", "bg-red-500/50"]) {
      expect(raw.test(bad), bad).toBe(true);
    }
    for (const ok of ["text-on-accent", "bg-base-800", "text-text-secondary", "pickColor(x)", '"red dress"', "text-whitespace"]) {
      expect(raw.test(ok), ok).toBe(false);
    }
    expect(code.filter((f) => raw.test(uncommented(f.text))).map((f) => f.path)).toEqual([]);
  });

  it("sets no arbitrary text size, and no Tailwind size below the 12 px caption", () => {
    for (const bad of ["text-[11px]", "text-[.6rem]", "text-[0.7em]", "text-2xs"]) expect(SMALL_TW.test(bad), bad).toBe(true);
    for (const ok of ["text-caption", "text-[--x]", "text-[color:var(--x)]"]) expect(SMALL_TW.test(ok), ok).toBe(false);
    expect(code.filter((f) => SMALL_TW.test(f.text)).map((f) => f.path)).toEqual([]);
  });

  it("keeps raw hex in CSS to the --dh-accent / --dh-on-accent override", () => {
    // Only the override declaration itself is exempt, not the rest of its line.
    const strayHex = (line: string) =>
      /#[0-9a-fA-F]{3,8}\b/.test(line.replace(/--dh-(?:on-)?accent\s*:\s*#[0-9a-fA-F]{3,8}\b\s*;?/g, ""));
    expect(strayHex("  --dh-accent: #336699;")).toBe(false);
    expect(strayHex("  --dh-accent: #336699; background: #000;")).toBe(true);
    expect(strayHex("  --dh-on-accent: #fff; --other: #000")).toBe(true);
    const stray = css.flatMap((f) =>
      stripComments(f.text)
        .split("\n")
        .filter(strayHex)
        .map((line) => `${f.path}: ${line.trim()}`),
    );
    expect(stray).toEqual([]);
  });

  it("declares no font size below 12 px in CSS, and none it can't size", () => {
    const props = customProperties([...css.map((f) => f.text), ...vendorCss]);
    const tooSmall = (text: string, extra = new Map<string, string[]>()) =>
      cssFontSizes(text, new Map([...props, ...extra]))
        .filter((s) => s.px === null || s.px < 12)
        .map((s) => s.where);
    expect(tooSmall("a { font-size: .7em } b { font: 700 10px/1.2 sans-serif } c { --text-x: 0.6rem }")).toHaveLength(3);
    expect(
      tooSmall(
        "a { font-size: clamp(9px, 1vw, 14px) } b { font-size: calc(0.5rem + 1px) } c { font-size: var(--tiny) } " +
          "d { font-size: 75% } e { font-size: smaller } f { font: 700 var(--tiny)/1.2 sans-serif } g { font-size: var(--nope) }",
        new Map([["--tiny", ["10px"]]]),
      ),
    ).toHaveLength(7);
    expect(
      tooSmall(
        "a { font-size: calc(1rem * 0.5) } b { font-size: calc(24px / 3) } " +
          "c { font-size: calc(var(--dh-text-sm) * 0.7) } d { font-size: calc(24px - 16px) } " +
          "e { font: 700 calc(24px / 3)/1.2 sans-serif }",
      ),
    ).toHaveLength(5);
    expect(
      tooSmall(
        "a { font-size: 12px; font: 700 0.875rem/1.2 sans-serif; font-weight: 600 } b { font-size: inherit } " +
          "c { font-size: clamp(0.75rem, 2vw, 1rem) } d { font-size: var(--dh-text-2xs) } e { --text-x--line-height: 1.2 }",
      ),
    ).toEqual([]);
    const sizes = css.flatMap((f) =>
      cssFontSizes(stripComments(f.text), props).map((s) => ({ ...s, where: `${f.path}: ${s.where}` })),
    );
    expect(sizes.length).toBeGreaterThan(0);
    expect(sizes.filter((s) => s.px === null || s.px < 12).map((s) => s.where)).toEqual([]);
  });
});

describe("explain view", () => {
  it("never reads CaptionResult.removed_phrases, which over-reports for a single variant", () => {
    // The identifier, a quoted key (`r["removed_phrases"]`) or a camelCase alias (`removedPhrases`).
    const read = /removed_?phrases/i;
    for (const bad of ["r.removed_phrases", 'r["removed_phrases"]', "r['removed_phrases']", "r.removedPhrases"]) {
      expect(read.test(bad), bad).toBe(true);
    }
    expect(code.filter((f) => read.test(uncommented(f.text))).map((f) => f.path)).toEqual([]);
  });
});
