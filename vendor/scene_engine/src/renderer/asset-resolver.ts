/**
 * Asset resolution for the static renderer — defense in depth.
 *
 * SceneSpec already validates ref syntax; the renderer re-enforces real
 * filesystem containment under an explicit assetRoot. Images are embedded
 * as data: URIs so the render page stays fully offline (no file:// or
 * network fetches). Percent-encoding is never decoded here either.
 */

import { readFile, realpath } from "node:fs/promises";
import path from "node:path";

import type { AssetRef } from "../schema/types.js";
import { renderError } from "./errors.js";

export type MissingAssetMode = "error" | "placeholder";

export interface ResolvedAsset {
  asset_id: string;
  /** data: URI for embedding, or undefined when resolved to placeholder. */
  dataUri?: string;
  placeholder?: boolean;
}

/** Deterministic builtin icon set — Phase 7A registry (original
 *  engine-owned geometry, 24×24 stroke grid). Delegated to
 *  src/visual/icons.ts so the registry has a single authority. */
export { builtinIcon, listBuiltinIcons } from "../visual/icons.js";
import { builtinIcon } from "../visual/icons.js";

/**
 * Resolve `ref` under `assetRoot` with realpath containment.
 * Returns the absolute path, or throws RENDER_ASSET_UNSAFE.
 */
export async function resolveAssetPath(
  assetRoot: string,
  ref: string,
  assetId: string,
): Promise<string> {
  const root = await realpath(assetRoot).catch(() => {
    throw renderError(
      "RENDER_ASSET_UNSAFE",
      assetId,
      "assetRoot is not accessible.",
    );
  });
  const candidate = path.resolve(root, ref);
  const real = await realpath(candidate).catch(() => candidate);
  const rel = path.relative(root, real);
  if (rel.startsWith("..") || path.isAbsolute(rel) || rel === "") {
    throw renderError(
      "RENDER_ASSET_UNSAFE",
      assetId,
      `Asset "${assetId}" escapes assetRoot.`,
    );
  }
  return real;
}

const MIME_BY_TYPE: Record<AssetRef["type"], boolean> = {
  local_file: true,
  generated_image: true,
  generated_svg: true,
  builtin_icon: false,
};

/** Resolve one asset to a data URI (or placeholder marker). */
export async function resolveAsset(
  asset: AssetRef,
  assetRoot: string | undefined,
  missingMode: MissingAssetMode,
): Promise<ResolvedAsset> {
  if (asset.type === "builtin_icon") {
    if (!builtinIcon(asset.ref)) {
      if (missingMode === "placeholder") {
        return { asset_id: asset.asset_id, placeholder: true };
      }
      throw renderError(
        "RENDER_ASSET_NOT_FOUND",
        asset.asset_id,
        `Unknown builtin icon "${asset.ref}".`,
      );
    }
    return { asset_id: asset.asset_id };
  }
  if (!MIME_BY_TYPE[asset.type]) {
    throw renderError("RENDER_ASSET_UNSAFE", asset.asset_id, "Unsupported asset type.");
  }
  if (!assetRoot) {
    if (missingMode === "placeholder") {
      return { asset_id: asset.asset_id, placeholder: true };
    }
    throw renderError(
      "RENDER_ASSET_NOT_FOUND",
      asset.asset_id,
      `Asset "${asset.asset_id}" requires an assetRoot; none provided.`,
    );
  }
  const abs = await resolveAssetPath(assetRoot, asset.ref, asset.asset_id);
  let buf: Buffer;
  try {
    buf = await readFile(abs);
  } catch {
    if (missingMode === "placeholder") {
      return { asset_id: asset.asset_id, placeholder: true };
    }
    throw renderError(
      "RENDER_ASSET_NOT_FOUND",
      asset.asset_id,
      `Asset "${asset.asset_id}" not found under assetRoot.`,
    );
  }
  return {
    asset_id: asset.asset_id,
    dataUri: `data:${asset.mime};base64,${buf.toString("base64")}`,
  };
}
