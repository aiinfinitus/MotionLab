/**
 * Valida contratos compilados do planner contra os VALIDADORES
 * AUTORITATIVOS do ASM Scene Engine (dist/ ESM).
 *
 * Uso:
 *   node tools/validate_contracts.mjs --engine-root <dir> --dir <contracts>
 *
 * Para cada <id>.scenespec.json roda parseAndValidateSceneSpec;
 * cada <id>.narration.json roda requireNarrationScript;
 * cada <id>.sync.json roda validateNarrationSyncPlan + checagem de que
 * todo target existe no SceneSpec par (NO orphan targets — §37/§38).
 *
 * Saída: JSON em stdout {ok, results:[...]}. Exit 0 ok, 1 falhas, 2 uso.
 */
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { resolve, join, basename } from "node:path";
import { pathToFileURL } from "node:url";

const args = process.argv.slice(2);
function arg(name) {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? args[i + 1] : null;
}
const engineRoot = arg("engine-root");
const dir = arg("dir");
if (!engineRoot || !dir) {
  console.error("uso: --engine-root <dir> --dir <contracts>");
  process.exit(2);
}
const dist = resolve(engineRoot, "dist", "src");
const imp = (p) => import(pathToFileURL(join(dist, p)).href);

// parseAndValidateSceneSpec já encadeia schema + validateSemantics.
const { parseAndValidateSceneSpec } = await imp("schema/validator.js");
const { validateNarrationSyncPlan } = await imp("sync/validator.js");
const { requireNarrationScript } = await imp("narration/adapters/script.js");

const files = readdirSync(dir);
const results = [];
let ok = true;
const report = (id, kind, valid, issues) => {
  results.push({ id, kind, valid, issues });
  if (!valid) ok = false;
};

for (const f of files.filter((x) => x.endsWith(".scenespec.json"))) {
  const id = basename(f, ".scenespec.json");
  const raw = readFileSync(join(dir, f), "utf8");
  const res = parseAndValidateSceneSpec(raw);
  const issues = (res.errors ?? []).map((i) => `${i.path}: ${i.message}`);
  let elIds = new Set();
  if (res.ok && res.value) {
    elIds = new Set(res.value.elements.map((e) => e.id));
  }
  report(id, "scenespec", res.ok && issues.length === 0, issues);

  const narPath = join(dir, `${id}.narration.json`);
  try {
    requireNarrationScript(JSON.parse(readFileSync(narPath, "utf8")));
    report(id, "narration", true, []);
  } catch (e) {
    report(id, "narration", false,
      (e.issues || [{ message: String(e) }]).map(
        (i) => `${i.path ?? "$"}: ${i.message}`));
  }

  const syncPath = join(dir, `${id}.sync.json`);
  if (!existsSync(syncPath)) {
    report(id, "sync", true, []); // sync é opcional (beat sem targets)
    continue;
  }
  try {
    const syncRaw = readFileSync(syncPath, "utf8");
    const sres = validateNarrationSyncPlan(JSON.parse(syncRaw));
    const sIssues = (sres.errors ?? [])
      .map((i) => `${i.path}: ${i.message}`);
    const plan = JSON.parse(syncRaw);
    const segIds = new Set(
      JSON.parse(readFileSync(narPath, "utf8")).segments.map((s) => s.id));
    for (const [bi, b] of (plan.bindings ?? []).entries()) {
      if (!segIds.has(b.segment_id)) {
        sIssues.push(`bindings[${bi}]: segment '${b.segment_id}' not in narration`);
      }
      for (const [ai, a] of (b.actions ?? []).entries()) {
        if (elIds.size && !elIds.has(a.target)) {
          sIssues.push(
            `bindings[${bi}].actions[${ai}]: target '${a.target}' not in scenespec`);
        }
      }
    }
    report(id, "sync", sIssues.length === 0, sIssues);
  } catch (e) {
    report(id, "sync", false, [String(e && e.message ? e.message : e)]);
  }
}

console.log(JSON.stringify({ ok, results }, null, 2));
process.exit(ok ? 0 : 1);
