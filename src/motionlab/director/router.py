"""Roteador do diretor.

Politica:
  offline : apenas regras (zero IA, zero rede).
  hibrido : local -> nuvem -> regras.  (padrao)
  nuvem   : nuvem -> regras.

Regras de escalonamento:
- um nivel so e usado se a saida passar na validacao do contrato;
- um nivel que responde mas com score baixo e escalado para o proximo;
- o nivel "regras" e terminal: entrada nao representavel falha fechado com erro explicito.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..contracts.loaders import ContractError, load_schema, validate_brief
from ..sync.segmentation import SyncSegmentationError, make_sync_compatible_brief
from . import cloud as cloud_adapter
from . import local as local_adapter
from .quality import score_brief
from .rules import plan_with_rules

MODES = ("offline", "hibrido", "nuvem")
QUALITY_FLOOR = 70


@dataclass
class DirectorRequest:
    text: str
    language: str = "pt-BR"
    theme: str = "editorial-forest"
    fmt: str = "16:9"
    title: str | None = None


@dataclass
class PlanResult:
    brief: dict
    source: str
    score: float
    attempts: list[dict[str, str]] = field(default_factory=list)
    escalated: bool = False


def modes() -> tuple[str, ...]:
    return MODES


class DirectorRouter:
    def __init__(self, mode: str = "hibrido", quality_floor: int = QUALITY_FLOOR,
                 prefer_rules: bool = False):
        if mode not in MODES:
            raise ValueError(f"modo invalido: {mode} (use {MODES})")
        self.mode = mode
        self.quality_floor = quality_floor
        self.prefer_rules = prefer_rules

    # -- niveis ---------------------------------------------------------
    def _level_rules(self, req: DirectorRequest) -> dict:
        return plan_with_rules(req.text, req.language, req.theme, req.fmt,
                               req.title)

    def _level_local(self, req: DirectorRequest) -> dict:
        return local_adapter.plan_with_local(
            req.text, req.language, req.theme, req.fmt,
            load_schema("visual_brief_v1"), req.title)

    def _level_cloud(self, req: DirectorRequest) -> dict:
        return cloud_adapter.plan_with_cloud(
            req.text, req.language, req.theme, req.fmt,
            load_schema("visual_brief_v1"), req.title)

    def _chain(self) -> list[tuple[str, Callable[[DirectorRequest], dict]]]:
        if self.mode == "offline":
            return [("rules", self._level_rules)]
        if self.mode == "nuvem":
            return [("cloud", self._level_cloud), ("rules", self._level_rules)]
        if self.prefer_rules:
            return [("rules", self._level_rules)]
        return [("local", self._level_local),
                ("cloud", self._level_cloud),
                ("rules", self._level_rules)]

    # -- execucao ------------------------------------------------------
    def plan(self, req: DirectorRequest) -> PlanResult:
        attempts: list[dict[str, str]] = []
        for name, fn in self._chain():
            try:
                candidate = fn(req)
            except Exception as exc:  # noqa: BLE001 - cada nivel e opcional
                attempts.append({"level": name, "result": f"erro: {exc}"})
                continue

            try:
                validate_brief(candidate)
                candidate = make_sync_compatible_brief(candidate)
            except (ContractError, SyncSegmentationError) as exc:
                attempts.append({"level": name, "result": f"contrato: {exc}"})
                continue

            score = score_brief(candidate)
            if score < self.quality_floor and name != "rules":
                attempts.append({
                    "level": name,
                    "result": f"score {score:.0f} abaixo do piso {self.quality_floor}",
                })
                continue

            attempts.append({"level": name, "result": f"aceito (score {score:.0f})"})
            return PlanResult(brief=candidate, source=name, score=score,
                              attempts=attempts,
                              escalated=bool(attempts[:-1]))

        # Terminal: se as regras nao representarem a entrada, devolvemos o erro real.
        brief = self._level_rules(req)
        validate_brief(brief)
        brief = make_sync_compatible_brief(brief)
        return PlanResult(brief=brief, source="rules", score=score_brief(brief),
                          attempts=attempts, escalated=True)
