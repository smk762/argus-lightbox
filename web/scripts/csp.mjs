// Post-build: give every exported page a strict, hash-based Content-Security-Policy.
//
// `next build` (output: "export") emits Next's bootstrap as inline <script>s and
// there is no server to mint nonces, so each page gets a <meta http-equiv> CSP
// listing the sha256 of exactly the inline scripts it shipped with. Hashing at
// build time is safe here because the HTML contains no user content: the only
// data in it is the committed bake (a prerendered build's first page of captions),
// fixed at build time and escaped by React. Directives a <meta> CSP can't carry (frame-ancestors) go in out/_headers,
// which Cloudflare Pages and Netlify read; other hosts should send the same.
//
// Trusted Types: Turbopack's chunk loader (and React's script preinit) assign
// plain strings to script.src, which `require-trusted-types-for 'script'` blocks;
// a <Link> prefetch on the 404 page hit it. Next only ships a policy for webpack
// builds, so each page gets a `default` policy, inline and first in <head>, that
// accepts same-origin `${basePath}/_next/static/**.js` script URLs and rejects
// everything else. It has no createHTML or createScript, so HTML and script sinks
// stay blocked, and `trusted-types default` allows no other policy name.
//
//   node scripts/csp.mjs [outDir]   (run by `npm run build`)
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { isEntryPoint } from "./entry.mjs";

const INLINE_SCRIPT = /<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi;

/** @param {string} html @returns {string[]} CSP hash sources for each non-empty inline script. */
export function inlineScriptHashes(html) {
  const hashes = new Set();
  for (const [, body] of html.matchAll(INLINE_SCRIPT)) {
    if (body) hashes.add(`'sha256-${createHash("sha256").update(body, "utf8").digest("base64")}'`);
  }
  return [...hashes];
}

/**
 * The source to allow for the baked data, or "" for same-origin. A protocol-relative URL (`//host/data`) gives
 * the bare host, a CSP host-source with no scheme, which matches the page's own scheme just as the URL does.
 * @param {string | undefined} url @returns {string}
 */
export function dataOrigin(url) {
  if (url?.startsWith("//")) return URL.canParse(url, "https://x.invalid") ? new URL(url, "https://x.invalid").host : "";
  if (!url || !/^https?:\/\//i.test(url)) return "";
  return new URL(url).origin;
}

/**
 * @param {string} basePath NEXT_PUBLIC_BASE_PATH ("" at the root)
 * @returns {string} The inline script that registers the `default` Trusted Types policy. It returns
 *   an accepted URL unchanged: Turbopack finds its chunk scripts by their exact src attribute.
 */
export function trustedTypesPolicy(basePath = "") {
  const prefix = JSON.stringify(`${basePath.replace(/\/+$/, "")}/_next/static/`);
  return (
    `if(self.trustedTypes)trustedTypes.createPolicy("default",{createScriptURL(s){` +
    `const u=new URL(s,location.href);` +
    `return u.origin===location.origin&&u.pathname.startsWith(${prefix})&&u.pathname.endsWith(".js")?s:null}})`
  );
}

// Cloudflare Web Analytics is on for the zone: Cloudflare adds its beacon tag at the edge, and the
// tag loads this one script. It reports to this site's own /cdn-cgi/rum, so connect-src is unchanged.
const BEACON = "https://static.cloudflareinsights.com";

/** @param {string[]} hashes @param {string} data extra origin for index.json and renditions ("" = same origin) */
export function policy(hashes, data = "") {
  const self = data ? `'self' ${data}` : "'self'";
  return [
    "default-src 'self'",
    `script-src 'self' ${BEACON} ${hashes.join(" ")}`.trim(),
    "style-src 'self'",
    `img-src ${self}`,
    `connect-src ${self}`,
    "font-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
    "require-trusted-types-for 'script'",
    "trusted-types default",
  ].join("; ");
}

/**
 * @param {string} html @param {string} data @param {string} basePath
 * @returns {string} html with the CSP <meta>, then the Trusted Types policy script, ahead of any
 *   other script: right after <meta charset> (which has to stay within the first 1024 bytes),
 *   else first in <head>.
 */
export function withCsp(html, data = "", basePath = "") {
  if (html.includes('http-equiv="Content-Security-Policy"')) throw new Error("page already has a CSP <meta>");
  const inline = inlineStyle(html);
  if (inline) throw new Error(`style-src 'self' would block ${inline}: style it with a class in globals.css`);
  const anchor = /<meta charset=[^>]*>/i.exec(html) ?? /<head[^>]*>/i.exec(html);
  if (!anchor) throw new Error("no <head> to put the CSP in");
  const end = anchor.index + anchor[0].length;
  const tt = `<script>${trustedTypesPolicy(basePath)}</script>`;
  const meta = `<meta http-equiv="Content-Security-Policy" content="${policy(inlineScriptHashes(tt + html), data)}"/>`;
  return html.slice(0, end) + meta + tt + html.slice(end);
}

/**
 * @param {string} html @returns {string | null} the first inline style the policy would block (a `style`
 *   attribute or a `<style>` element outside scripts), or null. Per-photo colours are set through the
 *   CSSOM after hydration, which the policy allows, so they never reach the HTML.
 */
export function inlineStyle(html) {
  const markup = html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "");
  const found = /<style[\s>]/i.exec(markup) ?? /<[a-z][^>]*\sstyle\s*=/i.exec(markup);
  return found ? found[0].slice(0, 60) : null;
}

// Response headers for hosts that read a _headers file. frame-ancestors only works as a header.
// Next's /_next/static/ files are content-hashed, so they can be cached for good.
/** @param {string} basePath @returns {string} the _headers file */
export const headers = (basePath = "") => `/*
  Content-Security-Policy: frame-ancestors 'none'
  X-Frame-Options: DENY
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  Permissions-Policy: camera=(), geolocation=(), microphone=()
  Cross-Origin-Opener-Policy: same-origin-allow-popups
  Strict-Transport-Security: max-age=31536000

${basePath.replace(/\/+$/, "")}/_next/static/*
  Cache-Control: public, max-age=31536000, immutable
`;

function htmlFiles(dir) {
  return readdirSync(dir, { withFileTypes: true, recursive: true })
    .filter((e) => e.isFile() && e.name.endsWith(".html"))
    .map((e) => join(e.parentPath, e.name));
}

if (isEntryPoint(import.meta.url)) {
  const out = process.argv[2] ?? "out";
  const data = dataOrigin(process.env.NEXT_PUBLIC_DATA_URL);
  const basePath = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
  const files = htmlFiles(out);
  for (const file of files) writeFileSync(file, withCsp(readFileSync(file, "utf8"), data, basePath));
  writeFileSync(join(out, "_headers"), headers(basePath));
  console.log(`csp: ${files.length} page(s)${data ? `, data from ${data}` : ""}`);
}
