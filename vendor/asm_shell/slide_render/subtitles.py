"""
subtitles — Legendas queimadas no vídeo via ASS/libass.

Responsabilidades:
- SubtitleCue e segmentação determinística de texto em cues;
- distribuição temporal proporcional ao tamanho do bloco;
- escaping seguro de conteúdo ASS (texto nunca vira override tag);
- escaping seguro de path para o filtro FFmpeg;
- geração do arquivo .ass temporário por cena.

Os cues são dados derivados (texto + duração real do áudio tratado) —
nunca persistidos no .asmproj; regenerados a cada render.
"""

import os
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from typing import List, Optional

MIN_CUE_SEC = 0.8          # duração mínima desejada por cue
MAX_LINE_CHARS = 42        # alvo de caracteres por linha
MAX_LINES = 2              # máximo de linhas por cue
MAX_BLOCK_CHARS = MAX_LINE_CHARS * MAX_LINES
MIN_FONT_SIZE = 14

# Tamanhos de fonte de referência em 1080p (escalados por height/1080)
_FONT_SIZES_1080 = {"small": 44, "medium": 58, "large": 74}

SUBTITLE_MODES = {"inherit", "auto", "custom", "none"}
SUBTITLE_POSITIONS = {"bottom"}
SUBTITLE_SIZES = set(_FONT_SIZES_1080)

# Pontuação que encerra uma frase/bloco
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;:])\s+|\n+")
_WS_RE = re.compile(r"\s+")


@dataclass
class SubtitleCue:
    """Um bloco de legenda na timeline final da cena (segundos)."""

    start_sec: float
    end_sec: float
    text: str


# ─────────────────────────────────────────────
# Segmentação
# ─────────────────────────────────────────────

def _split_long_block(block: str) -> List[str]:
    """Divide um bloco maior que MAX_BLOCK_CHARS em espaços naturais."""
    words = block.split(" ")
    out: List[str] = []
    cur = ""
    for w in words:
        # Palavra patológica sem espaços maior que o limite: corte duro
        while len(w) > MAX_BLOCK_CHARS:
            if cur:
                out.append(cur)
                cur = ""
            out.append(w[:MAX_BLOCK_CHARS])
            w = w[MAX_BLOCK_CHARS:]
        cand = f"{cur} {w}".strip()
        if len(cand) <= MAX_BLOCK_CHARS:
            cur = cand
        else:
            if cur:
                out.append(cur)
            cur = w
    if cur:
        out.append(cur)
    return out


def split_text_blocks(text: str) -> List[str]:
    """
    Segmenta texto em blocos legíveis: frases por pontuação/quebra de linha,
    blocos grandes subdivididos em espaços naturais.
    """
    if not text:
        return []
    blocks: List[str] = []
    for piece in _SENTENCE_SPLIT_RE.split(text.strip()):
        piece = piece.strip()
        if not piece:
            continue
        if len(piece) > MAX_BLOCK_CHARS:
            blocks.extend(_split_long_block(piece))
        else:
            blocks.append(piece)
    return blocks


def _merge_blocks(blocks: List[str], i: int) -> List[str]:
    """Mescla o bloco i com o vizinho mais curto."""
    if i == 0:
        j = 1
    elif i == len(blocks) - 1:
        j = i - 1
    else:
        j = i - 1 if len(blocks[i - 1]) <= len(blocks[i + 1]) else i + 1
    lo, hi = min(i, j), max(i, j)
    merged = (blocks[lo] + " " + blocks[hi]).strip()
    return blocks[:lo] + [merged] + blocks[hi + 1:]


def _weight(block: str) -> int:
    """Peso do bloco: caracteres não-espaço (mínimo 1)."""
    return max(1, len(_WS_RE.sub("", block)))


# ─────────────────────────────────────────────
# Distribuição temporal
# ─────────────────────────────────────────────

