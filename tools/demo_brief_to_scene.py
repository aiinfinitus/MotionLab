"""PoC: texto -> VisualBrief -> ScenePlan -> SVG + preview HTML.

Roda offline, sem IA, sem rede:

    python tools/demo_brief_to_scene.py
    python tools/demo_brief_to_scene.py --file examples/brief_sample.json
    python tools/demo_brief_to_scene.py --text "..." --theme dossier --format 9:16
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from motionlab.contracts import compile_brief, validate_brief          # noqa: E402
from motionlab.director import DirectorRequest, DirectorRouter         # noqa: E402
from motionlab.illustration import render_html, render_scene           # noqa: E402

SAMPLE = """\
Um video explicativo nao precisa de IA para existir. Ele precisa de estrutura,
de tempo medido e de um desenho que se sustente.

O que costuma atrasar um video narrado e a sincronia: a legenda chega antes da
palavra, a imagem entra fora do tempo. A solucao e medir, nao estimar.

Com um diretor de regras, um plano de cenas e uma biblioteca de formas
parametricas, o mesmo texto vira um video consistente em qualquer maquina.
"""

OUTPUTS = {
    "title": "video explicativo por codigo",
    "subhead": "sem IA, sem fila, sem consistencia perdida",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", help="brief JSON pronto (ex.: examples/brief_sample.json)")
    parser.add_argument("--text", help="texto cru para o diretor de regras")
    parser.add_argument("--theme", default="editorial-forest")
    parser.add_argument("--format", dest="fmt", default="16:9")
    parser.add_argument("--language", default="pt-BR")
    parser.add_argument("--mode", default="offline",
                        choices=["offline", "hibrido", "nuvem"])
    parser.add_argument("--out", default=str(ROOT / "out"))
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.file:
        brief = validate_brief(json.loads(Path(args.file).read_text(encoding="utf-8")))
        source = "arquivo"
    else:
        text = args.text or SAMPLE
        router = DirectorRouter(mode=args.mode)
        result = router.plan(DirectorRequest(
            text=text, language=args.language, theme=args.theme,
            fmt=args.fmt, title=OUTPUTS["title"]))
        brief = validate_brief(result.brief)
        source = f"{result.source} (score {result.score:.0f})"

    plans = compile_brief(brief)
    total = len(plans)
    print(f"brief: {len(brief['scenes'])} cena(s) | tema {brief['theme']} | "
          f"{brief['format']} | origem: {source}")

    for index, plan in enumerate(plans, start=1):
        svg = render_scene(plan, index, total)
        svg_path = out_dir / f"{plan['scene_id']}.svg"
        svg_path.write_text(svg, encoding="utf-8")
        html_path = render_html(plan, svg, out_dir / f"{plan['scene_id']}.html",
                                index, total)
        print(f"  {plan['scene_id']} {plan['layout']:<12} "
              f"{plan['duration_ms']:>6} ms  -> {svg_path.name}, {html_path.name}")

    (out_dir / "brief.json").write_text(
        json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "scene_plans.json").write_text(
        json.dumps(plans, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nArtefatos em {out_dir}")
    print(f"Abra {out_dir / (plans[0]['scene_id'] + '.html')} no navegador para ver o preview.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
