"""ASM narration provider bridge (Phase 8D1).

Tiny single-purpose bridge between the provider-neutral TypeScript adapter
layer and local Python TTS runtimes. NOT a general RPC framework.

Input  (stdin): one JSON object
    {
      "provider": "edge" | "kokoro",
      "op": "synthesize" | "probe" | "list_voices",  # default synthesize
      "voice": "<voice id>",
      "work_dir": "<absolute dir for segment audio>",
      "segments": [{"id": "beat-001", "text": "..."}, ...],
      "kokoro": {                      # provider == "kokoro" only
        "model_path": "...",
        "voices_path": "...",
        "lang": "pt-br",
        "speed": 1.0
      },
      "language": "pt-BR"              # list_voices filter (edge only)
    }

Ops:
    synthesize   default — the segment pipeline documented below.
    probe        import/dependency check only; no synthesis, no network
                 requirement for kokoro (edge probe imports the module).
    list_voices  edge only — live voice inventory (requires network).

Output (stdout): one JSON object
    ok:      {"ok": true, "provider": ..., "segments": [...],  # synthesize
              "voices": [{"id","language","name","gender"}],   # list_voices
              "diagnostics": {...}}
    failure: {"ok": false, "error": {"kind": ..., "message": ...}}

Output (stdout): one JSON object
    ok:      {"ok": true, "provider": ..., "segments": [
                {"id": ..., "audio": "<path>", "ext": "mp3"|"wav",
                 "words": [{"text","start_ms","end_ms"}, ...] (edge only)},
                ...],
              "diagnostics": {...}}
    failure: {"ok": false, "error": {"kind": ..., "message": ...}}

Audio is written as one file per segment inside work_dir. Concatenation and
contract normalization happen in the TypeScript adapter — this script only
reports provider observations. It never prints secrets or absolute paths on
the error path (messages are pre-sanitized one-liners).
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import json
import os
import sys

BRIDGE_FORMAT = "asm-tts-bridge/1"


def _fail(kind: str, message: str) -> int:
    sys.stdout.write(json.dumps({
        "ok": False,
        "error": {"kind": kind, "message": message[:300]},
    }))
    return 0  # failure is reported via JSON, not exit code


def _pkg_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except Exception:
        return None


def _require_segments(req: dict) -> list[dict]:
    segs = req.get("segments")
    if not isinstance(segs, list) or not segs:
        raise ValueError("request.segments must be a non-empty array")
    for s in segs:
        if not isinstance(s, dict) or not isinstance(s.get("id"), str) \
                or not isinstance(s.get("text"), str) or not s["text"].strip():
            raise ValueError("each segment requires non-empty 'id' and 'text'")
    return segs


# --------------------------------------------------------------------------
# Microsoft Edge TTS — real WordBoundary events (100ns ticks → float ms).
# --------------------------------------------------------------------------

def _ticks_to_ms(ticks: float) -> float:
    """Edge reports offsets/durations in 100-nanosecond ticks."""
    return float(ticks) / 10_000.0


async def _edge_segment(text: str, voice: str, audio_path: str) -> list[dict]:
    import edge_tts  # noqa: delayed import keeps kokoro path dependency-free

    comm = edge_tts.Communicate(text, voice, boundary="WordBoundary")
    words: list[dict] = []
    got_audio = False
    with open(audio_path, "wb") as fh:
        async for chunk in comm.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                fh.write(chunk["data"])
                got_audio = True
            elif ctype == "WordBoundary":
                start = _ticks_to_ms(chunk["offset"])
                words.append({
                    "text": chunk["text"],
                    "start_ms": start,
                    "end_ms": start + _ticks_to_ms(chunk["duration"]),
                })
    if not got_audio or not os.path.exists(audio_path) \
            or os.path.getsize(audio_path) == 0:
        raise RuntimeError("provider returned no audio for segment")
    if not words:
        raise RuntimeError("provider returned no WordBoundary metadata")
    return words


async def _run_edge(req: dict) -> dict:
    voice = req.get("voice")
    if not isinstance(voice, str) or not voice.strip():
        raise ValueError("edge provider requires a non-empty 'voice'")
    work_dir = req["work_dir"]
    out_segments = []
    for i, seg in enumerate(_require_segments(req)):
        audio_path = os.path.join(work_dir, f"seg-{i:04d}.mp3")
        try:
            words = await _edge_segment(seg["text"], voice, audio_path)
        except Exception as exc:
            raise RuntimeError(f"edge synthesis failed at segment {i}") from exc
        out_segments.append({
            "id": seg["id"],
            "audio": audio_path,
            "ext": "mp3",
            "words": words,
        })
    return {
        "ok": True,
        "provider": "edge",
        "segments": out_segments,
        "diagnostics": {
            "edge_tts_version": _pkg_version("edge-tts"),
            "timing_unit": "milliseconds",
            "timing_source": "WordBoundary",
        },
    }


# --------------------------------------------------------------------------
# Probe + voice inventory (host orchestration support, Phase 9C2).
# --------------------------------------------------------------------------

def _probe(req: dict) -> dict:
    provider = req.get("provider")
    if provider == "edge":
        try:
            import edge_tts  # noqa: F401
        except Exception:
            raise RuntimeError("missing python dependency: edge-tts")
        return {
            "ok": True,
            "provider": "edge",
            "diagnostics": {"edge_tts_version": _pkg_version("edge-tts")},
        }
    if provider == "kokoro":
        try:
            import soundfile  # noqa: F401
            import kokoro_onnx  # noqa: F401
        except Exception:
            raise RuntimeError("missing python dependency: kokoro-onnx/soundfile")
        cfg = req.get("kokoro") or {}
        model_path = cfg.get("model_path")
        voices_path = cfg.get("voices_path")
        if model_path and voices_path and (
            not os.path.exists(model_path) or not os.path.exists(voices_path)
        ):
            raise RuntimeError("kokoro model or voices asset not found")
        return {
            "ok": True,
            "provider": "kokoro",
            "diagnostics": {
                "kokoro_onnx_version": _pkg_version("kokoro-onnx"),
                "onnxruntime_version": _pkg_version("onnxruntime"),
            },
        }
    raise ValueError("unknown provider")


async def _edge_list_voices(req: dict) -> dict:
    import edge_tts

    try:
        raw = await edge_tts.list_voices()
    except Exception:
        raise RuntimeError("edge voice inventory unavailable") from None
    lang_filter = req.get("language")
    if isinstance(lang_filter, str) and lang_filter:
        prefix = lang_filter.lower()
        raw = [v for v in raw if str(v.get("Locale", "")).lower().startswith(prefix)]
    voices = [
        {
            "id": str(v.get("ShortName", "")),
            "language": str(v.get("Locale", "")),
            "name": str(v.get("FriendlyName", ""))[:200],
            "gender": str(v.get("Gender", "")),
        }
        for v in raw
        if v.get("ShortName") and v.get("Locale")
    ]
    voices.sort(key=lambda v: v["id"])
    return {
        "ok": True,
        "provider": "edge",
        "voices": voices,
        "diagnostics": {"edge_tts_version": _pkg_version("edge-tts")},
    }


# --------------------------------------------------------------------------
# Kokoro ONNX — local synthesis; native word timing is NOT exposed, so
# per-segment audio duration is the only authoritative timing source.
# --------------------------------------------------------------------------

def _run_kokoro(req: dict) -> dict:
    try:
        import soundfile as sf  # noqa: F401
        from kokoro_onnx import Kokoro
    except Exception:
        raise RuntimeError("missing python dependency: kokoro-onnx/soundfile")

    voice = req.get("voice")
    if not isinstance(voice, str) or not voice.strip():
        raise ValueError("kokoro provider requires a non-empty 'voice'")
    cfg = req.get("kokoro") or {}
    model_path = cfg.get("model_path")
    voices_path = cfg.get("voices_path")
    lang = cfg.get("lang")
    speed = float(cfg.get("speed", 1.0))
    if not model_path or not voices_path or not lang:
        raise ValueError("kokoro requires model_path, voices_path and lang")
    if not os.path.exists(model_path) or not os.path.exists(voices_path):
        raise RuntimeError("kokoro model or voices asset not found")

    kokoro = Kokoro(model_path, voices_path)
    work_dir = req["work_dir"]
    out_segments = []
    for i, seg in enumerate(_require_segments(req)):
        audio_path = os.path.join(work_dir, f"seg-{i:04d}.wav")
        try:
            audio, sample_rate = kokoro.create(
                seg["text"], voice=voice, lang=lang, speed=speed)
            sf.write(audio_path, audio, int(sample_rate))
        except Exception as exc:
            raise RuntimeError(f"kokoro synthesis failed at segment {i}") from exc
        out_segments.append({
            "id": seg["id"],
            "audio": audio_path,
            "ext": "wav",
            "sample_rate_hz": int(sample_rate),
        })
    return {
        "ok": True,
        "provider": "kokoro",
        "segments": out_segments,
        "diagnostics": {
            "kokoro_onnx_version": _pkg_version("kokoro-onnx"),
            "onnxruntime_version": _pkg_version("onnxruntime"),
            "soundfile_version": _pkg_version("soundfile"),
            "timing_unit": "decoded_audio",
            "timing_source": "segment_audio_duration",
        },
    }


def main() -> int:
    try:
        raw = sys.stdin.buffer.read()
        req = json.loads(raw.decode("utf-8"))
    except Exception:
        return _fail("bad_request", "bridge input is not valid JSON")
    if not isinstance(req, dict):
        return _fail("bad_request", "bridge input must be a JSON object")

    provider = req.get("provider")
    op = req.get("op", "synthesize")
    if op not in ("synthesize", "probe", "list_voices"):
        return _fail("bad_request", "unknown op")
    work_dir = req.get("work_dir")
    if op == "synthesize":
        if not isinstance(work_dir, str) or not work_dir:
            return _fail("bad_request", "bridge requires a non-empty 'work_dir'")
        os.makedirs(work_dir, exist_ok=True)

    try:
        if op == "probe":
            result = _probe(req)
        elif op == "list_voices":
            if provider != "edge":
                return _fail("bad_request", "list_voices is supported only by edge")
            result = asyncio.run(_edge_list_voices(req))
        elif provider == "edge":
            result = asyncio.run(_run_edge(req))
        elif provider == "kokoro":
            result = _run_kokoro(req)
        else:
            return _fail("bad_request", "unknown provider")
        result["bridge_format"] = BRIDGE_FORMAT
        sys.stdout.write(json.dumps(result))
        return 0
    except ValueError as exc:
        return _fail("bad_request", str(exc))
    except RuntimeError as exc:
        return _fail("provider_error", str(exc))
    except Exception:
        return _fail("provider_error", "provider runtime failure")


if __name__ == "__main__":
    sys.exit(main())
