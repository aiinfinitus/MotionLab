/**
 * Dev-only CLI: render one SceneSpec file to a static PNG.
 *
 *   npm run render:static -- examples/01-title-only.json --out artifacts/01.png
 *
 * Options: --asset-root <dir>  --placeholder  --timeout <ms>
 */

import path from "node:path";

import { renderSpecFileToPng } from "../preview/static-preview.js";
import { closeBrowserSession } from "../browser/render-page.js";
import { RenderError } from "../renderer/errors.js";

async function main(): Promise<number> {
  const args = process.argv.slice(2);
  const specPath = args.find((a) => !a.startsWith("--"));
  const opt = (name: string): string | undefined => {
    const i = args.indexOf(name);
    return i >= 0 ? args[i + 1] : undefined;
  };
  if (!specPath || !opt("--out")) {
    process.stderr.write(
      "usage: render:static <spec.json> --out <file.png> [--asset-root dir] [--placeholder]\n",
    );
    return 2;
  }
  try {
    const result = await renderSpecFileToPng(specPath, path.resolve(opt("--out")!), {
      ...(opt("--asset-root") ? { assetRoot: path.resolve(opt("--asset-root")!) } : {}),
      missingAssetMode: args.includes("--placeholder") ? "placeholder" : "error",
      ...(opt("--timeout") ? { timeoutMs: Number(opt("--timeout")) } : {}),
    });
    const warn = [
      ...result.audit.outside.map((e) => `outside: ${e}`),
      ...result.audit.textOverflow.map((e) => `text-overflow: ${e}`),
      ...result.audit.collisions.map((e) => `collision: ${e}`),
    ];
    process.stdout.write(
      `OK ${result.sceneId} ${result.width}x${result.height} -> ${opt("--out")}` +
        ` [${result.browser}]` +
        (warn.length ? ` warnings: ${warn.join("; ")}` : "") +
        "\n",
    );
    return 0;
  } catch (e) {
    if (e instanceof RenderError) {
      process.stderr.write(`${e.code} [${e.context}]: ${e.message}\n`);
    } else {
      process.stderr.write(`error: ${e instanceof Error ? e.message : String(e)}\n`);
    }
    return 1;
  } finally {
    await closeBrowserSession();
  }
}

process.exitCode = await main();
