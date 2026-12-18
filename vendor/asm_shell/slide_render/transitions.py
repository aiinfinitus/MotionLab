"""
transitions — Transições entre cenas no project renderer (Fase 8).

Arquitetura provada nos gates 8/8A (FFmpeg 7.1):

- cut/t=0 usa concat no graph — xfade duration=0 NÃO é cut válido
  (produz saída truncada); nunca emitir xfade com duration<=0.
- Algoritmo incremental: current_duration acumula o composite atual;
  offset do xfade = current_duration - t.
- Normalização obrigatória por link: setpts=PTS-STARTPTS,fps=<fps>
  (fps por último — setpts depois de fps anula o CFR negociado e o
  xfade rejeita; saída de concat não carrega frame rate).
- Áudio: boundary-silence compaction (atrim+concat) — remove apenas
  silêncio explícito de fronteira, nunca crossfade de narração e
  nunca corte silencioso de fala.

Segurança: o mapa TRANSITION_XFADE_NAMES é interno; valores do
manifesto/payload nunca entram no filter_complex.
"""

import os
from typing import Callable, List, Optional, Tuple

from slide_project.models import (
    DEFAULT_SILENCE_AFTER_SEC,
    DEFAULT_SILENCE_BEFORE_SEC,
    MAX_TRANSITION_DURATION_SEC,
    TRANSITION_TYPES,
)
from slide_render.exceptions import FFmpegError
from slide_render.ffmpeg_runner import run_ffmpeg
from slide_render.media_probe import probe_media
from slide_render.models import SlideVideoRenderSettings, VideoScene

# enum canônico → nome xfade desta build (FFmpeg 7.1).
# "cut" propositalmente ausente: cut é concat, nunca xfade.
TRANSITION_XFADE_NAMES = {
    "fade": "fade",
    "slide_left": "slideleft",
    "slide_right": "slideright",
    "zoom": "zoomin",
}


def scene_transition(scene: VideoScene) -> Tuple[str, float]:
    """Normaliza a transição de saída da cena: cut ou duração<=0 → concat."""
    ttype = scene.transition_type or "cut"
    if ttype not in TRANSITION_TYPES:
        raise FFmpegError(f"Cena {scene.id}: transition_type inválido: {ttype!r}")
    duration = scene.transition_duration_sec or 0.0
    if ttype == "cut" or duration <= 0.0:
        return "cut", 0.0
    return ttype, float(duration)


def needs_transition_path(scenes: List[VideoScene]) -> bool:
    """True se alguma boundary usa transição real; False → fast path concat."""
    ordered = sorted(scenes, key=lambda s: s.order)
    for prev in ordered[:-1]:
        ttype, dur = scene_transition(prev)
        if ttype != "cut" and dur > 0.0:
            return True
    return False


def _check_cumulative_overlap(
    durations: List[float],
    transitions: List[Tuple[str, float]],
    fps: int,
    scene_ids: Optional[List[str]] = None,
) -> None:
    """
    Invariante cumulativa (F8D): cada cena intermediária participa de
    duas boundaries — a transição anterior consome o fim da cena e a
    própria transição consome o início do segmento seguinte sobre ela.
    Exige incoming + outgoing <= duration - 1/fps, garantindo ao menos
    ~1 frame efetivo da cena fora da dupla sobreposição. Sem essa regra
    um xfade começa dentro da janela de blend do anterior.
    """
    n = len(durations)
    frame_guard = 1.0 / fps
    for i in range(n):
        in_t = transitions[i - 1][1] if i > 0 else 0.0
        out_t = transitions[i][1] if i < n - 1 else 0.0
        if in_t + out_t <= 0.0:
            continue
        safe = durations[i] - frame_guard
        if in_t + out_t > safe + 1e-9:
            sid = scene_ids[i] if scene_ids else f"#{i + 1}"
            raise FFmpegError(
                f"Cena {sid}: duração {durations[i]:.3f}s é curta demais "
                f"para as transições adjacentes (entrada {in_t:.3f}s + "
                f"saída {out_t:.3f}s excedem a janela segura de "
                f"{safe:.3f}s)."
            )


def validate_transition_timeline(
    scenes: List[VideoScene],
    fps: int,
    durations: Optional[List[float]] = None,
) -> None:
    """
    Valida a timeline cumulativa de transições antes de montar o graph.
    scenes já podem estar desordenadas (ordena por .order); durations
    é o output_duration_sec real por cena — quando omitido, usa
    scene.output_duration_sec. Levanta FFmpegError; não executa FFmpeg.
    """
    ordered = sorted(scenes, key=lambda s: s.order)
    if durations is None:
        durations = [float(s.output_duration_sec or 0.0) for s in ordered]
    if len(durations) != len(ordered):
        raise FFmpegError("Cenas e durações inconsistentes.")
    transitions = [scene_transition(s) for s in ordered[:-1]]
    _check_cumulative_overlap(
        durations, transitions, fps, scene_ids=[s.id for s in ordered]
    )


