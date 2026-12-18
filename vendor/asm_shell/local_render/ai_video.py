"""Orquestração do fluxo "Novo vídeo com IA" (Phase 10C).

Dois job types sobre o job_manager existente:

  ai_video_plan     — tópico+prefs → planner service (10B) → storyboard
                      persistido para revisão do usuário;
  ai_video_generate — storyboard (com edições) → validate → compile →
                      boundary 9C2/9D por cena → auto-import →
                      SlideProject .asmproj v5 salvo.

O LLM só produz o ASMStoryboardPlan; o restante é determinístico e usa
os mesmos componentes provados em 10A/10B — sem duplicar o planner.
"""

from __future__ import annotations

import glob
import json
import os
import time
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from config.settings import TEMP_DIR
from planner import vocabulary as V
from planner.canonical import plan_identity
from planner.compile import compile_storyboard_plan
from planner.errors import PlannerError
from planner.quality import lint_plan, score_plan
from planner.service import normalize_request, plan_and_compile
from planner.validate import validate_plan
from planner.adapters.base import MODE_TOPIC
from slide_project.io import load_project, save_project
from slide_project.models import AssetRef, ProjectScene, SlideProject

from . import scene_engine as se

AI_STORY_ROOT = os.path.join(TEMP_DIR, "ai_storyboards")
DEFAULT_TTS_PROVIDER = "kokoro-onnx"
DEFAULT_TTS_VOICE = "pf_dora"

# provider de planejamento: "openai" exige OPENAI_API_KEY; "fake" é o
# adapter determinístico (dev/testes — nunca exposto na UI).
VALID_PROVIDERS = ("auto", "openai", "fake")

_MAX_STORYBOARD_AGE_S = 6 * 3600


class AIVideoError(Exception):
    def __init__(self, message: str, kind: str = "internal"):
        super().__init__(message)
        self.kind = kind


# ── storage de storyboards pendentes ─────────────────────────────

def _story_dir(storyboard_id: str) -> str:
    return os.path.join(AI_STORY_ROOT, storyboard_id)


def save_storyboard(storyboard_id: str, payload: dict) -> None:
    d = _story_dir(storyboard_id)
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, "storyboard.json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    os.replace(tmp, os.path.join(d, "storyboard.json"))


def load_storyboard(storyboard_id: str) -> dict:
    if not storyboard_id or not isinstance(storyboard_id, str) \
            or not all(c in "0123456789abcdef-" for c in storyboard_id):
        raise AIVideoError("Storyboard inválido.", kind="not_found")
    path = os.path.join(_story_dir(storyboard_id), "storyboard.json")
    if not os.path.isfile(path):
        raise AIVideoError(
            "Storyboard não encontrado — gere o storyboard novamente.",
            kind="not_found")
    if time.time() - os.path.getmtime(path) > _MAX_STORYBOARD_AGE_S:
        raise AIVideoError(
            "Storyboard expirou — gere novamente para revisar.",
            kind="expired")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _resolve_adapter(provider: str, model=None):
    """auto → openai se houver credencial; fake só por escolha explícita."""
    from planner import user_config
    from planner.service import default_adapter
    if provider == "fake":
        return default_adapter("fake")
    if provider in ("auto", "openai"):
        key = user_config.resolve_api_key()
        if not key:
            raise AIVideoError(
                "Configure sua chave da OpenAI nas configurações de IA "
                "antes de gerar o storyboard.", kind="provider_unavailable")
        return default_adapter(
            "openai", api_key=key,
            model=model or user_config.resolve_model())
    raise AIVideoError("Provedor de IA inválido.", kind="invalid_request")


def ai_creation_available() -> bool:
    """True se existe um provedor de planejamento utilizável agora."""
    from planner import user_config
    if user_config.resolve_api_key():
        return True
    return user_config.fake_provider_enabled() and \
        user_config.resolve_provider() == user_config.PROVIDER_FAKE


def resolve_api_key_present() -> bool:
    from planner import user_config
    return user_config.resolve_api_key() is not None


def default_provider() -> str:
    from planner import user_config
    return user_config.resolve_provider()


def resolved_model() -> str:
    from planner import user_config
    return user_config.resolve_model()


def key_source() -> str | None:
    from planner import user_config
    return user_config.key_source()


# ── job: planejar ────────────────────────────────────────────────