def build_cues(
    text: Optional[str],
    window_start: float,
    window_end: float,
) -> List[SubtitleCue]:
    """
    Gera cues determinísticos dentro da janela [window_start, window_end].

    Garantias: start >= window_start, end <= window_end, start < end,
    ordem crescente, sem overlap, sem gap artificial, primeiro cue começa
    em window_start e o último termina em window_end.
    """
    if not text or not text.strip():
        return []
    duration = window_end - window_start
    if duration <= 0.05:
        return []

    blocks = split_text_blocks(text)
    if not blocks:
        return []

    # 1) Garante que a quantidade de cues cabe na janela
    while len(blocks) > 1 and len(blocks) * MIN_CUE_SEC > duration:
        # mescla o par adjacente de menor peso combinado
        best_i, best_w = 0, _weight(blocks[0]) + _weight(blocks[1])
        for i in range(1, len(blocks) - 1):
            w = _weight(blocks[i]) + _weight(blocks[i + 1])
            if w < best_w:
                best_i, best_w = i, w
        blocks = _merge_blocks(blocks, best_i)

    # 2) Distribui proporcionalmente ao peso; mescla enquanto algum cue
    #    ficar abaixo da duração mínima (janela permite pela etapa 1)
    while True:
        total_w = sum(_weight(b) for b in blocks)
        durations = [duration * _weight(b) / total_w for b in blocks]
        if len(blocks) <= 1 or min(durations) >= MIN_CUE_SEC - 1e-9:
            break
        i = durations.index(min(durations))
        blocks = _merge_blocks(blocks, i)

    # 3) Timestamps: cumulativos; o primeiro começa no início da janela e
    #    o último termina no fim — sem gaps nem overlap.
    cues: List[SubtitleCue] = []
    t = window_start
    total_w = sum(_weight(b) for b in blocks)
    for i, b in enumerate(blocks):
        if i == len(blocks) - 1:
            end = window_end
        else:
            end = t + duration * _weight(b) / total_w
        cues.append(SubtitleCue(start_sec=t, end_sec=end, text=b))
        t = end
    return cues


def build_timed_cues(
    timing: dict,
    offset_sec: float,
) -> List[SubtitleCue]:
    """
    Gera cues a partir de um ASMNarrationTiming v1 (autoridade temporal).

    - segmentos com ``words[]``: agrupa palavras em blocos legíveis
      (mesmo limite MAX_BLOCK_CHARS do modo estimado); o cue cobre do
      start da primeira palavra ao end da última — nunca uma legenda por
      palavra, nunca timestamp inventado;
    - segmentos sem words: um cue por segmento usando seu próprio
      [start_ms, end_ms] — sem fabricar tempos de palavra;
    - ``offset_sec`` desloca o domínio da narração para a timeline da
      cena (lead_in). Timestamps fora da ordem/intervalo já foram
      rejeitados pela validação do bloco.

    Retorna cues em segundos na timeline da cena; segmentos sem texto
    não geram cue.
    """
    cues: List[SubtitleCue] = []
    segments = timing.get("segments") if isinstance(timing, dict) else None
    if not isinstance(segments, list):
        return cues

    for seg in segments:
        if not isinstance(seg, dict):
            continue
        seg_start = seg.get("start_ms")
        seg_end = seg.get("end_ms")
        if not isinstance(seg_start, int) or not isinstance(seg_end, int):
            continue
        words = seg.get("words")
        if isinstance(words, list) and words:
            group: List[dict] = []
            group_chars = 0
            for w in words:
                wtext = w.get("text") if isinstance(w, dict) else None
                ws = w.get("start_ms") if isinstance(w, dict) else None
                we = w.get("end_ms") if isinstance(w, dict) else None
                if not isinstance(wtext, str) or not wtext.strip():
                    continue
                if not isinstance(ws, int) or not isinstance(we, int):
                    continue
                cand = group_chars + len(wtext) + (1 if group else 0)
                if group and cand > MAX_BLOCK_CHARS:
                    cues.append(_words_group_cue(group, offset_sec))
                    group = []
                    group_chars = 0
                group.append(w)
                group_chars += len(wtext) + (1 if len(group) > 1 else 0)
            if group:
                cues.append(_words_group_cue(group, offset_sec))
        else:
            text = seg.get("text")
            if isinstance(text, str) and text.strip():
                cues.append(SubtitleCue(
                    start_sec=offset_sec + seg_start / 1000.0,
                    end_sec=offset_sec + seg_end / 1000.0,
                    text=text.strip(),
                ))
    cues.sort(key=lambda c: c.start_sec)
    return cues