def compute_audio_boundary_trims(
    transitions: List[Tuple[str, float]],
    silence_before: float,
    silence_after: float,
    head_budgets: Optional[List[float]] = None,
    tail_budgets: Optional[List[float]] = None,
) -> Tuple[List[float], List[float]]:
    """
    Calcula head_trim/tail_trim por cena removendo apenas silêncio de
    fronteira. Para boundary i→i+1 com t>0:
        tail = min(t, tail_budget[i])   (retirado do fim de i)
        head = t - tail                 (retirado do início de i+1)
    Exige head <= head_budget[i+1] — caso contrário rejeita com erro
    claro (nunca corta fala nem sobrepõe narrações silenciosamente).

    Sem budgets explícitos, todas as cenas usam silence_before/after
    globais. Cenas narradas (Fase 9B2) declaram lead_in/tail_hold do
    pacote como seus budgets — silêncio real de fronteira.
    """
    n = len(transitions) + 1
    if head_budgets is None:
        head_budgets = [silence_before] * n
    if tail_budgets is None:
        tail_budgets = [silence_after] * n
    if len(head_budgets) != n or len(tail_budgets) != n:
        raise FFmpegError("Budgets de silêncio de fronteira inconsistentes.")
    heads = [0.0] * n
    tails = [0.0] * n
    for i, (ttype, t) in enumerate(transitions):
        if t <= 0.0:
            continue
        tail = min(t, tail_budgets[i])
        head = t - tail
        if head > head_budgets[i + 1] + 1e-9:
            raise FFmpegError(
                "Duração da transição excede o silêncio disponível "
                f"entre as cenas {i + 1} e {i + 2} "
                f"({tail_budgets[i]:.3f}+{head_budgets[i + 1]:.3f}s "
                f"< {t:.3f}s)."
            )
        tails[i] += tail
        heads[i + 1] += head
    return heads, tails


def build_transition_filter_complex(
    durations: List[float],
    transitions: List[Tuple[str, float]],
    silence_before: float,
    silence_after: float,
    fps: int,
    head_budgets: Optional[List[float]] = None,
    tail_budgets: Optional[List[float]] = None,
) -> Tuple[str, float]:
    """
    Monta o filter_complex do mixed path (concat para cut, xfade para
    transições) e retorna (filter_complex, duração esperada do vídeo).

    durations: duração real (output_duration_sec) de cada cena, em ordem.
    transitions: (type, t) por boundary i→i+1 — len == len(durations) - 1.
    """
    n = len(durations)
    if n < 2 or len(transitions) != n - 1:
        raise FFmpegError("Configuração de transições inconsistente.")

    frame_guard = 1.0 / fps
    for i, (ttype, t) in enumerate(transitions):
        if t <= 0.0:
            continue
        if t > MAX_TRANSITION_DURATION_SEC + 1e-9:
            raise FFmpegError(
                f"Transição {i + 1}→{i + 2}: duração {t}s excede o máximo "
                f"de {MAX_TRANSITION_DURATION_SEC}s."
            )
        limit = min(durations[i], durations[i + 1]) - frame_guard
        if t > limit:
            raise FFmpegError(
                f"Transição {i + 1}→{i + 2}: duração {t}s não cabe nas "
                f"cenas (mínimo {min(durations[i], durations[i + 1]):.3f}s "
                f"com margem de 1 frame)."
            )

    _check_cumulative_overlap(durations, transitions, fps)

    heads, tails = compute_audio_boundary_trims(
        transitions, silence_before, silence_after,
        head_budgets=head_budgets, tail_budgets=tail_budgets,
    )

    # Vídeo: normalização por input + composite incremental.
    parts = [
        f"[{i}:v]setpts=PTS-STARTPTS,fps={fps}[v{i}]" for i in range(n)
    ]
    cur_label = "v0"
    cur_dur = durations[0]
    stage = 0
    for i in range(1, n):
        ttype, t = transitions[i - 1]
        lbl = f"mx{stage}"
        stage += 1
        if t <= 0.0:
            parts.append(f"[{cur_label}][v{i}]concat=n=2:v=1:a=0[{lbl}raw]")
            cur_dur += durations[i]
        else:
            offset = cur_dur - t
            xfade_name = TRANSITION_XFADE_NAMES[ttype]
            parts.append(
                f"[{cur_label}][v{i}]xfade=transition={xfade_name}:"
                f"duration={t:.6f}:offset={offset:.6f}[{lbl}raw]"
            )
            cur_dur += durations[i] - t
        # Toda saída de boundary é re-normalizada: concat não propaga
        # frame rate e o próximo xfade exige CFR + timebase coerente.
        parts.append(f"[{lbl}raw]setpts=PTS-STARTPTS,fps={fps}[{lbl}]")
        cur_label = lbl
    parts.append(f"[{cur_label}]null[vout]")

    # Áudio: boundary-silence compaction + concat (sem crossfade de voz).
    for i in range(n):
        start = heads[i]
        end = durations[i] - tails[i]
        if end <= start + 1e-6:
            raise FFmpegError(
                f"Cena {i + 1}: trims de fronteira deixariam o áudio "
                "vazio (head + tail >= duração)."
            )
        parts.append(
            f"[{i}:a]atrim=start={start:.6f}:end={end:.6f},"
            f"asetpts=PTS-STARTPTS[a{i}]"
        )
    parts.append(
        "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[aout]"
    )

    return ";".join(parts), cur_dur


