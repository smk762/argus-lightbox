// Bombadil specification for the hosted demo build (the committed tape bake, prerendered, read-only).
// argus-ci's bombadil.yml runs it in CI (job `bombadil`): a browser is driven around out/ at random
// and every property below is checked in each state. To run it locally, `make bombadil`.
//
// Only point this at the static demo: random clicks press any button a live gallery offers.
import { always } from "@antithesishq/bombadil";
import { extract } from "@antithesishq/bombadil/browser";

export {
  noConsoleErrors, // includes Content-Security-Policy violation reports
  noHttpErrorCodes,
  noUncaughtExceptions,
  noUnhandledPromiseRejections,
} from "@antithesishq/bombadil/browser/defaults/properties";
export { defaultActions } from "@antithesishq/bombadil/browser/defaults";

// The grid's page size (src/lib/urlState.ts). Extractors run in the page, so nothing is imported.
const PAGE = 48;

const grid = extract((state) => {
  const status = state.document.querySelector('#gallery [role="status"]')?.textContent ?? "";
  const match = status.match(/^(\d+) of (\d+) photos$/);
  if (!match) return null; // the gallery is still loading, or this is another page
  const pager = state.document.querySelector('nav[aria-label="Photo pages"]')?.textContent ?? "";
  const range = pager.match(/(\d+)–(\d+) of/);
  return {
    matching: Number(match[1]),
    total: Number(match[2]),
    cards: state.document.querySelectorAll("#gallery-grid > ul > li").length,
    onPage: range ? Number(range[2]) - Number(range[1]) + 1 : null,
  };
});

export const countsAgreeWithTheGrid = always(() => {
  const g = grid.current;
  if (!g) return true;
  return g.matching <= g.total && g.cards === (g.matching > PAGE ? g.onPage : g.matching);
});

const facets = extract((state) => {
  const doc = state.document;
  const status = doc.querySelector('#gallery [role="status"]')?.textContent ?? "";
  if (!/ photos$/.test(status)) return null;
  // Prerendered HTML shows the unfiltered first page until the gallery hydrates and reads the URL (a reload
  // of a filtered view can be sampled in between).
  if (!doc.querySelector("#gallery[data-url-read]")) return null;
  const wanted = [...new Set(new URLSearchParams(state.window.location.search).getAll("f"))];
  const checked: string[] = [];
  for (const box of doc.querySelectorAll<HTMLInputElement>("#facet-sidebar details input:checked")) {
    const group = box.closest("details")?.getAttribute("data-group") ?? "";
    checked.push(`${group}:${box.parentElement?.querySelector("span")?.textContent ?? ""}`);
  }
  return {
    wanted: wanted.sort(),
    checked: checked.sort(),
    chips: doc.querySelectorAll('button[aria-label^="Remove filter "]').length,
  };
});

export const selectedFiltersMatchTheUrl = always(() => {
  const f = facets.current;
  if (!f) return true;
  return f.chips === f.wanted.length && JSON.stringify(f.checked) === JSON.stringify(f.wanted);
});

const tabs = extract((state) => {
  const dialog = state.document.querySelector("dialog[open]");
  if (!dialog) return null;
  const selected = [...dialog.querySelectorAll('[role="tab"][aria-selected="true"]')];
  const panels = [...dialog.querySelectorAll('[role="tabpanel"]')];
  return {
    selected: selected.length,
    panels: panels.length,
    controls: selected[0]?.getAttribute("aria-controls") ?? "",
    panel: panels[0]?.id ?? "",
  };
});

export const oneTabShowsItsOwnPanel = always(() => {
  const t = tabs.current;
  return !t || (t.selected === 1 && t.panels === 1 && t.controls === t.panel);
});

const strayMarks = extract((state) => {
  const params = new URLSearchParams(state.window.location.search);
  const terms = [
    ...(params.get("q") ?? "").split(/\s+/),
    ...params.getAll("f").map((f) => f.slice(f.indexOf(":") + 1)),
  ].map((t) => t.trim().replace(/_/g, " ").toLowerCase());
  return [...state.document.querySelectorAll("mark")]
    .map((mark) => (mark.textContent ?? "").toLowerCase())
    .filter((text) => !terms.includes(text));
});

export const everyHighlightIsASearchedTerm = always(() => strayMarks.current.length === 0);

const captionChoice = extract((state) => {
  const buttons = [...state.document.querySelectorAll<HTMLButtonElement>("button")];
  return {
    enabled: buttons
      .filter((b) => /^(Use for selected|Use as final)/.test(b.textContent ?? "") && !b.disabled)
      .map((b) => b.textContent ?? ""),
    posted: state.window.performance
      .getEntriesByType("resource")
      .some((entry) => entry.name.includes("/api/caption-choice")),
  };
});

export const theDemoNeverWritesACaptionChoice = always(
  () => captionChoice.current.enabled.length === 0 && !captionChoice.current.posted,
);

const LOCATION_RE = /\b(gps|latitude|longitude)\b|\d+°\s*\d+['′]|(?<![\d.])-?\d{1,2}\.\d{4,}\s*,\s*-?\d{1,3}\.\d{4,}(?![\d.])/i;

const locationText = extract((state) => {
  const panel = state.document.querySelector("#panel-metadata");
  if (!panel) return [];
  // Labels and values across every section: the Camera section's hint ("GPS is never published")
  // sits in a heading, not a <dt>/<dd>.
  return [...panel.querySelectorAll("dt, dd")]
    .map((el) => el.textContent ?? "")
    .filter((text) => LOCATION_RE.test(text));
});

export const metadataShowsNoLocation = always(() => locationText.current.length === 0);
