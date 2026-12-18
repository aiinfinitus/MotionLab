"""
scene_package — AnimatedScenePackage v1+v2: validação e import seguros.

Contrato (diretório):

    package-root/
        manifest.json
        scenes/
            scene-001.mp4
            ...
        narration/                       # v2 apenas, opcional por cena
            scene-001.audio.wav
            scene-001.timing.json
            scene-001.attachment.json

Manifest v1 (strict keys — chave desconhecida é rejeitada):

    {
      "format": "AnimatedScenePackage",
      "version": 1,
      "producer": "opcional, apenas informativo",
      "scenes": [
        {"id": "scene-001", "video": "scenes/scene-001.mp4", "title": "opcional"}
      ]
    }

Manifest v2 — igual ao v1, com bloco opcional por cena:

    {"id": "scene-001", "video": "scenes/scene-001.mp4",
     "narration": {
        "audio": "narration/scene-001.audio.wav",
        "timing": "narration/scene-001.timing.json",
        "attachment": "narration/scene-001.attachment.json",
        "lead_in_ms": 0, "tail_hold_ms": 0}}

O stem dos recursos de narração DEVE igualar o stem do vídeo
("scene-001.mp4" → "scene-001.audio.wav") — a associação cena↔áudio é
inequívoca por convenção de nome. ``lead_in_ms``/``tail_hold_ms``
(opcionais, inteiros ≥ 0) expressam padding visual além do domínio de
narração; o vídeo importado deve ter duração ≈
``lead_in_ms + timing.duration_ms + tail_hold_ms`` dentro de um frame
do FPS real do vídeo (quantização final de frame).

Verificações de integridade do bloco narration (sem bypass):
  - timing JSON validado (equivalente a ASMNarrationTiming v1);
  - attachment JSON validado (equivalente a ASMNarrationAudioAttachment v1);
  - attachment.scene_id == timing.scene_id == scene.id;
  - attachment.narration_sha256 == SHA-256 da serialização canônica do timing;
  - attachment.audio_sha256 == SHA-256 dos bytes do áudio;
  - metadados de mídia (container/codec/sample_rate/channels/duração) do
    áudio real == attachment.media/duration_ms;
  - |áudio_ms - timing.duration_ms| <= 100 ms (política 8C);
  - |vídeo_ms - (lead + timing + tail)| <= 1 frame real + 1 ms.

Garantias:

- somente leitura no package source (inspect); cópia + rename atômico no import;
- path traversal / symlink escape rejeitados via realpath + commonpath;
- vídeos aceitos somente sob ``scenes/``, extensão ``.mp4``;
- narração aceita somente sob ``narration/`` com sufixos contratuais;
- validação de mídia via slide_render.media_probe.probe_media no source
  e novamente na cópia (defesa TOCTOU);
- falha em qualquer cena aborta o import inteiro e limpa o staging;
- nenhum código é executado: não há subprocess, browser, Node ou eval;
- nenhuma TTS/narration é gerada — áudio chega pronto e é copiado byte-a-byte.

O resultado são descritores neutros (ImportedScene); a conversão para
ProjectScene e a persistência são responsabilidade de camadas superiores.
Nenhum campo do package controla o destino — destination_root vem do caller.
"""

import hashlib
import json
import math
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from slide_project.validator import MAX_SCENES
from slide_render.media_probe import probe_media
from utils.path_security import is_path_inside


# ── Contrato ────────────────────────────────────────────────────────

MANIFEST_NAME = "manifest.json"
PACKAGE_FORMAT = "AnimatedScenePackage"
PACKAGE_VERSION = 1            # constante do contrato v1 — congelado
PACKAGE_VERSION_V2 = 2         # v2 = v1 + bloco narration opcional por cena
PACKAGE_MAX_VERSION = 2        # maior versão aceita pelo importer
MAX_MANIFEST_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_PRODUCER_LEN = 128
MAX_SCENE_ID_LEN = 64
MAX_TITLE_LEN = 200
SCENES_DIRNAME = "scenes"
NARRATION_DIRNAME = "narration"
VIDEO_EXTENSION = ".mp4"

# Narração v2: sufixos contratuais e extensões de áudio aceitas pelo
# package (não é a lista do produto — é o contrato do pacote).
PACKAGE_AUDIO_EXTENSIONS = {"wav", "mp3", "m4a", "aac", "ogg", "flac"}
TIMING_SUFFIX = ".timing.json"
ATTACHMENT_SUFFIX = ".attachment.json"
AUDIO_MARKER = ".audio."
NARRATION_INDEX_NAME = "narration-index.json"

# Espelho dos limites de ASMNarrationTiming/AudioAttachment v1 (TS).
MAX_NARRATION_JSON_BYTES = 256 * 1024
MAX_NARRATION_DURATION_MS = 3_600_000
MAX_NARRATION_SEGMENTS = 2000
MAX_NARRATION_WORDS_PER_SEGMENT = 200
MAX_NARRATION_TEXT_CHARS = 1000
MAX_NARRATION_WORD_CHARS = 200
NARRATION_SOURCES = ("manual", "tts", "forced_alignment", "imported")

# Tolerâncias de duração (documentadas):
#  - áudio ↔ timing: política ASMNarrationAudioAttachment (100 ms);
#  - áudio reprobeado ↔ attachment.duration_ms: jitter de arredondamento
#    de ms entre builds de ffprobe (≤ 2 ms);
#  - vídeo ↔ (lead + timing + tail): um frame real + 1 ms.
AUDIO_DURATION_TOLERANCE_MS = 100
AUDIO_PROBE_TOLERANCE_MS = 2
VIDEO_FRAME_SLACK_MS = 1

_TOP_KEYS = {"format", "version", "producer", "scenes"}
_SCENE_KEYS = {"id", "video", "title"}
_SCENE_KEYS_V2 = _SCENE_KEYS | {"narration"}
_NARRATION_KEYS = {"audio", "timing", "attachment",
                   "lead_in_ms", "tail_hold_ms"}
