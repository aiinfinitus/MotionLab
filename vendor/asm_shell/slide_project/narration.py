"""
narration — Metadados de narração por cena (manifesto .asmproj v5).

Bloco persistido dentro de cada cena (chave ``narration``)::

    {
        "scene_id":     "<identidade de narração do pacote>",
        "lead_in_ms":   0,
        "tail_hold_ms": 0,
        "timing":       { ...ASMNarrationTiming v1... },
        "attachment":   { ...ASMNarrationAudioAttachment v1... }
    }

Origens aceitas no payload do cliente (``project_from_client``):

- **embedded**: o próprio bloco acima, devolvido por project_to_client e
  reenviado pelo frontend — validado estruturalmente; a identidade com o
  áudio da cena é verificada por SHA-256 quando o arquivo existe.
- **descriptor**: campos neutros retornados pelo endpoint de import
  (``audio_path``, ``timing_path``, ``attachment_path`` + lead/tail +
  shas). O backend lê os documentos confinados em USER_DATA_DIR, valida
  os contratos e deriva o bloco embedded.
- **sidecar implícito**: cena importada cujo ``audio_path`` segue a
  convenção do import (``<stem>.audio.<ext>`` com ``<stem>.timing.json``
  e ``<stem>.attachment.json`` irmãos) — derivado sem depender do echo
  do cliente.

Política de verificação (item 23 do contrato 9B1): validação estrutural
dos contratos + cadeia de SHA (timing canônico ↔ attachment.narration_sha256)
acontece em TODO load e save; o re-hash dos bytes de áudio
(attachment.audio_sha256) é feito no import e no save — nunca no load
normal de projeto, que já resolve assets sem ler conteúdo.
"""

import os
from typing import Any, Dict, Optional

from config.settings import USER_DATA_DIR
from slide_project.exceptions import ProjectValidationError
from utils.path_security import is_path_inside

# Forma persistida (embedded) — chaves estritas do bloco narration v5.
NARRATION_BLOCK_KEYS = {"scene_id", "lead_in_ms", "tail_hold_ms",
                        "timing", "attachment"}

# Campos neutros do descritor retornado por /import-scene-package (v2).
_DESCRIPTOR_REQUIRED = {"audio_path", "timing_path", "attachment_path"}
_DESCRIPTOR_KEYS = _DESCRIPTOR_REQUIRED | {
    "duration_ms", "audio_duration_ms", "audio_sha256", "timing_sha256",
    "lead_in_ms", "tail_hold_ms",
}

# Campos opcionais do bloco: lead/tail são facts do pacote (default 0).
_BLOCK_REQUIRED = {"scene_id", "timing", "attachment"}
_MAX_LEAD_TAIL_MS = 3_600_000  # mesmo teto de MAX_NARRATION_DURATION_MS


def _ctx(index: int) -> str:
    return f"Cena {index + 1}"


def _lead_tail(value: Any, field_name: str, ctx: str) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProjectValidationError(
            f"{ctx}: narration.{field_name} deve ser inteiro (ms)."
        )
    if not (0 <= value <= _MAX_LEAD_TAIL_MS):
        raise ProjectValidationError(
            f"{ctx}: narration.{field_name} fora do limite "
            f"[0,{_MAX_LEAD_TAIL_MS}]."
        )
    return value


def _validate_pair(timing_doc: Any, attachment_doc: Any,
                   index: int) -> Dict[str, Any]:
    """
    Valida o par timing+attachment e a cadeia de identidade entre eles:
    scene_id consistente + attachment.narration_sha256 == SHA-256 da
    serialização canônica do timing. Reutiliza os validadores do
    importer de pacotes (espelho Python dos contratos v1).
    """
    from slide_import.scene_package import (
        ScenePackageError,
        _canonical_sha256,
        _SCENE_ID_RE,
        _validate_attachment_doc,
        _validate_timing_doc,
    )
    ctx = _ctx(index)
    try:
        scene_id = timing_doc.get("scene_id") if isinstance(
            timing_doc, dict) else None
        if (not isinstance(scene_id, str) or not scene_id
                or len(scene_id) > 64 or not _SCENE_ID_RE.fullmatch(scene_id)):
            raise ProjectValidationError(
                f"{ctx}: narration.scene_id ausente ou inválido."
            )
        att_sid = attachment_doc.get("scene_id") if isinstance(
            attachment_doc, dict) else None
        if att_sid != scene_id:
            raise ProjectValidationError(
                f"{ctx}: narration.attachment.scene_id não corresponde "
                f"ao timing."
            )
        timing = _validate_timing_doc(timing_doc, scene_id, index)
        attachment = _validate_attachment_doc(attachment_doc, scene_id, index)
        if attachment["narration_sha256"] != _canonical_sha256(timing):
            raise ProjectValidationError(
                f"{ctx}: narration.attachment.narration_sha256 não "
                f"corresponde ao timing persistido."
            )
    except ScenePackageError as exc:
        raise ProjectValidationError(str(exc)) from exc
    return {
        "scene_id": scene_id,
        "timing": timing,
        "attachment": attachment,
    }