def process_plan_job(job, progress_callback) -> dict:
    """job_type 'ai_video_plan' — params: topic, theme, language,
    target_duration_s, provider, model?."""
    p = job.params or {}
    progress_callback(5)
    if getattr(job, "_cancel_requested", False):
        raise AIVideoError("Cancelado.", kind="cancelled")

    try:
        request = normalize_request(
            MODE_TOPIC, p.get("topic", ""),
            language=p.get("language") or "pt-BR",
            theme=p.get("theme") or V.DEFAULT_THEME,
            target_duration_s=p.get("target_duration_s"))
    except PlannerError as e:
        raise AIVideoError(str(e), kind="invalid_request") from e

    adapter = _resolve_adapter(p.get("provider") or "auto",
                               model=p.get("model"))
    job.params["gen_phase_label"] = "Planejando vídeo…"
    progress_callback(15)
    try:
        bundle = plan_and_compile(request, adapter)
    except PlannerError as e:
        raise AIVideoError(
            "O planejador não conseguiu produzir um storyboard válido. "
            "Ajuste o tema e tente novamente.", kind="planner_failed") from e

    if getattr(job, "_cancel_requested", False):
        raise AIVideoError("Cancelado.", kind="cancelled")
    job.params["gen_phase_label"] = "Validando cenas…"
    progress_callback(80)

    lint_issues = lint_plan(bundle.plan)
    storyboard_id = uuid.uuid4().hex
    save_storyboard(storyboard_id, {
        "format": "ASMAIStoryboard", "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "plan": bundle.plan,
        "prefs": {
            "language": request.language,
            "theme": request.theme,
            "target_duration_s": request.target_duration_s,
        },
        "meta": {
            "provider": bundle.provider_id, "model": bundle.model,
            "repairs": bundle.repairs,
            "plan_sha256": bundle.plan_sha256,
            "usage": bundle.usage,
        },
    })

    progress_callback(100)
    return {
        "storyboard_id": storyboard_id,
        "title": bundle.plan.get("title") or "",
        "summary": bundle.plan.get("summary") or "",
        "theme": request.theme,
        "provider": bundle.provider_id,
        "model": bundle.model,
        "repairs": bundle.repairs,
        "quality_score": score_plan(bundle.plan),
        "lint_issues": lint_issues,
        "scenes": [_scene_review(s, i)
                   for i, s in enumerate(bundle.plan["scenes"])],
    }


def _scene_review(scene: dict, index: int) -> dict:
    """Visão amigável da cena para a tela de revisão — sem jargão.

    scene_id aqui é `s<índice>` — chave estável ligada à posição do
    plano original, usada depois pelas edições de ordem/remoção."""
    elements = []
    for e in scene.get("visual_elements", []):
        elements.append({"id": e["id"], "text": e.get("text") or "",
                         "icon": e.get("icon") or "",
                         "kind": e.get("kind") or ""})
    beats = [{"beat_id": b["beat_id"], "text": b.get("text") or ""}
             for b in scene.get("narration_beats", [])]
    rels = [{"from": r["from"], "to": r["to"], "kind": r["kind"]}
            for r in scene.get("relationships", [])]
    return {
        "scene_id": f"s{index}",
        "title": scene.get("title") or "",
        "subtitle": scene.get("subtitle") or "",
        "purpose": scene.get("purpose") or "",
        "visual_type": scene.get("visual_type") or "",
        "elements": elements,
        "beats": beats,
        "relationships": rels,
    }


# ── edições do usuário sobre o plano ─────────────────────────────