def _words_group_cue(group: List[dict], offset_sec: float) -> SubtitleCue:
    """Cue de um grupo de palavras: primeiro start → último end."""
    return SubtitleCue(
        start_sec=offset_sec + group[0]["start_ms"] / 1000.0,
        end_sec=offset_sec + group[-1]["end_ms"] / 1000.0,
        text=" ".join(w["text"] for w in group),
    )


# ─────────────────────────────────────────────
# Wrapping
# ─────────────────────────────────────────────

def wrap_cue_text(text: str) -> str:
    """Quebra o texto do cue em até MAX_LINES linhas (~MAX_LINE_CHARS)."""
    words = text.split(" ")
    lines: List[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if len(cand) <= MAX_LINE_CHARS:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    # Blocos já foram limitados a ~MAX_BLOCK_CHARS; se ainda exceder,
    # funde as excedentes na última linha (fallback patológico).
    if len(lines) > MAX_LINES:
        lines = lines[: MAX_LINES - 1] + [" ".join(lines[MAX_LINES - 1:])]
    return "\\N".join(lines)


# ─────────────────────────────────────────────
# Escaping
# ─────────────────────────────────────────────

def escape_ass_text(text: str) -> str:
    """
    Escapa texto do usuário para uma linha Dialogue ASS.

    Estratégia (verificada empiricamente no libass real):

    1. '\\' do usuário seguido de letra de controle ASS (N, n, h) ou de
       chave recebe um espaço de largura zero (ZWSP) — neutraliza \\N,
       \\n, \\h e \\{/\\} sem alterar o texto visível;
    2. '{' e '}' recebem o prefixo '\\' — blocos como {\\pos(0,0)}
       renderizam como texto literal e nunca executam override tags;
    3. newlines reais do texto viram \\N intencional (quebra de linha).
    """
    # 1) Backslash do usuário: o libass renderiza '\' literalmente antes
    #    de qualquer caractere exceto N, n, h e { } — nesses casos um
    #    espaço de largura zero impede que '\N' vire quebra de linha ou
    #    que '\{' seja consumido como escape de chave.
    out = re.sub(r"\\(?=[Nnh{}])", "\\\u200b", text)
    # 2) Chaves: '\{' / '\}' renderizam chaves literais e nunca abrem um
    #    bloco de override — verificado empiricamente no libass 0.17.3.
    #    Feito DEPOIS do passo 1 para que os '\' inseridos aqui não sejam
    #    tocados pelo regex.
    out = out.replace("{", "\\{").replace("}", "\\}")
    # 3) Quebras de linha reais do texto viram \N intencional.
    out = out.replace("\r\n", "\\N").replace("\n", "\\N").replace("\r", "\\N")
    return out


def escape_ffmpeg_filter_path(path: str) -> str:
    """
    Escapa path absoluto para uso como valor de opção de filtro FFmpeg
    (ex.: subtitles='<path>').

    Estratégia (verificada empiricamente contra o libass/FFmpeg real):
    - separadores viram '/';
    - ':' é escapado como '\\:' — NECESSÁRIO mesmo dentro de aspas,
      pois o valor do filtro subtitles é re-parseado e o ':' do drive
      seria tratado como separador de opção;
    - "'" vira '\\''  (escape dentro de aspas);
    - o path inteiro vai entre aspas simples, protegendo espaços,
      parênteses, colchetes, vírgulas e outros metacaracteres.
    """
    p = os.path.abspath(path).replace("\\", "/")
    p = p.replace(":", "\\:").replace("'", "\\'")
    return f"'{p}'"


def choose_ass_path(output_dir: str, filename: str) -> str:
    """
    Escolhe o path do .ass para a cena.

    O parser de filtros do FFmpeg não consegue representar "'" de forma
    confiável (verificado empiricamente no binário imageio-ffmpeg 7.1):
    qualquer estratégia de aspas/escape tem o apóstrofo engolido. Quando o
    diretório de saída contém apóstrofo, o .ass é desviado para um
    diretório temporário sanitizado; nesse caso o caller é responsável por
    removê-lo após o render (fica fora do job dir).

    O apóstrofo também pode estar no próprio filename — por isso o arquivo
    staged recebe um nome interno independente e seguro
    (subtitle_<uuid>.ass): sem apóstrofo, sem separadores, sem traversal,
    único entre renders concorrentes.
    """
    candidate = os.path.join(output_dir, filename)
    if "'" not in os.path.abspath(candidate):
        return candidate
    staged = tempfile.mkdtemp(prefix="asm_sub_")
    if "'" in os.path.abspath(staged):
        shutil.rmtree(staged, ignore_errors=True)
        raise ValueError(
            "Diretorio temporario contem apostrofo: o FFmpeg nao consegue "
            "abrir arquivos de legenda nesse caminho"
        )
    safe_name = f"subtitle_{uuid.uuid4().hex}.ass"
    return os.path.join(staged, safe_name)


def cleanup_ass_path(path: str, output_dir: str) -> None:
    """
    Remove o .ass temporário da cena. Quando ele foi desviado para fora do
    job dir (path com apóstrofo), remove também o diretório staged.

    O diretório staged é removido mesmo se o .ass nunca chegou a existir
    (ex.: write_ass falhou) — mas somente se for um diretório asm_sub_*
    criado por choose_ass_path, nunca um diretório arbitrário.
    """
    try:
        os.remove(path)
    except OSError:
        pass
    if os.path.abspath(path).startswith(os.path.abspath(output_dir) + os.sep):
        return
    parent = os.path.dirname(os.path.abspath(path))
    if os.path.basename(parent).startswith("asm_sub_"):
        try:
            os.rmdir(parent)
        except OSError:
            pass


# ─────────────────────────────────────────────
# Geração do .ass
# ─────────────────────────────────────────────

def _fmt_ass_time(sec: float) -> str:
    """Formata segundos como H:MM:SS.CC (centésimos — padrão ASS)."""
    cs = max(0, int(round(sec * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def _font_size(size: str, height: int) -> int:
    base = _FONT_SIZES_1080.get(size, _FONT_SIZES_1080["medium"])
    scaled = round(base * height / 1080)
    return max(MIN_FONT_SIZE, scaled)


def build_ass(
    cues: List[SubtitleCue],
    width: int,
    height: int,
    position: str = "bottom",
    size: str = "medium",
    background: bool = True,
) -> str:
    """Monta o conteúdo completo do arquivo .ass para a resolução do render."""
    fontsize = _font_size(size, height)
    margin_v = round(height * 0.05)     # safe area inferior ~5%
    margin_lr = round(width * 0.03)     # margens laterais ~3%
    if background:
        # BorderStyle 3 = caixa opaca; BackColour com alpha ~59% (0x96).
        # No libass o campo Outline vira padding da caixa: outline=0 deixaria
        # a caixa colada atras dos glifos (invisivel em fundo claro).
        box_pad = max(2, round(fontsize * 0.2))
        border_style, outline, shadow, back = 3, box_pad, 0, "&H96000000"
    else:
        border_style, outline, shadow, back = 1, 2, 1, "&H80000000"

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Arial,{fs},&H00FFFFFF,&H000000FF,&H00000000,{back},"
        "0,0,0,0,100,100,0,0,{bs},{ol},{sh},2,{ml},{mr},{mv},1".format(
            fs=fontsize, back=back, bs=border_style, ol=outline, sh=shadow,
            ml=margin_lr, mr=margin_lr, mv=margin_v,
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text",
    ]
    for cue in cues:
        text = wrap_cue_text(escape_ass_text(cue.text))
        lines.append(
            "Dialogue: 0,{start},{end},Default,,0,0,0,,{text}".format(
                start=_fmt_ass_time(cue.start_sec),
                end=_fmt_ass_time(cue.end_sec),
                text=text,
            )
        )
    return "\n".join(lines) + "\n"


def write_ass(
    cues: List[SubtitleCue],
    path: str,
    width: int,
    height: int,
    position: str = "bottom",
    size: str = "medium",
    background: bool = True,
) -> str:
    """Grava o .ass em UTF-8 com BOM (detecção mais segura no Windows)."""
    with open(path, "w", encoding="utf-8-sig", newline="\n") as f:
        f.write(build_ass(cues, width, height, position, size, background))
    return path
