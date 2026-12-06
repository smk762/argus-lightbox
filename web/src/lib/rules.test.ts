// Must-nevers from INVARIANTS.md that are about code shape: colours come from tokens, no text is smaller than
// 12 px, and the explain view never reads CaptionResult.removed_phrases.
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = new URL("..", import.meta.url).pathname;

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

// An arbitrary Tailwind text size (`text-[11px]`, `text-[.6rem]`) or a named size below the 12 px caption.
const SMALL_TW = /\btext-\[\.?\d|\btext-(?:2xs|3xs)\b/;

// Every CSS font size in px, rem or em (an em counted against the 16 px root), from `font-size`, a `--text-*`
// token, or the size in a `font` shorthand (the first length there: `font: 700 10px/1.2 sans-serif`).
function cssFontSizes(text: string): { where: string; px: number }[] {
  const decl = /(?:--text-[a-z0-9-]+|font-size)\s*:\s*([\d.]+)(px|r?em)\b|\bfont\s*:[^;}]*?(?<![\w.-])([\d.]+)(px|r?em)\b/g;
  return [...text.matchAll(decl)].map((m) => ({
    where: m[0].trim(),
    px: Number(m[1] ?? m[3]) * ((m[2] ?? m[4]) === "px" ? 1 : 16),
  }));
}

describe("token classes only", () => {
  it("has sources to check", () => {
    expect(code.length).toBeGreaterThan(10);
    expect(css.map((f) => f.path)).toContain("app/globals.css");
  });

  it("uses no raw colours in components or lib code", () => {
    // A quoted or bracketed hex (`"#336699"`, `bg-[#336699]`), or a colour function.
    const raw = /["'`[(]#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch)\(/;
    expect(code.filter((f) => raw.test(f.text)).map((f) => f.path)).toEqual([]);
  });

  it("sets no arbitrary text size, and no Tailwind size below the 12 px caption", () => {
    for (const bad of ["text-[11px]", "text-[.6rem]", "text-[0.7em]", "text-2xs"]) expect(SMALL_TW.test(bad), bad).toBe(true);
    for (const ok of ["text-caption", "text-[--x]", "text-[color:var(--x)]"]) expect(SMALL_TW.test(ok), ok).toBe(false);
    expect(code.filter((f) => SMALL_TW.test(f.text)).map((f) => f.path)).toEqual([]);
  });

  it("keeps raw hex in CSS to the --dh-accent / --dh-on-accent override", () => {
    const stray = css.flatMap((f) =>
      stripComments(f.text)
        .split("\n")
        .filter((line) => /#[0-9a-fA-F]{3,8}\b/.test(line) && !/^\s*--dh-(?:on-)?accent:/.test(line))
        .map((line) => `${f.path}: ${line.trim()}`),
    );
    expect(stray).toEqual([]);
  });

  it("declares no font size below 12 px in CSS", () => {
    const tooSmall = (text: string) => cssFontSizes(text).filter((s) => s.px < 12).map((s) => s.where);
    expect(tooSmall("a { font-size: .7em } b { font: 700 10px/1.2 sans-serif } c { --text-x: 0.6rem }")).toHaveLength(3);
    expect(tooSmall("a { font-size: 12px; font: 700 0.875rem/1.2 sans-serif; font-weight: 600 }")).toEqual([]);
    const sizes = css.flatMap((f) => cssFontSizes(stripComments(f.text)).map((s) => ({ ...s, where: `${f.path}: ${s.where}` })));
    expect(sizes.length).toBeGreaterThan(0);
    expect(sizes.filter((s) => s.px < 12).map((s) => s.where)).toEqual([]);
  });
});

describe("explain view", () => {
  it("never reads CaptionResult.removed_phrases, which over-reports for a single variant", () => {
    const uncommented = (text: string) => stripComments(text).replace(/^\s*\/\/.*$/gm, "");
    // The identifier, a quoted key (`r["removed_phrases"]`) or a camelCase alias (`removedPhrases`).
    const read = /removed_?phrases/i;
    for (const bad of ["r.removed_phrases", 'r["removed_phrases"]', "r['removed_phrases']", "r.removedPhrases"]) {
      expect(read.test(bad), bad).toBe(true);
    }
    expect(code.filter((f) => read.test(uncommented(f.text))).map((f) => f.path)).toEqual([]);
  });
});