def merge_scenes_with_transitions(
    scenes: List[VideoScene],
    rendered_paths: List[str],
    output_path: str,
    settings: SlideVideoRenderSettings,
    job_id: Optional[str] = None,
    cancelled_check: Optional[Callable[[], bool]] = None,
) -> str:
    """
    Une as cenas renderizadas aplicando transições (mixed graph) e
    compactação de silêncio de fronteira no áudio. Retorna output_path.

    Chamado apenas quando needs_transition_path() é True; com todas as
    boundaries em cut/0 o project renderer usa o fast path (concat demuxer).
    """
    ordered = sorted(scenes, key=lambda s: s.order)
    path_by_id = {s.id: p for s, p in zip(ordered, rendered_paths)}
    paths = [path_by_id[s.id] for s in ordered]

    durations = []
    for scene in ordered:
        dur = scene.output_duration_sec
        if not dur or dur <= 0:
            probe = probe_media(scene.rendered_video_path)
            dur = probe["duration_sec"] or 0.0
        if dur <= 0:
            raise FFmpegError(
                f"Cena {scene.id}: duração de saída indeterminada."
            )
        durations.append(float(dur))

    transitions = [scene_transition(s) for s in ordered[:-1]]

    # F8D: invariante cumulativa com scene.id no diagnóstico, antes de
    # montar qualquer graph (build_transition_filter_complex repete a
    # checagem por índice como defesa em profundidade).
    validate_transition_timeline(ordered, settings.fps, durations)

    silence_before = getattr(settings, "silence_before_sec", DEFAULT_SILENCE_BEFORE_SEC)
    silence_after = getattr(settings, "silence_after_sec", DEFAULT_SILENCE_AFTER_SEC)

    # Fase 9B2: cena narrada declara o silêncio real de fronteira do
    # pacote (lead_in/tail_hold) em vez dos defaults globais — o atrim
    # de fronteira nunca pode invadir fala.
    head_budgets = [
        (s.narration.get("lead_in_ms") or 0) / 1000.0
        if isinstance(s.narration, dict) else silence_before
        for s in ordered
    ]
    tail_budgets = [
        (s.narration.get("tail_hold_ms") or 0) / 1000.0
        if isinstance(s.narration, dict) else silence_after
        for s in ordered
    ]

    filter_complex, expected_dur = build_transition_filter_complex(
        durations, transitions, silence_before, silence_after, settings.fps,
        head_budgets=head_budgets, tail_budgets=tail_budgets,
    )

    cmd = ["ffmpeg", "-y"]
    for p in paths:
        cmd += ["-i", p]
    cmd += [
        "-filter_complex", filter_complex,
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", settings.video_codec,
        "-pix_fmt", settings.pixel_format,
        "-color_range", "tv",
        "-colorspace", "bt709",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-r", str(settings.fps),
        "-vsync", "cfr",
        "-c:a", settings.audio_codec,
        "-ar", str(settings.audio_sample_rate),
        "-ac", str(settings.audio_channels),
        "-movflags", settings.movflags,
        # Clampa a duração do container: concat de áudio acumula padding
        # AAC (~21ms por boundary) — o vídeo já é exato ao frame.
        "-t", f"{expected_dur:.6f}",
        output_path,
    ]
    run_ffmpeg(cmd, output_path, job_id=job_id, cancelled_check=cancelled_check)

    if not os.path.exists(output_path):
        raise FFmpegError("Merge com transições não gerou saída.")
    return output_path
