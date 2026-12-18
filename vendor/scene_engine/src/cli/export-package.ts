/**
 * Dev CLI — export an AnimatedScenePackage v1 directory from already-encoded
 * scene MP4s. Input is a JSON request file (no ad-hoc flag parsing):
 *
 *   npm run export:package -- request.json --out <package-dir> [--overwrite] [--ffprobe <path>]
 *
 * request.json:
 *   {
 *     "producer": "ASM Scene Engine",
 *     "scenes": [
 *       { "id": "scene01", "video": "C:/path/to/01-title-only.mp4", "title": "Abertura" }
 *     ]
 *   }
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { exportAnimatedScenePackage, type ExportPackageInput } from "../scene-package/exporter.js";
import { PackageError } from "../scene-package/errors.js";

async function main(): Promise<number> {
  const args = process.argv.slice(2);
  const requestFile = args.find((a) => !a.startsWith("--"));
  const outIdx = args.indexOf("--out");
  const probeIdx = args.indexOf("--ffprobe");
  const overwrite = args.includes("--overwrite");

  if (!requestFile || outIdx < 0 || !args[outIdx + 1]) {
    console.error(
      "Usage: npm run export:package -- <request.json> --out <package-dir> [--overwrite] [--ffprobe <path>]");
    return 2;
  }

  let input: ExportPackageInput;
  try {
    input = JSON.parse(readFileSync(resolve(requestFile), "utf8")) as ExportPackageInput;
  } catch (e) {
    console.error(`Cannot read request: ${e instanceof Error ? e.message : e}`);
    return 2;
  }

  try {
    const result = await exportAnimatedScenePackage(input, args[outIdx + 1]!, {
      overwrite,
      ...(probeIdx >= 0 && args[probeIdx + 1] ? { ffprobePath: resolve(args[probeIdx + 1]!) } : {}),
    });
    console.log(JSON.stringify(result, (k, v) => (k === "_src" ? undefined : v), 2));
    return 0;
  } catch (e) {
    if (e instanceof PackageError) {
      console.error(`[${e.code}] ${e.message}`);
      return 1;
    }
    throw e;
  }
}

process.exitCode = await main();