def apply_storyboard_edits(plan: dict, edits: dict) -> dict:
    """Aplica edições da revisão ao plano — depois revalida.

    edits = {
      "order": [scene_id,...],           # nova ordem (opcional)
      "scenes": {scene_id: {
          "title": str, "subtitle": str,
          "elements": {el_id: text},
          "beats": {beat_id: text},
      }},
      "drop": [scene_id,...]             # remover cenas (opcional)
    }
    Validações de conteúdo/estrutura são autoritativas (validate_plan).
    """
    plan = json.loads(json.dumps(plan))  # cópia profunda
    orig = list(plan.get("scenes", []))
    by_id = {f"s{i}": s for i, s in enumerate(orig)}

    for sid, patch in (edits.get("scenes") or {}).items():
        scene = by_id.get(sid)
        if scene is None:
            continue
        if isinstance(patch.get("title"), str):
            scene["title"] = patch["title"][:90]
        if isinstance(patch.get("subtitle"), str):
            scene["subtitle"] = patch["subtitle"][:140]
        el_map = {e["id"]: e for e in scene.get("visual_elements", [])}
        for eid, text in (patch.get("elements") or {}).items():
            if eid in el_map and isinstance(text, str):
                el_map[eid]["text"] = text[:160]
        beat_map = {b["beat_id"]: b
                    for b in scene.get("narration_beats", [])}
        for bid, text in (patch.get("beats") or {}).items():
            if bid in beat_map and isinstance(text, str):
                beat_map[bid]["text"] = text[:500]

    sid_of = {id(s): f"s{i}" for i, s in enumerate(orig)}
    drop = set(edits.get("drop") or [])
    scenes = [s for s in orig if sid_of[id(s)] not in drop]

    order = edits.get("order")
    if order:
        rank = {sid: i for i, sid in enumerate(order)}
        scenes.sort(key=lambda s: rank.get(sid_of[id(s)], len(rank)))
    plan["scenes"] = scenes
    return plan


# ── job: gerar vídeo ─────────────────────────────────────────────

class _SceneJob:
    """Proxy de job por cena — propaga cancelamento do job pai."""

    def __init__(self, parent, job_id: str, params: dict):
        self._parent = parent
        self.job_id = job_id
        self.job_type = "scene_generation"
        self.params = params

    @property
    def _cancel_requested(self):
        return getattr(self._parent, "_cancel_requested", False)


def process_generate_job(job, progress_callback) -> dict:
    """job_type 'ai_video_generate' — params: storyboard_id, edits?,
    tts_provider?, tts_voice?."""
    p = job.params or {}
    progress_callback(2)
    job.params["gen_phase_label"] = "Preparando cenas…"

    stored = load_storyboard(p.get("storyboard_id"))
    plan = stored["plan"]
    prefs = stored.get("prefs") or {}
    edits = p.get("edits") or {}
    if edits:
        plan = apply_storyboard_edits(plan, edits)

    # Validação autoritária sempre antes de qualquer TTS/render (§13 10C:
    # edições invalidam artefatos antigos — recompilamos do plano).
    try:
        validate_plan(plan)
    except PlannerError as e:
        raise AIVideoError(
            "As edições deixaram o storyboard inválido — "
            "revise os campos e tente novamente.", kind="planner_failed") from e
    scenes = compile_storyboard_plan(plan, validate=False)

    # Legendas queimadas ocupam a faixa inferior do frame; reserva essa
    # área no SceneSpec para o layout nunca posicionar conteúdo nela.
    captions = bool(p.get("captions", True))
    if captions:
        for sc in scenes:
            h = sc.scene_spec.get("canvas", {}).get("height", 1080)
            sc.scene_spec["layout"]["bottom_reserve_px"] = \
                int(round(220 * h / 1080))

    tts_provider = p.get("tts_provider") or DEFAULT_TTS_PROVIDER
    tts_voice = p.get("tts_voice") or DEFAULT_TTS_VOICE
    total = len(scenes)
    language = plan.get("language") or prefs.get("language") or "pt-BR"
    project_key = uuid.uuid4().hex

    results = []
    for idx, sc in enumerate(scenes):
        if getattr(job, "_cancel_requested", False):
            raise AIVideoError("Cancelado.", kind="cancelled")
        base = 5 + int(80 * idx / total)

        work_dir = os.path.join(se.GEN_WORK_ROOT,
                                f"aivideo-{job.job_id}-{sc.scene_id}")
        os.makedirs(work_dir, exist_ok=True)
        spec_path = os.path.join(work_dir, "scene_spec.json")
        with open(spec_path, "w", encoding="utf-8") as fh:
            json.dump(sc.scene_spec, fh, ensure_ascii=False)
        params = {
            "project_key": project_key,
            "title": sc.title,
            "narration": {
                "language": language,
                "segments": sc.narration["segments"],
                "lead_in_ms": sc.narration.get("lead_in_ms"),
                "tail_hold_ms": sc.narration.get("tail_hold_ms"),
            },
            "tts": {"provider": tts_provider, "voice": tts_voice},
            "spec_path": spec_path,
            "work_dir": work_dir,
        }
        if sc.sync_plan:
            plan_path = os.path.join(work_dir, "sync_plan.json")
            with open(plan_path, "w", encoding="utf-8") as fh:
                json.dump(sc.sync_plan, fh, ensure_ascii=False)
            params["plan_path"] = plan_path

        sub = _SceneJob(job, f"aivideo-{job.job_id}-{idx}", params)
        span = int(80 / total)

        def _scene_cb(pct, _b=base, _s=span, _sub=sub):
            phase = _sub.params.get("gen_phase_label") or ""
            job.params["gen_phase_label"] = (
                f"Gerando cena {idx + 1} de {total}"
                + (f" — {phase}" if phase else "…"))
            progress_callback(_b + int(_s * pct / 100))
        job.params["gen_scene"] = idx + 1
        job.params["gen_scene_total"] = total
        try:
            res = se.process_scene_generation_job(sub, _scene_cb)
        except se.SceneGenerationCancelled:
            raise AIVideoError("Cancelado.", kind="cancelled")
        except se.SceneGenerationError as e:
            raise AIVideoError(
                f"Falha ao gerar a cena {idx + 1} de {total}. "
                "Tente novamente.", kind="render_failed") from e
        results.append(res)

    # ── monta o projeto .asmproj v5 com as cenas na ordem do plano ──
    job.params["gen_phase_label"] = "Montando projeto…"
    progress_callback(92)
    name = (plan.get("title") or "Vídeo com IA")[:80]
    project = _project_from_imports(
        project_id=project_key, name=name,
        import_dirs=[r["import_dir"] for r in results],
        captions=captions)
    manifest = save_project(project)

    # reload — prova de que o .asmproj abre pelo caminho normal
    loaded = load_project(manifest)
    assert len(loaded.scenes) == total

    job.params["gen_phase_label"] = "Concluído."
    progress_callback(100)
    return {
        "project_id": project.id,
        "project_name": project.name,
        "scene_count": total,
        "manifest": manifest,
    }