def validate_narration_block(raw: Any, index: int) -> Dict[str, Any]:
    """
    Valida a forma embedded (manifesto / echo do cliente) do bloco
    narration. Estrito: chaves exatas do schema v5.
    """
    ctx = _ctx(index)
    if not isinstance(raw, dict):
        raise ProjectValidationError(
            f"{ctx}: narration deve ser um objeto."
        )
    unknown = set(raw.keys()) - NARRATION_BLOCK_KEYS
    if unknown:
        raise ProjectValidationError(
            f"{ctx}: narration com chaves não suportadas: {sorted(unknown)}."
        )
    missing = _BLOCK_REQUIRED - set(raw.keys())
    if missing:
        raise ProjectValidationError(
            f"{ctx}: narration com campos ausentes: {sorted(missing)}."
        )
    lead_in = _lead_tail(raw.get("lead_in_ms"), "lead_in_ms", ctx)
    tail_hold = _lead_tail(raw.get("tail_hold_ms"), "tail_hold_ms", ctx)
    declared = raw.get("scene_id")
    if not isinstance(declared, str) or not declared or len(declared) > 64:
        raise ProjectValidationError(
            f"{ctx}: narration.scene_id ausente ou inválido.")
    block = _validate_pair(raw.get("timing"), raw.get("attachment"), index)
    if declared != block["scene_id"]:
        raise ProjectValidationError(
            f"{ctx}: narration.scene_id diverge de "
            f"timing/attachment ({block['scene_id']}).")
    block["lead_in_ms"] = lead_in
    block["tail_hold_ms"] = tail_hold
    return block


def _resolve_doc_path(path: Any, field_name: str, index: int) -> str:
    """Path de timing/attachment vindo do cliente → realpath confinado."""
    ctx = _ctx(index)
    if not isinstance(path, str) or not path.strip():
        raise ProjectValidationError(
            f"{ctx}: narration.{field_name} ausente ou inválido."
        )
    real = os.path.realpath(path)
    if not is_path_inside(real, USER_DATA_DIR):
        raise ProjectValidationError(
            f"{ctx}: narration.{field_name} fora da área gerenciada."
        )
    if not os.path.isfile(real):
        raise ProjectValidationError(
            f"{ctx}: narration.{field_name} não encontrado."
        )
    return real


def _load_doc(path: str, kind: str, index: int) -> Dict[str, Any]:
    from slide_import.scene_package import (
        ScenePackageError,
        _load_narration_json,
    )
    try:
        return _load_narration_json(path, kind, index)
    except ScenePackageError as exc:
        raise ProjectValidationError(str(exc)) from exc


def _verify_audio_identity(block: Dict[str, Any], audio_abs: Optional[str],
                           index: int) -> Dict[str, Any]:
    """
    Gate de identidade com os bytes do áudio da cena: quando o arquivo
    existe, attachment.audio_sha256 deve bater. Arquivo ausente não é
    erro — a cena segue com metadata intacta e flag audio_missing no
    load (mesma semântica de mídia ausente do projeto).
    """
    if not audio_abs or not os.path.isfile(audio_abs):
        return block
    from slide_import.scene_package import _sha256_file
    actual = _sha256_file(audio_abs)
    if block["attachment"]["audio_sha256"] != actual:
        raise ProjectValidationError(
            f"{_ctx(index)}: narration.attachment.audio_sha256 não "
            f"corresponde aos bytes do áudio da cena."
        )
    return block


def _bind_descriptor(raw: dict, index: int) -> Dict[str, Any]:
    """Forma descritor (resposta do import) → bloco embedded validado."""
    ctx = _ctx(index)
    missing = _DESCRIPTOR_REQUIRED - set(raw.keys())
    if missing:
        raise ProjectValidationError(
            f"{ctx}: narration descritor com campos ausentes: "
            f"{sorted(missing)}."
        )
    timing_path = _resolve_doc_path(raw["timing_path"], "timing_path", index)
    attach_path = _resolve_doc_path(
        raw["attachment_path"], "attachment_path", index)
    timing_doc = _load_doc(timing_path, "timing", index)
    attach_doc = _load_doc(attach_path, "attachment", index)
    block = _validate_pair(timing_doc, attach_doc, index)
    decl_timing_sha = raw.get("timing_sha256")
    if (decl_timing_sha is not None
            and decl_timing_sha
            != block["attachment"]["narration_sha256"]):
        raise ProjectValidationError(
            f"{ctx}: narration.timing_sha256 diverge dos documentos.")
    decl_audio_sha = raw.get("audio_sha256")
    if (decl_audio_sha is not None
            and decl_audio_sha != block["attachment"]["audio_sha256"]):
        raise ProjectValidationError(
            f"{ctx}: narration.audio_sha256 diverge do attachment.")
    block["lead_in_ms"] = _lead_tail(
        raw.get("lead_in_ms"), "lead_in_ms", ctx)
    block["tail_hold_ms"] = _lead_tail(
        raw.get("tail_hold_ms"), "tail_hold_ms", ctx)
    return block


