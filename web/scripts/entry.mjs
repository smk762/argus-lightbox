// Whether a post-build script was run directly (`node scripts/x.mjs`) rather than imported by a test.
// Compare real filesystem paths: import.meta.url is percent-encoded and symlink-resolved, and
// process.argv[1] is neither, so a string compare silently skipped the step for a checkout path with
// a space, a `#`, non-ASCII characters or a symlink, and the build shipped without it.
import { realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";

/** @param {string} metaUrl the script's import.meta.url @param {string | undefined} argv1 process.argv[1] */
export function isEntryPoint(metaUrl, argv1 = process.argv[1]) {
  if (!argv1) return false;
  try {
    return realpathSync(fileURLToPath(metaUrl)) === realpathSync(argv1);
  } catch {
    return false;
  }
}