_NARRATION_REQUIRED = {"audio", "timing", "attachment"}
_TIMING_KEYS = {"format", "version", "scene_id", "duration_ms",
                "language", "source", "segments"}
_SEGMENT_KEYS = {"id", "start_ms", "end_ms", "text", "words"}
_WORD_KEYS = {"text", "start_ms", "end_ms"}
_ATTACHMENT_KEYS = {"format", "version", "scene_id", "narration_sha256",
                    "audio_sha256", "duration_ms", "media"}
_MEDIA_KEYS = {"container", "codec", "sample_rate_hz", "channels"}
_SCENE_ID_RE = re.compile(r"[A-Za-z0-9_.\-]+")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_LANGUAGE_RE = re.compile(r"[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8}){0,3}")
_CONTAINER_RE = re.compile(r"[a-z0-9_,]+")
_CODEC_RE = re.compile(r"[a-z0-9_]+")


# ── Erros ───────────────────────────────────────────────────────────

class ScenePackageError(Exception):
    """Erro base do importer de AnimatedScenePackage."""


class ScenePackageValidationError(ScenePackageError):
    """Manifest/schema inválido."""


class ScenePackageVersionError(ScenePackageValidationError):
    """Versão ausente, inválida ou futura."""


class ScenePackageSecurityError(ScenePackageError):
    """Path traversal, symlink escape ou caminho perigoso."""


class ScenePackageMediaError(ScenePackageError):
    """Arquivo de mídia ausente, vazio, corrompido ou inválido."""


# ── Descritores ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class ImportedScene:
    """Descritor neutro de uma cena importada (não é ProjectScene)."""

    source_id: str
    source_video_path: str
    imported_video_path: str
    original_name: str
    title: Optional[str]
    duration_sec: float
    width: int
    height: int
    has_audio: bool
    # v2 — narração importada (None em cenas visuais-only e em v1)
    narration_audio_path: Optional[str] = None
    narration_timing_path: Optional[str] = None
    narration_attachment_path: Optional[str] = None
    narration_audio_sha256: Optional[str] = None
    narration_timing_sha256: Optional[str] = None
    narration_duration_ms: Optional[int] = None
    narration_audio_duration_ms: Optional[int] = None
    narration_lead_in_ms: Optional[int] = None
    narration_tail_hold_ms: Optional[int] = None


@dataclass(frozen=True)
class ScenePackageImportResult:
    """Resultado de import_scene_package — metadata efêmera."""

    format: str
    version: int
    producer: Optional[str]
    import_dir: str
    scenes: List[ImportedScene] = field(default_factory=list)


@dataclass(frozen=True)
class _ValidatedNarration:
    """Bloco narration validado de uma cena v2 (pré-cópia)."""

    audio_rel: str
    timing_rel: str
    attachment_rel: str
    audio_abs: str
    timing_abs: str
    attachment_abs: str
    audio_sha256: str
    timing_sha256: str
    duration_ms: int        # domínio de narração (timing.duration_ms)
    audio_duration_ms: int  # duração real probeada
    lead_in_ms: int
    tail_hold_ms: int


@dataclass(frozen=True)
class _ValidatedScene:
    """Entrada validada do manifest antes da cópia."""

    scene_id: str
    video_rel: str
    title: Optional[str]
    source_abs: str
    probe: Dict[str, Any]
    narration: Optional[_ValidatedNarration] = None


@dataclass(frozen=True)
class ScenePackageInspection:
    """Resultado read-only de inspect_scene_package."""

    package_root: str
    format: str
    version: int
    producer: Optional[str]
    scene_count: int
    scenes: List[Dict[str, Any]]


# ── Validação de manifest ───────────────────────────────────────────

