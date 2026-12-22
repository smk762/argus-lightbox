// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import ts from "typescript";
import { afterEach, describe, expect, it } from "vitest";

// @antithesishq/bombadil ships types only (no runtime entry point), so load the spec
// with a minimal extract/always stub that evaluates against jsdom's document and window.
function loadSpec() {
  const source = readFileSync(resolve(__dirname, "../../bombadil/spec.ts"), "utf8");
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  });
  const mod = { exports: {} as Record<string, unknown> };
  const stub = {
    extract: (fn: (state: { document: Document; window: Window }) => unknown) => ({
      get current() {
        return fn({ document, window });
      },
    }),
    always: (fn: () => boolean) => fn,
  };
  const fn = new Function("require", "module", "exports", outputText);
  fn((id: string) => {
    if (id === "@antithesishq/bombadil" || id === "@antithesishq/bombadil/browser") return stub;
    if (id.startsWith("@antithesishq/bombadil/")) return {};
    throw new Error(`unexpected import in bombadil/spec.ts: ${id}`);
  }, mod, mod.exports);
  return mod.exports as { metadataShowsNoLocation: () => boolean };
}

const { metadataShowsNoLocation } = loadSpec();

afterEach(() => {
  document.body.innerHTML = "";
});

describe("metadataShowsNoLocation", () => {
  it("ignores the Camera section heading hint when no location is shown", () => {
    document.body.innerHTML = `
      <div id="panel-metadata">
        <section>
          <h3>Camera <span>GPS is never published</span></h3>
          <dl><dt>Camera</dt><dd>Canon EOS R6</dd></dl>
        </section>
        <section>
          <h3>Provenance</h3>
          <dl><dt>Title</dt><dd>Sunset over water</dd></dl>
        </section>
      </div>
    `;
    expect(metadataShowsNoLocation()).toBe(true);
  });

  it("fails when GPS text appears in a later section value", () => {
    document.body.innerHTML = `
      <div id="panel-metadata">
        <section>
          <h3>Camera</h3>
          <dl><dt>Camera</dt><dd>Canon EOS R6</dd></dl>
        </section>
        <section>
          <h3>Provenance</h3>
          <dl><dt>Notes</dt><dd>GPS recorded</dd></dl>
        </section>
      </div>
    `;
    expect(metadataShowsNoLocation()).toBe(false);
  });

  it("fails when bare coordinates appear without a GPS keyword", () => {
    document.body.innerHTML = `
      <div id="panel-metadata">
        <section>
          <h3>Camera</h3>
          <dl><dt>Camera</dt><dd>Canon EOS R6</dd></dl>
        </section>
        <section>
          <h3>Provenance</h3>
          <dl><dt>Location</dt><dd>51.5074, -0.1278</dd></dl>
        </section>
      </div>
    `;
    expect(metadataShowsNoLocation()).toBe(false);

    document.body.innerHTML = `
      <div id="panel-metadata">
        <section>
          <h3>Camera</h3>
          <dl><dt>Camera</dt><dd>Canon EOS R6</dd></dl>
        </section>
        <section>
          <h3>Provenance</h3>
          <dl><dt>Notes</dt><dd>51° 30' N</dd></dl>
        </section>
      </div>
    `;
    expect(metadataShowsNoLocation()).toBe(false);
  });
});
