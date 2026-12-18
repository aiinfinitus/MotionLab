"""Harness CLI da Fase 10A — text/topic → plano → contratos → (E2E).

Uso:
  python tools/generate_storyboard.py --text "..." --out DIR
  python tools/generate_storyboard.py --text-file doc.txt --mode source_text \
      --provider openai --out DIR --render --tts-provider kokoro

Sem --render: só gera storyboard-plan.json + scene-NNN.{scenespec,
narration,sync}.json + manifest. Com --render: executa cada cena pelo
MESMO boundary da Fase 9C2/9D (process_scene_generation_job) e importa
o AnimatedScenePackage v2 resultante — nenhum pipeline paralelo.

Exit codes: 0 ok · 2 planner error · 3 engine/render error · 4 uso.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from types import SimpleNamespace

# Permite rodar de qualquer cwd: ancora o root do desktop no sys.path.
_DESKTOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _DESKTOP not in sys.path:
    sys.path.insert(0, _DESKTOP)

from planner import vocabulary as V                      # noqa: E402
from planner.errors import PlannerError                  # noqa: E402
from planner.service import (default_adapter, normalize_request,  # noqa: E402
                            plan_and_compile)


def _write_json(path: str, data) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def write_contracts(bundle, out_dir: str) -> list[dict]:
    """Grava plano + contratos por cena + manifest de proveniência."""
    os.makedirs(out_dir, exist_ok=True)
    _write_json(os.path.join(out_dir, "storyboard-plan.json"),
                bundle.plan)
    rows = []
    for sc in bundle.scenes:
        base = os.path.join(out_dir, sc.scene_id)
        spec_p = f"{base}.scenespec.json"
        nar_p = f"{base}.narration.json"
        syn_p = f"{base}.sync.json" if sc.sync_plan else None
        _write_json(spec_p, sc.scene_spec)
        _write_json(nar_p, sc.narration)
        if sc.sync_plan:
            _write_json(syn_p, sc.sync_plan)
        rows.append({"scene_id": sc.scene_id, "title": sc.title,
                     "visual_type": sc.visual_type,
                     "purpose": sc.purpose,
                     "spec_path": spec_p, "narration_path": nar_p,
                     "sync_path": syn_p})
    # Phase 10B — evidência de qualidade visual (diagnóstico)
    from planner.quality import lint_plan, score_plan, score_scenespecs
    _write_json(os.path.join(out_dir, "visual-quality.json"), {
        "lint_issues": lint_plan(bundle.plan),
        "plan_score": score_plan(bundle.plan),
        "scenespec_score": score_scenespecs(
            [s.scene_spec for s in bundle.scenes]),
    })
    _write_json(os.path.join(out_dir, "contracts-manifest.json"), {
        "plan_sha256": bundle.plan_sha256,
        "request_sha256": bundle.request_sha256,
        "provider": bundle.provider_id, "model": bundle.model,
        "repairs": bundle.repairs, "duration_ms": bundle.duration_ms,
        "usage": bundle.usage,
        "prompt_version": V.PROMPT_VERSION,
        "schema_version": V.SCHEMA_VERSION,
        "scenes": rows,
    })
    return rows


def render_scenes(bundle, rows, *, tts_provider, tts_voice, timeout_ms,
                  on_status=print) -> list[dict]:
    """Executa cada cena pelo boundary real da Fase 9C2/9D.

    Replica o que o endpoint faz: staging dentro de GEN_WORK_ROOT,
    spec/plan em disco, job com params idênticos. O auto-import usa o
    mesmo importer do upload manual.
    """
    from local_render.scene_engine import (GEN_WORK_ROOT,
                                           process_scene_generation_job)

    results = []
    for idx, (sc, row) in enumerate(zip(bundle.scenes, rows)):
        job_id = f"planner-{sc.scene_id}-{int(time.time() * 1000)}"
        work_dir = os.path.join(GEN_WORK_ROOT, job_id)
        os.makedirs(work_dir, exist_ok=True)
        spec_path = os.path.join(work_dir, "scene_spec.json")
        plan_path = os.path.join(work_dir, "sync_plan.json")
        _write_json(spec_path, sc.scene_spec)
        if sc.sync_plan:
            _write_json(plan_path, sc.sync_plan)
        else:
            plan_path = None

        job = SimpleNamespace(
            job_id=job_id, job_type="scene_generation",
            params={
                "project_key": "planner-harness",
                "title": sc.title,
                "narration": {
                    "language": bundle.plan.get("language", "pt-BR"),
                    "segments": sc.narration["segments"],
                    "lead_in_ms": sc.narration.get("lead_in_ms"),
                    "tail_hold_ms": sc.narration.get("tail_hold_ms"),
                },
                "tts": {"provider": tts_provider, "voice": tts_voice},
                "spec_path": spec_path,
                **({"plan_path": plan_path} if plan_path else {}),
                "work_dir": work_dir,
                **({"timeout_ms": timeout_ms} if timeout_ms else {}),
            },
            _cancel_requested=False)
        on_status(f"[render] {sc.scene_id} ({sc.visual_type}) — "
                  f"{sc.title!r}")
        t0 = time.monotonic()
        res = process_scene_generation_job(job, lambda pct: None)
        elapsed = int((time.monotonic() - t0) * 1000)
        res = dict(res or {})
        res["scene_id"] = sc.scene_id
        res["render_ms"] = elapsed
        on_status(f"[render] {sc.scene_id} ok em {elapsed} ms "
                  f"-> {res.get('import_dir')}")
        results.append(res)
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--text", help="tópico curto ou texto inline")
    src.add_argument("--text-file", help="arquivo UTF-8 com o texto")
    src.add_argument("--plan-file",
                     help="ASMStoryboardPlan JSON — bypass do planner "
                          "(golden/determinístico)")
    ap.add_argument("--mode", choices=["topic", "source_text"],
                    default="topic")
    ap.add_argument("--provider", default="fake",
                    choices=["fake", "openai"])
    ap.add_argument("--model", default=None,
                    help="override do modelo (default: gpt-6.1-sol)")
    ap.add_argument("--theme", default=V.DEFAULT_THEME)
    ap.add_argument("--language", default="pt-BR")
    ap.add_argument("--out", required=True, help="diretório de artefatos")
    ap.add_argument("--render", action="store_true",
                    help="gera MP4s via boundary 9C2/9D + auto-import")
    ap.add_argument("--tts-provider", default="kokoro-onnx")
    ap.add_argument("--tts-voice", default="pf_dora")
    ap.add_argument("--timeout-ms", type=int, default=None)
    args = ap.parse_args(argv)

    if args.plan_file:
        text = ""
    elif args.text_file:
        with open(args.text_file, "r", encoding="utf-8") as fh:
            text = fh.read()
    else:
        text = args.text

    try:
        if args.plan_file:
            # plano fixo (golden) — mesma validação + compilação do
            # pipeline real; zero chamada de planner
            from planner.canonical import plan_identity
            from planner.service import StoryboardBundle
            from planner.validate import validate_plan
            from planner.compile import compile_storyboard_plan
            with open(args.plan_file, encoding="utf-8") as fh:
                raw_plan = json.load(fh)
            plan = {k: v for k, v in raw_plan.items()
                    if not k.startswith("_")}
            validate_plan(plan)
            scenes = compile_storyboard_plan(plan, validate=False)
            bundle = StoryboardBundle(
                plan=plan, scenes=scenes,
                plan_sha256=plan_identity(plan),
                request_sha256="", provider_id="golden-fixture",
                model="none", repairs=0, duration_ms=0, usage={})
        else:
            request = normalize_request(
                args.mode, text, language=args.language,
                theme=args.theme, timeout_ms=args.timeout_ms)
            kwargs = {}
            if args.model:
                kwargs["model"] = args.model
            adapter = default_adapter(args.provider, **kwargs)
            bundle = plan_and_compile(request, adapter)
    except PlannerError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False),
              file=sys.stderr)
        return 2

    rows = write_contracts(bundle, args.out)
    print(f"[plan] {bundle.provider_id}/{bundle.model} — "
          f"{len(rows)} cenas, repairs={bundle.repairs}, "
          f"plan={bundle.plan_sha256[:12]}…")
    for r in rows:
        print(f"  - {r['scene_id']} [{r['visual_type']}] {r['title']}")

    if args.render:
        try:
            results = render_scenes(
                bundle, rows, tts_provider=args.tts_provider,
                tts_voice=args.tts_voice, timeout_ms=args.timeout_ms)
        except Exception as exc:
            print(json.dumps(
                {"error": {"kind": "render_failure",
                           "message": str(exc)[:300]}},
                ensure_ascii=False), file=sys.stderr)
            return 3
        _write_json(os.path.join(args.out, "render-results.json"),
                    [{"scene_id": r.get("scene_id"),
                      "import_dir": r.get("import_dir"),
                      "scene_count": r.get("scene_count"),
                      "render_ms": r.get("render_ms")}
                     for r in results])
        print(f"[render] {len(results)} pacotes importados "
              f"(uploads/scene_packages)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