def _load_manifest(package_root: str) -> Dict[str, Any]:
    """Lê e parseia o manifest — UMA única leitura por operação.

    O manifest está dentro da trust boundary do package: symlink/reparse
    é rejeitado, o realpath precisa permanecer dentro do root e a
    leitura é bounded (autoridade = len(raw), não o stat prévio).
    """
    candidate = os.path.join(package_root, MANIFEST_NAME)
    try:
        exists = os.path.exists(candidate)
        is_file = os.path.isfile(candidate)
        is_link = os.path.islink(candidate)
    except OSError as exc:
        raise ScenePackageValidationError(
            f"Não foi possível acessar {MANIFEST_NAME}: {exc}"
        )
    if not exists:
        raise ScenePackageValidationError(
            f"Manifest não encontrado: {MANIFEST_NAME} na raiz do package."
        )
    if not is_file:
        raise ScenePackageValidationError(
            f"{MANIFEST_NAME} não é um arquivo."
        )
    if is_link:
        raise ScenePackageSecurityError(
            f"{MANIFEST_NAME} é symlink/reparse — manifest deve ser um "
            f"arquivo físico na raiz do package."
        )
    real = os.path.realpath(candidate)
    if not is_path_inside(real, package_root):
        raise ScenePackageSecurityError(
            f"{MANIFEST_NAME} resolve fora do package root."
        )
    try:
        with open(candidate, "rb") as fh:
            raw = fh.read(MAX_MANIFEST_BYTES + 1)
    except OSError as exc:
        raise ScenePackageValidationError(
            f"{MANIFEST_NAME} não pôde ser lido: {exc}"
        )
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ScenePackageValidationError(
            f"{MANIFEST_NAME} excede o limite de {MAX_MANIFEST_BYTES} bytes "
            f"({len(raw)} bytes lidos)."
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ScenePackageValidationError(
            f"{MANIFEST_NAME} não é UTF-8 válido: {exc}"
        )
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ScenePackageValidationError(
            f"{MANIFEST_NAME} não é JSON válido: {exc}"
        )
    if not isinstance(data, dict):
        raise ScenePackageValidationError(
            f"{MANIFEST_NAME}: top-level deve ser um objeto JSON."
        )
    return data


def _validate_manifest(data: Dict[str, Any]) -> Dict[str, Any]:
    unknown = set(data.keys()) - _TOP_KEYS
    if unknown:
        raise ScenePackageValidationError(
            f"{MANIFEST_NAME}: chaves não suportadas em v1: "
            f"{sorted(unknown)}."
        )

    fmt = data.get("format")
    if fmt != PACKAGE_FORMAT:
        raise ScenePackageValidationError(
            f"format inválido: {fmt!r}. Esperado: {PACKAGE_FORMAT!r}."
        )

    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise ScenePackageVersionError(
            f"version deve ser um inteiro. Recebido: {version!r}."
        )
    if version <= 0:
        raise ScenePackageVersionError(
            f"version deve ser positiva. Recebido: {version}."
        )
    if version > PACKAGE_MAX_VERSION:
        raise ScenePackageVersionError(
            f"AnimatedScenePackage v{version} é uma versão futura "
            f"(máximo suportado: v{PACKAGE_MAX_VERSION})."
        )

    producer = data.get("producer")
    if producer is not None:
        if not isinstance(producer, str):
            raise ScenePackageValidationError(
                f"producer deve ser string. Recebido: {type(producer).__name__}."
            )
        producer = producer.strip()
        if not 1 <= len(producer) <= MAX_PRODUCER_LEN:
            raise ScenePackageValidationError(
                f"producer deve ter 1–{MAX_PRODUCER_LEN} caracteres."
            )

    scenes = data.get("scenes")
    if not isinstance(scenes, list):
        raise ScenePackageValidationError("scenes deve ser uma lista.")
    if not scenes:
        raise ScenePackageValidationError("scenes não pode ser vazia.")
    if len(scenes) > MAX_SCENES:
        raise ScenePackageValidationError(
            f"Máximo de {MAX_SCENES} cenas excedido ({len(scenes)})."
        )

    return {"format": fmt, "version": version,
            "producer": producer, "scenes": scenes}


# ── JSON canônico (espelho de src/narration/canonical.ts do Scene Engine) ──
#
# stableStringify TS: chaves de objeto ordenadas (UTF-16 code units; as
# chaves destes contratos são ASCII, então equivale a code points),
# ordem de array preservada, JSON.stringify por valor. Reproduzido aqui
# para verificar attachment.narration_sha256 sem depender de Node.

def _stable_stringify(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        # JSON.stringify(integral float) → inteiro; demais → repr curta.
        if value.is_integer():
            return str(int(value))
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(_stable_stringify(v) for v in value) + "]"
    if isinstance(value, dict):
        keys = sorted(value.keys())
        return "{" + ",".join(
            json.dumps(k) + ":" + _stable_stringify(value[k])
            for k in keys) + "}"
    raise ScenePackageValidationError(
        f"Valor não serializável em documento de narração: "
        f"{type(value).__name__}."
    )


def _canonical_sha256(doc: Dict[str, Any]) -> str:
    return hashlib.sha256(_stable_stringify(doc).encode("utf-8")).hexdigest()


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# ── Validação de cena / path ────────────────────────────────────────

def _validate_scene_id(value: Any, index: int) -> str:
    if not isinstance(value, str):
        raise ScenePackageValidationError(
            f"Cena {index + 1}: id deve ser string."
        )
    scene_id = value.strip()
    if (not scene_id or len(scene_id) > MAX_SCENE_ID_LEN
            or not _SCENE_ID_RE.fullmatch(scene_id)
            or not scene_id.strip(".")):
        raise ScenePackageValidationError(
            f"Cena {index + 1}: id inválido {value!r} "
            f"(1–{MAX_SCENE_ID_LEN} chars, [A-Za-z0-9_.-])."
        )
    return scene_id


def _resolve_video_path(video_rel: str, package_root: str,
                        index: int) -> str:
    """Valida o path POSIX do manifest e resolve dentro do package root."""
    if "\\" in video_rel:
        raise ScenePackageSecurityError(
            f"Cena {index + 1}: video usa '\\' — paths POSIX com '/' apenas: "
            f"{video_rel!r}."
        )
    if ":" in video_rel or "\0" in video_rel:
        raise ScenePackageSecurityError(
            f"Cena {index + 1}: video contém caractere proibido "
            f"(drive/protocolo/dispositivo): {video_rel!r}."
        )
    if video_rel.startswith("/") or video_rel.startswith("//"):
        raise ScenePackageSecurityError(
            f"Cena {index + 1}: video deve ser relativo: {video_rel!r}."
        )

    parts = tuple(p for p in video_rel.split("/") if p not in ("", "."))
    if not parts or any(p == ".." for p in parts):
        raise ScenePackageSecurityError(
            f"Cena {index + 1}: path traversal em video: {video_rel!r}."
        )
    if parts[0] != SCENES_DIRNAME or len(parts) < 2:
        raise ScenePackageSecurityError(
            f"Cena {index + 1}: video deve estar sob '{SCENES_DIRNAME}/': "
            f"{video_rel!r}."
        )
    filename = parts[-1]
    if not filename.lower().endswith(VIDEO_EXTENSION):
        raise ScenePackageValidationError(
            f"Cena {index + 1}: apenas arquivos {VIDEO_EXTENSION} são aceitos: "
            f"{video_rel!r}."
        )

    abs_path = os.path.join(package_root, *parts)
    real = os.path.realpath(abs_path)
    if not is_path_inside(real, package_root):
        raise ScenePackageSecurityError(
            f"Cena {index + 1}: video resolve fora do package "
            f"(traversal/symlink): {video_rel!r}."
        )
    if not os.path.exists(real):
        raise ScenePackageMediaError(
            f"Cena {index + 1}: vídeo não encontrado: {video_rel!r}."
        )
    if not os.path.isfile(real):
        raise ScenePackageMediaError(
            f"Cena {index + 1}: vídeo não é um arquivo: {video_rel!r}."
        )
    if os.path.getsize(real) == 0:
        raise ScenePackageMediaError(
            f"Cena {index + 1}: vídeo vazio: {video_rel!r}."
        )
    return real


def _probe_video(path: str, index: int, stage: str) -> Dict[str, Any]:
    try:
        probe = probe_media(path)
    except Exception as exc:
        raise ScenePackageMediaError(
            f"Cena {index + 1}: probe falhou ({stage}): {exc}"
        )
    if (not probe.get("video_codec") or probe.get("duration_sec", 0) <= 0
            or probe.get("width", 0) <= 0 or probe.get("height", 0) <= 0):
        raise ScenePackageMediaError(
            f"Cena {index + 1}: vídeo inválido ({stage}) — sem stream de "
            f"vídeo utilizável: {path!r}."
        )
    return probe


def _resolve_narration_path(rel: Any, kind: str, stem: str,
                            package_root: str, index: int) -> str:
    """Valida path POSIX de recurso de narração sob ``narration/``.

    O filename deve seguir o sufixo contratual do tipo e o stem do vídeo
    da cena — a associação cena↔narração é inequívoca por convenção.
    """
    ctx = f"Cena {index + 1}: "
    if not isinstance(rel, str) or not rel.strip():
        raise ScenePackageValidationError(
            f"{ctx}narration.{kind} deve ser um path POSIX relativo."
        )
    rel = rel.strip()
    if "\\" in rel:
        raise ScenePackageSecurityError(
            f"{ctx}narration.{kind} usa '\\' — paths POSIX com '/' apenas: "
            f"{rel!r}."
        )
    if ":" in rel or "\0" in rel:
        raise ScenePackageSecurityError(
            f"{ctx}narration.{kind} contém caractere proibido: {rel!r}."
        )
    if rel.startswith("/") or rel.startswith("//"):
        raise ScenePackageSecurityError(
            f"{ctx}narration.{kind} deve ser relativo: {rel!r}."
        )
    parts = tuple(p for p in rel.split("/") if p not in ("", "."))
    if not parts or any(p == ".." for p in parts):
        raise ScenePackageSecurityError(
            f"{ctx}path traversal em narration.{kind}: {rel!r}."
        )
    if parts[0] != NARRATION_DIRNAME or len(parts) != 2:
        raise ScenePackageSecurityError(
            f"{ctx}narration.{kind} deve estar sob '{NARRATION_DIRNAME}/': "
            f"{rel!r}."
        )
    filename = parts[-1]
    if kind == "audio":
        base = f"{stem}{AUDIO_MARKER}"
        ok = (filename.startswith(base)
              and filename[len(base):].lower() in PACKAGE_AUDIO_EXTENSIONS)
    else:
        suffix = TIMING_SUFFIX if kind == "timing" else ATTACHMENT_SUFFIX
        ok = filename == f"{stem}{suffix}"
    if not ok:
        raise ScenePackageValidationError(
            f"{ctx}narration.{kind} com nome fora do contrato "
            f"(esperado stem {stem!r}): {rel!r}."
        )
    abs_path = os.path.join(package_root, *parts)
    real = os.path.realpath(abs_path)
    if not is_path_inside(real, package_root):
        raise ScenePackageSecurityError(
            f"{ctx}narration.{kind} resolve fora do package "
            f"(traversal/symlink): {rel!r}."
        )
    if not os.path.exists(real):
        raise ScenePackageMediaError(
            f"{ctx}narration.{kind} não encontrado: {rel!r}."
        )
    if not os.path.isfile(real):
        raise ScenePackageMediaError(
            f"{ctx}narration.{kind} não é um arquivo: {rel!r}."
        )
    if os.path.getsize(real) == 0:
        raise ScenePackageMediaError(
            f"{ctx}narration.{kind} vazio: {rel!r}."
        )
    return real


def _load_narration_json(path: str, kind: str, index: int) -> Dict[str, Any]:
    """Leitura bounded + parse de timing/attachment JSON."""
    ctx = f"Cena {index + 1}: "
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_NARRATION_JSON_BYTES + 1)
    except OSError as exc:
        raise ScenePackageMediaError(
            f"{ctx}narration.{kind} não pôde ser lido: {exc}"
        )
    if len(raw) > MAX_NARRATION_JSON_BYTES:
        raise ScenePackageValidationError(
            f"{ctx}narration.{kind} excede "
            f"{MAX_NARRATION_JSON_BYTES} bytes."
        )
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ScenePackageValidationError(
            f"{ctx}narration.{kind} não é JSON UTF-8 válido: {exc}"
        )
    if not isinstance(data, dict):
        raise ScenePackageValidationError(
            f"{ctx}narration.{kind} deve ser um objeto JSON."
        )
    return data


def _int_ms(value: Any, ctx: str, field_name: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ScenePackageValidationError(
            f"{ctx}{field_name} deve ser inteiro."
        )
    if not (lo <= value <= hi):
        raise ScenePackageValidationError(
            f"{ctx}{field_name} fora do limite [{lo},{hi}]."
        )
    return value


def _validate_timing_doc(data: Dict[str, Any], scene_id: str,
                         index: int) -> Dict[str, Any]:
    """Espelho Python de validateNarrationTiming (ASMNarrationTiming v1)."""
    ctx = f"Cena {index + 1}: narration.timing "
    unknown = set(data.keys()) - _TIMING_KEYS
    if unknown:
        raise ScenePackageValidationError(
            f"{ctx}chaves não suportadas: {sorted(unknown)}."
        )
    if data.get("format") != "ASMNarrationTiming":
        raise ScenePackageValidationError(
            f"{ctx}format inválido: {data.get('format')!r}."
        )
    if data.get("version") != 1:
        raise ScenePackageValidationError(
            f"{ctx}version deve ser 1. Recebido: {data.get('version')!r}."
        )
    if data.get("scene_id") != scene_id:
        raise ScenePackageValidationError(
            f"{ctx}scene_id {data.get('scene_id')!r} não corresponde à "
            f"cena {scene_id!r}."
        )
    duration = _int_ms(data.get("duration_ms"), ctx, "duration_ms",
                       1, MAX_NARRATION_DURATION_MS)
    language = data.get("language")
    if language is not None and (
            not isinstance(language, str)
            or not 2 <= len(language) <= 35
            or not _LANGUAGE_RE.fullmatch(language)):
        raise ScenePackageValidationError(f"{ctx}language inválido.")
    source = data.get("source")
    if source is not None and source not in NARRATION_SOURCES:
        raise ScenePackageValidationError(
            f"{ctx}source inválido: {source!r}."
        )
    segments = data.get("segments")
    if not isinstance(segments, list) or not 1 <= len(segments) <= MAX_NARRATION_SEGMENTS:
        raise ScenePackageValidationError(
            f"{ctx}segments deve ser lista de 1 a {MAX_NARRATION_SEGMENTS}."
        )
    ids: set = set()
    prev = None
    for si, seg in enumerate(segments):
        sp = f"{ctx}segments[{si}] "
        if not isinstance(seg, dict):
            raise ScenePackageValidationError(f"{sp}deve ser objeto.")
        unknown_s = set(seg.keys()) - _SEGMENT_KEYS
        if unknown_s:
            raise ScenePackageValidationError(
                f"{sp}chaves não suportadas: {sorted(unknown_s)}.")
        sid = seg.get("id")
        if (not isinstance(sid, str) or not sid
                or len(sid) > MAX_SCENE_ID_LEN or not _SCENE_ID_RE.fullmatch(sid)):
            raise ScenePackageValidationError(f"{sp}id inválido.")
        if sid in ids:
            raise ScenePackageValidationError(f"{sp}id duplicado {sid!r}.")
        ids.add(sid)
        start = _int_ms(seg.get("start_ms"), sp, "start_ms", 0, 2**53 - 1)
        end = _int_ms(seg.get("end_ms"), sp, "end_ms", 0, 2**53 - 1)
        if end <= start:
            raise ScenePackageValidationError(
                f"{sp}intervalo vazio ou invertido [{start},{end}].")
        if end > duration or start < 0:
            raise ScenePackageValidationError(
                f"{sp}[{start},{end}] fora de [0,{duration}].")
        if prev is not None:
            if start < prev[0]:
                raise ScenePackageValidationError(
                    f"{sp}fora de ordem crescente.")
            if start < prev[1]:
                raise ScenePackageValidationError(
                    f"{sp}sobrepõe segmento anterior.")
        prev = (start, end)
        text = seg.get("text")
        if text is not None and (not isinstance(text, str)
                                 or not text.strip()
                                 or len(text) > MAX_NARRATION_TEXT_CHARS):
            raise ScenePackageValidationError(f"{sp}text inválido.")
        words = seg.get("words")
        if words is not None:
            if (not isinstance(words, list)
                    or not 1 <= len(words) <= MAX_NARRATION_WORDS_PER_SEGMENT):
                raise ScenePackageValidationError(
                    f"{sp}words deve ser lista de 1 a "
                    f"{MAX_NARRATION_WORDS_PER_SEGMENT}.")
            prev_w = None
            for wi, w in enumerate(words):
                wp = f"{sp}words[{wi}] "
                if not isinstance(w, dict) or set(w.keys()) != _WORD_KEYS:
                    raise ScenePackageValidationError(
                        f"{wp}chaves devem ser exatamente "
                        f"{sorted(_WORD_KEYS)}.")
                wtext = w.get("text")
                if (not isinstance(wtext, str) or not wtext.strip()
                        or len(wtext) > MAX_NARRATION_WORD_CHARS):
                    raise ScenePackageValidationError(f"{wp}text inválido.")
                ws = _int_ms(w.get("start_ms"), wp, "start_ms", 0, 2**53 - 1)
                we = _int_ms(w.get("end_ms"), wp, "end_ms", 0, 2**53 - 1)
                if we <= ws or ws < start or we > end:
                    raise ScenePackageValidationError(
                        f"{wp}[{ws},{we}] fora do segmento [{start},{end}].")
                if prev_w is not None:
                    if ws < prev_w[0]:
                        raise ScenePackageValidationError(
                            f"{wp}fora de ordem crescente.")
                    if ws < prev_w[1]:
                        raise ScenePackageValidationError(
                            f"{wp}sobrepõe palavra anterior.")
                prev_w = (ws, we)
    return data


def _validate_attachment_doc(data: Dict[str, Any], scene_id: str,
                             index: int) -> Dict[str, Any]:
    """Espelho Python de validateNarrationAudioAttachment (v1)."""
    ctx = f"Cena {index + 1}: narration.attachment "
    unknown = set(data.keys()) - _ATTACHMENT_KEYS
    if unknown:
        raise ScenePackageValidationError(
            f"{ctx}chaves não suportadas: {sorted(unknown)}.")
    if data.get("format") != "ASMNarrationAudioAttachment":
        raise ScenePackageValidationError(
            f"{ctx}format inválido: {data.get('format')!r}.")
    if data.get("version") != 1:
        raise ScenePackageValidationError(
            f"{ctx}version deve ser 1. Recebido: {data.get('version')!r}.")
    if data.get("scene_id") != scene_id:
        raise ScenePackageValidationError(
            f"{ctx}scene_id {data.get('scene_id')!r} não corresponde à "
            f"cena {scene_id!r}.")
    for field_name in ("narration_sha256", "audio_sha256"):
        v = data.get(field_name)
        if not isinstance(v, str) or not _SHA256_RE.fullmatch(v):
            raise ScenePackageValidationError(
                f"{ctx}{field_name} deve ser SHA-256 hex (64 chars).")
    _int_ms(data.get("duration_ms"), ctx, "duration_ms",
            1, MAX_NARRATION_DURATION_MS)
    media = data.get("media")
    if not isinstance(media, dict) or set(media.keys()) != _MEDIA_KEYS:
        raise ScenePackageValidationError(
            f"{ctx}media deve conter exatamente {sorted(_MEDIA_KEYS)}.")
    container = media.get("container")
    if (not isinstance(container, str) or not 1 <= len(container) <= 128
            or not _CONTAINER_RE.fullmatch(container)):
        raise ScenePackageValidationError(f"{ctx}media.container inválido.")
    codec = media.get("codec")
    if (not isinstance(codec, str) or not 1 <= len(codec) <= 64
            or not _CODEC_RE.fullmatch(codec)):
        raise ScenePackageValidationError(f"{ctx}media.codec inválido.")
    _int_ms(media.get("sample_rate_hz"), ctx, "media.sample_rate_hz",
            1, 384000)
    _int_ms(media.get("channels"), ctx, "media.channels", 1, 32)
    return data


def _probe_narration_audio(path: str, index: int,
                           stage: str) -> Dict[str, Any]:
    try:
        probe = probe_media(path)
    except Exception as exc:
        raise ScenePackageMediaError(
            f"Cena {index + 1}: probe de áudio falhou ({stage}): {exc}"
        )
    if not probe.get("has_audio") or probe.get("audio_duration_sec", 0) <= 0:
        raise ScenePackageMediaError(
            f"Cena {index + 1}: áudio de narração inválido ({stage}) — "
            f"sem stream de áudio utilizável."
        )
    return probe


def _validate_narration(raw: Any, scene_id: str, stem: str,
                        video_probe: Dict[str, Any],
                        package_root: str, index: int,
                        seen_paths: set) -> _ValidatedNarration:
    """Valida o bloco narration de uma cena v2 — schema, paths, hashes e
    durações — antes de qualquer cópia."""
    ctx = f"Cena {index + 1}: "
    if not isinstance(raw, dict):
        raise ScenePackageValidationError(
            f"{ctx}narration deve ser um objeto.")
    unknown = set(raw.keys()) - _NARRATION_KEYS
    if unknown:
        raise ScenePackageValidationError(
            f"{ctx}narration: chaves não suportadas: {sorted(unknown)}.")
    missing = _NARRATION_REQUIRED - set(raw.keys())
    if missing:
        raise ScenePackageValidationError(
            f"{ctx}narration: campos ausentes: {sorted(missing)}.")
    lead_in = raw.get("lead_in_ms", 0)
    tail_hold = raw.get("tail_hold_ms", 0)
    lead_in = _int_ms(lead_in, ctx, "narration.lead_in_ms",
                      0, MAX_NARRATION_DURATION_MS)
    tail_hold = _int_ms(tail_hold, ctx, "narration.tail_hold_ms",
                        0, MAX_NARRATION_DURATION_MS)

    audio_abs = _resolve_narration_path(
        raw.get("audio"), "audio", stem, package_root, index)
    timing_abs = _resolve_narration_path(
        raw.get("timing"), "timing", stem, package_root, index)
    attachment_abs = _resolve_narration_path(
        raw.get("attachment"), "attachment", stem, package_root, index)
    for p in (audio_abs, timing_abs, attachment_abs):
        if p in seen_paths:
            raise ScenePackageValidationError(
                f"{ctx}recurso de narração duplicado.")
        seen_paths.add(p)

    timing = _validate_timing_doc(
        _load_narration_json(timing_abs, "timing", index), scene_id, index)
    attachment = _validate_attachment_doc(
        _load_narration_json(attachment_abs, "attachment", index),
        scene_id, index)

    timing_sha = _canonical_sha256(timing)
    if attachment["narration_sha256"] != timing_sha:
        raise ScenePackageValidationError(
            f"{ctx}attachment.narration_sha256 não corresponde ao "
            f"timing desta cena."
        )
    audio_sha = _sha256_file(audio_abs)
    if attachment["audio_sha256"] != audio_sha:
        raise ScenePackageValidationError(
            f"{ctx}attachment.audio_sha256 não corresponde aos bytes "
            f"do áudio desta cena."
        )

    probe = _probe_narration_audio(audio_abs, index, "source")
    audio_ms = int(math.floor(probe["audio_duration_sec"] * 1000 + 0.5))
    if abs(audio_ms - attachment["duration_ms"]) > AUDIO_PROBE_TOLERANCE_MS:
        raise ScenePackageMediaError(
            f"{ctx}duração de áudio probeada ({audio_ms} ms) difere do "
            f"attachment ({attachment['duration_ms']} ms)."
        )
    if abs(audio_ms - timing["duration_ms"]) > AUDIO_DURATION_TOLERANCE_MS:
        raise ScenePackageMediaError(
            f"{ctx}áudio ({audio_ms} ms) fora da tolerância do domínio "
            f"de narração ({timing['duration_ms']} ms)."
        )
    media = attachment["media"]
    if (probe.get("format_name") != media["container"]
            or probe.get("audio_codec") != media["codec"]
            or probe.get("audio_sample_rate_hz") != media["sample_rate_hz"]
            or probe.get("audio_channels") != media["channels"]):
        raise ScenePackageMediaError(
            f"{ctx}metadados de mídia do áudio diferem do attachment."
        )

    # Vídeo ↔ narração: duração esperada = lead + domínio + tail;
    # tolerância = um frame real do vídeo + 1 ms (quantização final).
    fps = video_probe.get("fps") or 30.0
    tolerance_ms = math.ceil(1000.0 / fps) + VIDEO_FRAME_SLACK_MS
    video_ms = int(math.floor(
        (video_probe.get("video_duration_sec")
         or video_probe.get("duration_sec") or 0.0) * 1000 + 0.5))
    expected_ms = lead_in + timing["duration_ms"] + tail_hold
    if abs(video_ms - expected_ms) > tolerance_ms:
        raise ScenePackageMediaError(
            f"{ctx}duração do vídeo ({video_ms} ms) difere do domínio "
            f"narrado esperado ({expected_ms} ms) além de {tolerance_ms} ms."
        )

    return _ValidatedNarration(
        audio_rel=raw["audio"].strip(),
        timing_rel=raw["timing"].strip(),
        attachment_rel=raw["attachment"].strip(),
        audio_abs=audio_abs, timing_abs=timing_abs,
        attachment_abs=attachment_abs,
        audio_sha256=audio_sha, timing_sha256=timing_sha,
        duration_ms=timing["duration_ms"],
        audio_duration_ms=audio_ms,
        lead_in_ms=lead_in, tail_hold_ms=tail_hold,
    )


def _validate_scene(entry: Any, index: int, package_root: str,
                    seen_ids: set, seen_paths: set,
                    version: int) -> _ValidatedScene:
    if not isinstance(entry, dict):
        raise ScenePackageValidationError(
            f"Cena {index + 1}: entrada deve ser um objeto."
        )
    allowed = _SCENE_KEYS_V2 if version >= PACKAGE_VERSION_V2 else _SCENE_KEYS
    unknown = set(entry.keys()) - allowed
    if unknown:
        raise ScenePackageValidationError(
            f"Cena {index + 1}: chaves não suportadas em v{version}: "
            f"{sorted(unknown)}."
        )

    scene_id = _validate_scene_id(entry.get("id"), index)
    if scene_id in seen_ids:
        raise ScenePackageValidationError(
            f"Cena {index + 1}: id duplicado: {scene_id!r}."
        )
    seen_ids.add(scene_id)

    video = entry.get("video")
    if not isinstance(video, str) or not video.strip():
        raise ScenePackageValidationError(
            f"Cena {index + 1}: video deve ser um path POSIX relativo."
        )
    video_rel = video.strip()

    title = entry.get("title")
    if title is not None:
        if not isinstance(title, str):
            raise ScenePackageValidationError(
                f"Cena {index + 1}: title deve ser string."
            )
        title = title.strip() or None
        if title is not None and len(title) > MAX_TITLE_LEN:
            raise ScenePackageValidationError(
                f"Cena {index + 1}: title excede {MAX_TITLE_LEN} caracteres."
            )

    source_abs = _resolve_video_path(video_rel, package_root, index)
    if source_abs in seen_paths:
        raise ScenePackageValidationError(
            f"Cena {index + 1}: video duplicado: {video_rel!r}."
        )
    seen_paths.add(source_abs)

    probe = _probe_video(source_abs, index, "source")
    narration = None
    if version >= PACKAGE_VERSION_V2 and entry.get("narration") is not None:
        stem = video_rel.rsplit("/", 1)[-1][:-len(VIDEO_EXTENSION)]
        narration = _validate_narration(
            entry.get("narration"), scene_id, stem, probe,
            package_root, index, seen_paths)
    return _ValidatedScene(
        scene_id=scene_id, video_rel=video_rel, title=title,
        source_abs=source_abs, probe=probe, narration=narration,
    )


# ── Entrada ─────────────────────────────────────────────────────────

def _check_package_root(package_root: str) -> str:
    try:
        root = os.path.realpath(package_root)
        exists = os.path.exists(root)
        is_dir = os.path.isdir(root)
    except OSError as exc:
        raise ScenePackageValidationError(
            f"Package root inacessível: {package_root!r}: {exc}"
        )
    if not exists:
        raise ScenePackageValidationError(
            f"Package root não encontrado: {package_root!r}."
        )
    if not is_dir:
        if root.lower().endswith(".zip"):
            raise ScenePackageValidationError(
                "ZIP não suportado no AnimatedScenePackage. "
                "Use um diretório."
            )
        raise ScenePackageValidationError(
            f"Package root deve ser um diretório: {package_root!r}."
        )
    return root


def _validate_package(package_root: str,
                      manifest: Dict[str, Any]) -> List[_ValidatedScene]:
    """Valida paths + probe de cada vídeo sobre UM snapshot do manifest."""
    seen_ids: set = set()
    seen_paths: set = set()
    return [
        _validate_scene(entry, i, package_root, seen_ids, seen_paths,
                        manifest["version"])
        for i, entry in enumerate(manifest["scenes"])
    ]


def inspect_scene_package(package_root: str) -> ScenePackageInspection:
    """
    Inspeção read-only: valida manifest, paths e faz probe dos vídeos.

    Não copia nada e não cria arquivos. Arquivos extras no package
    (HTML/JS/exe/MP4s não referenciados) são ignorados.
    """
    root = _check_package_root(package_root)
    data = _load_manifest(root)
    manifest = _validate_manifest(data)
    validated = _validate_package(root, manifest)
    return ScenePackageInspection(
        package_root=root,
        format=manifest["format"],
        version=manifest["version"],
        producer=manifest["producer"],
        scene_count=len(validated),
        scenes=[
            {
                "id": s.scene_id,
                "video": s.video_rel,
                "title": s.title,
                "duration_sec": s.probe["duration_sec"],
                "width": s.probe["width"],
                "height": s.probe["height"],
                "has_audio": s.probe["has_audio"],
                "narration": s.narration is not None,
                **({
                    "audio": s.narration.audio_rel,
                    "timing": s.narration.timing_rel,
                    "attachment": s.narration.attachment_rel,
                    "narration_duration_ms": s.narration.duration_ms,
                    "audio_duration_ms": s.narration.audio_duration_ms,
                    "audio_sha256": s.narration.audio_sha256,
                    "timing_sha256": s.narration.timing_sha256,
                } if s.narration else {}),
            }
            for s in validated
        ],
    )


# ── Import ──────────────────────────────────────────────────────────

def import_scene_package(
    package_root: str,
    destination_root: str,
) -> ScenePackageImportResult:
    """
    Importa um AnimatedScenePackage para `destination_root` (trusted caller).

    All-or-nothing: copia para staging ``.tmp-<uuid>/``, re-probeia cada
    cópia (defesa TOCTOU) e promove a pasta via rename. Em qualquer erro,
    o staging é removido e nada fica no destino.
    """
    if not isinstance(destination_root, str) or not destination_root.strip():
        raise ScenePackageValidationError(
            "destination_root é obrigatório e controlado pelo chamador."
        )
    root = _check_package_root(package_root)
    data = _load_manifest(root)
    manifest = _validate_manifest(data)
    validated = _validate_package(root, manifest)

    dest_root = os.path.realpath(destination_root)
    os.makedirs(dest_root, exist_ok=True)

    import_id = uuid.uuid4().hex
    staging = os.path.join(dest_root, f".tmp-{import_id}")
    final_dir = os.path.join(dest_root, import_id)

    os.makedirs(staging)
    try:
        copied: List[tuple] = []  # (validated_scene, dest_name, probe, narration_dest)
        for i, s in enumerate(validated):
            # TOCTOU: revalida containment imediatamente antes de copiar —
            # um reparse criado após o probe do source é rejeitado aqui.
            real_now = os.path.realpath(s.source_abs)
            if real_now != s.source_abs or not is_path_inside(real_now, root):
                raise ScenePackageSecurityError(
                    f"Cena {i + 1}: vídeo mudou de alvo durante o import "
                    f"(reparse): {s.video_rel!r}."
                )
            dest_stem = uuid.uuid4().hex
            dest_name = f"{dest_stem}.mp4"
            dest_path = os.path.join(staging, dest_name)
            shutil.copy2(s.source_abs, dest_path)
            probe = _probe_video(dest_path, i, "copy")

            narration_dest = None
            if s.narration is not None:
                n = s.narration
                narration_dest = {}
                for kind, src_abs, suffix in (
                        ("audio", n.audio_abs,
                         f"{AUDIO_MARKER}{n.audio_rel.rsplit('.', 1)[-1].lower()}"),
                        ("timing", n.timing_abs, TIMING_SUFFIX),
                        ("attachment", n.attachment_abs, ATTACHMENT_SUFFIX)):
                    # TOCTOU: mesmo re-check de containment antes da cópia.
                    rn = os.path.realpath(src_abs)
                    if rn != src_abs or not is_path_inside(rn, root):
                        raise ScenePackageSecurityError(
                            f"Cena {i + 1}: narration.{kind} mudou de alvo "
                            f"durante o import (reparse): {kind}."
                        )
                    d_name = f"{dest_stem}{suffix}"
                    d_path = os.path.join(staging, d_name)
                    shutil.copy2(src_abs, d_path)
                    narration_dest[kind] = d_name
                # Cópia íntegra: re-hash + re-probe do áudio no staging.
                audio_dest = os.path.join(
                    staging, narration_dest["audio"])
                if _sha256_file(audio_dest) != n.audio_sha256:
                    raise ScenePackageMediaError(
                        f"Cena {i + 1}: hash do áudio copiado difere do "
                        f"attachment."
                    )
                _probe_narration_audio(audio_dest, i, "copy")
            copied.append((s, dest_name, probe, narration_dest))

        # Índice de narração: preserva a identidade cena↔narração e os
        # facts do pacote (lead_in/tail_hold) que não existem nos
        # contratos timing/attachment — necessário para re-associar o
        # metadata a partir dos arquivos gerenciados (Fase 9B1).
        index_entries = {}
        for s, dest_name, _probe, n_dest in copied:
            if n_dest:
                index_entries[n_dest["audio"]] = {
                    "scene_id": s.scene_id,
                    "lead_in_ms": s.narration.lead_in_ms,
                    "tail_hold_ms": s.narration.tail_hold_ms,
                }
        if index_entries:
            index_doc = {
                "format": "ASMNarrationImportIndex",
                "version": 1,
                "entries": index_entries,
            }
            index_path = os.path.join(staging, NARRATION_INDEX_NAME)
            with open(index_path, "w", encoding="utf-8") as fh:
                json.dump(index_doc, fh, ensure_ascii=False,
                          sort_keys=True)

        os.replace(staging, final_dir)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    imported = [
        ImportedScene(
            source_id=s.scene_id,
            source_video_path=s.source_abs,
            imported_video_path=os.path.realpath(
                os.path.join(final_dir, dest_name)),
            original_name=s.video_rel,
            title=s.title,
            duration_sec=probe["duration_sec"],
            width=probe["width"],
            height=probe["height"],
            has_audio=probe["has_audio"],
            narration_audio_path=(
                os.path.realpath(os.path.join(
                    final_dir, narration_dest["audio"]))
                if narration_dest else None),
            narration_timing_path=(
                os.path.realpath(os.path.join(
                    final_dir, narration_dest["timing"]))
                if narration_dest else None),
            narration_attachment_path=(
                os.path.realpath(os.path.join(
                    final_dir, narration_dest["attachment"]))
                if narration_dest else None),
            narration_audio_sha256=(
                s.narration.audio_sha256 if s.narration else None),
            narration_timing_sha256=(
                s.narration.timing_sha256 if s.narration else None),
            narration_duration_ms=(
                s.narration.duration_ms if s.narration else None),
            narration_audio_duration_ms=(
                s.narration.audio_duration_ms if s.narration else None),
            narration_lead_in_ms=(
                s.narration.lead_in_ms if s.narration else None),
            narration_tail_hold_ms=(
                s.narration.tail_hold_ms if s.narration else None),
        )
        for s, dest_name, probe, narration_dest in copied
    ]

    return ScenePackageImportResult(
        format=manifest["format"],
        version=manifest["version"],
        producer=manifest["producer"],
        import_dir=final_dir,
        scenes=imported,
    )
