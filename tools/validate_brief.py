"""Valida um VisualBrief (ou um ScenePlan) contra o contrato.

    python tools/validate_brief.py examples/brief_sample.json
    python tools/validate_brief.py --scene-plan out/scene_plans.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from motionlab.contracts import (                    # noqa: E402
    validate_brief, validate_scene_plan, validate_sync_plan)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    parser.add_argument("--scene-plan", action="store_true")
    parser.add_argument("--sync-plan", action="store_true")
    args = parser.parse_args()

    data = json.loads(Path(args.path).read_text(encoding="utf-8"))

    if args.scene_plan:
        plans = data if isinstance(data, list) else data.get("scenes", [data])
        for plan in plans:
            validate_scene_plan(plan)
        print(f"OK: {len(plans)} scene plan(s) valido(s)")
        return 0

    if args.sync_plan:
        validate_sync_plan(data)
        print("OK: sync plan valido")
        return 0

    validate_brief(data)
    print(f"OK: brief valido ({len(data['scenes'])} cena(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