def _project_from_imports(project_id: str, name: str,
                        import_dirs: list[str],
                        captions: bool) -> SlideProject:
    """SlideProject v5 a partir dos pacotes importados — mesmo shape que
    o harness de verificação usa (vídeo+narration+timing+attachment)."""
    scenes = []
    for i, d in enumerate(import_dirs, start=1):
        mp4 = glob.glob(os.path.join(d, "*.mp4"))
        wav = glob.glob(os.path.join(d, "*.audio.wav"))
        tim = glob.glob(os.path.join(d, "*.timing.json"))
        att = glob.glob(os.path.join(d, "*.attachment.json"))
        idx = os.path.join(d, "narration-index.json")
        if not (mp4 and wav and tim and att and os.path.isfile(idx)):
            raise AIVideoError(
                "Um pacote de cena gerado está incompleto.",
                kind="package_failure")
        index = json.load(open(idx, encoding="utf-8"))
        entry = next(iter(index["entries"].values()))
        timing = json.load(open(tim[0], encoding="utf-8"))
        attachment = json.load(open(att[0], encoding="utf-8"))
        block = {
            "scene_id": timing["scene_id"],
            "lead_in_ms": entry["lead_in_ms"],
            "tail_hold_ms": entry["tail_hold_ms"],
            "timing": timing,
            "attachment": attachment,
        }
        scenes.append(ProjectScene(
            id=uuid.uuid4().hex, order=i,
            video=AssetRef(path=mp4[0], path_type="absolute",
                           filename=os.path.basename(mp4[0])),
            audio=AssetRef(path=wav[0], path_type="absolute",
                           filename=os.path.basename(wav[0])),
            audio_source="imported",
            subtitle_mode="auto" if captions else "none",
            playback_mode="freeze_last",
            transition_type="cut",
            transition_duration_sec=0.0,
            narration=block))

    now = datetime.now(timezone.utc).isoformat()
    return SlideProject(
        id=project_id, name=name,
        created_at=now, updated_at=now,
        settings={"subtitles_enabled": captions},
        scenes=scenes)


def register_processors(job_manager) -> None:
    job_manager.register_processor("ai_video_plan", process_plan_job)
    job_manager.register_processor("ai_video_generate",
                                   process_generate_job)