def _index_entry_for(audio_abs: str) -> Optional[dict]:
    """
    Lê ``narration-index.json`` do diretório gerenciado do áudio e
    devolve o registro da narração (scene_id + facts do pacote).
    Sem índice ou sem entrada → None (nunca inventa lead/tail).
    """
    from slide_import.scene_package import (
        MAX_NARRATION_JSON_BYTES,
        NARRATION_INDEX_NAME,
    )
    index_path = os.path.join(
        os.path.dirname(audio_abs), NARRATION_INDEX_NAME)
    if not is_path_inside(os.path.realpath(index_path), USER_DATA_DIR):
        return None
    if not os.path.isfile(index_path):
        return None
    try:
        with open(index_path, "rb") as fh:
            raw = fh.read(MAX_NARRATION_JSON_BYTES + 1)
        if len(raw) > MAX_NARRATION_JSON_BYTES:
            return None
        import json as _json
        doc = _json.loads(raw.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(doc, dict) or doc.get("format") != "ASMNarrationImportIndex":
        return None
    entries = doc.get("entries")
    if not isinstance(entries, dict):
        return None
    entry = entries.get(os.path.basename(audio_abs))
    return entry if isinstance(entry, dict) else None


def _derive_from_sidecars(audio_abs: str, index: int) -> Optional[Dict[str, Any]]:
    """
    Convenção do import de pacote: ``<stem>.audio.<ext>`` tem irmãos
    ``<stem>.timing.json`` / ``<stem>.attachment.json`` no mesmo dir, e
    ``narration-index.json`` registra os facts do pacote (lead/tail).
    Áudio comum (sem o marcador ``.audio.``) nunca deriva narração;
    sem índice de import não há derivação — lead/tail nunca é inventado.
    """
    from slide_import.scene_package import (
        ATTACHMENT_SUFFIX,
        AUDIO_MARKER,
        TIMING_SUFFIX,
    )
    base = os.path.basename(audio_abs)
    lower = base.lower()
    if AUDIO_MARKER not in lower:
        return None
    stem = base[: lower.index(AUDIO_MARKER)]
    if not stem:
        return None
    directory = os.path.dirname(audio_abs)
    timing_path = os.path.join(directory, stem + TIMING_SUFFIX)
    attach_path = os.path.join(directory, stem + ATTACHMENT_SUFFIX)
    if not (os.path.isfile(timing_path) and os.path.isfile(attach_path)):
        return None
    if not is_path_inside(os.path.realpath(timing_path), USER_DATA_DIR):
        return None
    entry = _index_entry_for(audio_abs)
    if entry is None:
        return None
    block = _validate_pair(
        _load_doc(timing_path, "timing", index),
        _load_doc(attach_path, "attachment", index),
        index,
    )
    ctx = _ctx(index)
    entry_sid = entry.get("scene_id")
    if entry_sid is not None and entry_sid != block["scene_id"]:
        raise ProjectValidationError(
            f"{ctx}: narration-index scene_id diverge do contrato."
        )
    block["lead_in_ms"] = _lead_tail(
        entry.get("lead_in_ms"), "lead_in_ms", ctx)
    block["tail_hold_ms"] = _lead_tail(
        entry.get("tail_hold_ms"), "tail_hold_ms", ctx)
    return block


def bind_client_narration(scene_payload: dict, audio_abs: Optional[str],
                          index: int) -> Optional[Dict[str, Any]]:
    """
    Resolve o bloco narration de uma cena do payload do cliente.

    Ordem: embedded (round-trip) → descritor (import v2) → sidecars por
    convenção de stem. Retorna None quando não há narração a persistir.
    """
    ctx = _ctx(index)
    raw = scene_payload.get("narration")
    block: Optional[Dict[str, Any]] = None
    if raw is None:
        if audio_abs:
            block = _derive_from_sidecars(audio_abs, index)
    elif not isinstance(raw, dict):
        raise ProjectValidationError(
            f"{ctx}: narration deve ser um objeto."
        )
    elif _BLOCK_REQUIRED <= set(raw.keys()):
        block = validate_narration_block(raw, index)
    elif _DESCRIPTOR_REQUIRED <= set(raw.keys()):
        unknown = set(raw.keys()) - _DESCRIPTOR_KEYS
        if unknown:
            raise ProjectValidationError(
                f"{ctx}: narration descritor com chaves não suportadas: "
                f"{sorted(unknown)}."
            )
        block = _bind_descriptor(raw, index)
    else:
        raise ProjectValidationError(
            f"{ctx}: narration em formato não reconhecido."
        )
    if block is None:
        return None
    return _verify_audio_identity(block, audio_abs, index)
