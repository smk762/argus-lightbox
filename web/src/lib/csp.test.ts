// The post-build CSP step (scripts/csp.mjs). Browser behaviour is checked by hand;
// this pins what goes into the policy and where it lands in the page.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { dataOrigin, headers, inlineScriptHashes, inlineStyle, policy, trustedTypesPolicy, withCsp } from "../../scripts/csp.mjs";

const sha = (s: string) => `'sha256-${createHash("sha256").update(s).digest("base64")}'`;
const page =
  '<!DOCTYPE html><html><head><meta charSet="utf-8"/><script src="/_next/a.js" async=""></script></head>' +
  "<body><script>self.__next_f=[]</script><script></script></body></html>";

describe("csp post-build", () => {
  it("hashes inline scripts only", () => {
    expect(inlineScriptHashes(page)).toEqual([sha("self.__next_f=[]")]);
  });

  it("puts the policy right after <meta charset>, then the Trusted Types policy, ahead of every script", () => {
    const html = withCsp(page);
    const meta = html.indexOf('http-equiv="Content-Security-Policy"');
    expect(meta).toBeGreaterThan(html.indexOf("charSet"));
    expect(meta).toBeLessThan(html.indexOf("<script"));
    expect(html.indexOf(`<script>${trustedTypesPolicy()}</script>`)).toBe(html.indexOf("<script"));
    expect(html).toContain(sha("self.__next_f=[]"));
    expect(html).toContain(sha(trustedTypesPolicy()));
    expect(html).toContain("require-trusted-types-for 'script'; trusted-types default");
    expect(() => withCsp(html)).toThrow();
  });

  it("lets the default Trusted Types policy pass only same-origin Next chunk URLs", () => {
    const run = (basePath: string) => {
      let rules: { createScriptURL: (s: string) => string | null } | undefined;
      const trustedTypes = { createPolicy: (name: string, r: typeof rules) => ((rules = r), expect(name).toBe("default")) };
      new Function("self", "trustedTypes", "location", trustedTypesPolicy(basePath))(
        { trustedTypes },
        trustedTypes,
        { href: "https://demo.example/x/", origin: "https://demo.example" },
      );
      return rules!.createScriptURL;
    };
    const root = run("");
    // Unchanged, not absolutised: Turbopack matches loaded chunks by their src attribute.
    expect(root("/_next/static/chunks/0y9r-r-~jfsk5.js")).toBe("/_next/static/chunks/0y9r-r-~jfsk5.js");
    expect(root("https://demo.example/_next/static/chunks/a.js")).toBe("https://demo.example/_next/static/chunks/a.js");
    expect(root("https://evil.example/_next/static/chunks/a.js")).toBeNull();
    expect(root("/_next/static/../../evil.js")).toBeNull();
    expect(root("/_next/static/chunks/a.css")).toBeNull();
    expect(root("data:text/javascript,alert(1)")).toBeNull();
    const sub = run("/gallery/");
    expect(sub("/gallery/_next/static/chunks/a.js")).toBe("/gallery/_next/static/chunks/a.js");
    expect(sub("/_next/static/chunks/a.js")).toBeNull();
  });

  it("caches Next's hashed assets for good, under the base path", () => {
    expect(headers()).toContain("/_next/static/*\n  Cache-Control: public, max-age=31536000, immutable");
    expect(headers("/gallery")).toContain("/gallery/_next/static/*\n");
    expect(headers()).toContain("frame-ancestors 'none'");
    expect(headers()).toContain("Strict-Transport-Security: max-age=31536000");
  });

  it("allows a cross-origin data URL for fetches and images only", () => {
    expect(dataOrigin("https://data.example.com/lightbox/")).toBe("https://data.example.com");
    expect(dataOrigin("/data")).toBe("");
    // Protocol-relative: the bare host (with any port), which takes the page's scheme like the URL does.
    expect(dataOrigin("//data.example.com/lightbox/")).toBe("data.example.com");
    expect(dataOrigin("//data.example.com:8443/data")).toBe("data.example.com:8443");
    expect(dataOrigin("//")).toBe("");
    const p = policy([], "https://data.example.com");
    expect(p).toContain("connect-src 'self' https://data.example.com");
    expect(p).toContain("img-src 'self' https://data.example.com");
    expect(p).toMatch(/script-src 'self' https:\/\/static\.cloudflareinsights\.com;/);
    expect(p).toContain("object-src 'none'");
  });

  it("refuses a page with an inline style the policy would block", () => {
    expect(inlineStyle(page)).toBeNull();
    expect(inlineStyle('<p>x</p><script>self.__next_f.push(["<div style=1>"])</script>')).toBeNull();
    expect(inlineStyle('<head></head><body><div class="a" style="color:red"></div></body>')).toContain("style=");
    expect(inlineStyle("<head><style>a{}</style></head>")).toBe("<style>");
    expect(() => withCsp('<html><head></head><body><p style="x"></p></body></html>')).toThrow(/style-src/);
  });
});

describe("post-build entry point", () => {
  const script = fileURLToPath(new URL("../../scripts/csp.mjs", import.meta.url));

  it("runs the CSP pass through a symlinked path with a space and a # in it", () => {
    const dir = mkdtempSync(join(tmpdir(), "lightbox csp #"));
    try {
      const link = join(dir, "csp.mjs");
      symlinkSync(script, link);
      const out = join(dir, "out");
      mkdirSync(out);
      writeFileSync(join(out, "index.html"), page);
      const run = spawnSync(process.execPath, [link, out], { encoding: "utf8", env: { ...process.env, NEXT_PUBLIC_DATA_URL: "" } });
      expect(run.status).toBe(0);
      expect(run.stdout).toContain("csp: 1 page(s)");
      expect(readFileSync(join(out, "index.html"), "utf8")).toContain('http-equiv="Content-Security-Policy"');
      expect(existsSync(join(out, "_headers"))).toBe(true);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });

  it("is false when the script is imported rather than run", async () => {
    const { isEntryPoint } = await import("../../scripts/entry.mjs");
    expect(isEntryPoint(new URL("../../scripts/csp.mjs", import.meta.url).href, undefined)).toBe(false);
    expect(isEntryPoint(new URL("../../scripts/csp.mjs", import.meta.url).href, "/no/such/file.mjs")).toBe(false);
  });
});
