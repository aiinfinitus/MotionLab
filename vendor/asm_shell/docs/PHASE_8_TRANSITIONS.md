# Fase 8 — Transições e Efeitos Visuais

Implementação das transições entre cenas e dos efeitos visuais por cena
(motion + color), introduzindo o schema `.asmproj` **v4**.

## 1. Schema v4

`CURRENT_PROJECT_VERSION = 4` em `slide_project/migrations.py`.

`ProjectScene` ganhou quatro campos flat (sem bloco aninhado):

| Campo | Tipo | Default | Domínio |
|---|---|---|---|
| `transition_type` | str | `"cut"` | cut, fade, slide_left, slide_right, zoom |
| `transition_duration_sec` | float | `0.0` | 0.0–0.5 |
| `motion_effect` | str | `"none"` | none, zoom_in, zoom_out, pan_left, pan_right, ken_burns |
| `color_effect` | str | `"none"` | none, grayscale, warm, cool |

Os conjuntos canônicos vivem em `slide_project/models.py`
(`TRANSITION_TYPES`, `MOTION_EFFECTS`, `COLOR_EFFECTS`) e são importados
pelas demais camadas — não há listas divergentes.

**Semântica:** `transition_type` pertence à cena de SAÍDA — `A.transition_type`
define A→B. A última cena é sempre `cut`/`0.0` (canonicalizada no
frontend/`project_from_client`, rejeitada pelo validator se externa).

## 2. Migration v3→v4

`_migrate_v3_to_v4()`:

- **Anti-smuggling obrigatório:** para TODA cena, os quatro campos são
  sobrescritos com defaults (`cut`, `0.0`, `none`, `none`) — campos v4
  embutidos num manifesto que declara `version <= 3` são ignorados.
- **Settings legadas removidas:** `settings.transition_type` e
  `settings.transition_duration_sec` (placeholders v3 nunca usados pelo
  renderer) são `pop()`ados — nunca promovidos para as cenas. Projetos v3
  abrem visualmente idênticos (cut/0/none/none).
- `SlideVideoRenderSettings` não carrega mais campos de transição —
  eliminada a dual source; per-scene é a única fonte.

Version-aware: `schema_version < 4` trata os campos visuais como campos
futuros (não valida como v4; a migração injeta defaults). `> 4` segue
rejeitado por `ProjectVersionError`.

## 3. Validação

- Enum estrito para os três campos — strings como `fade;movie=evil` são
  rejeitadas; nada do manifesto entra literal em filter expressions
  (mapas internos apenas).
- `transition_duration_sec`: numérico real, bool rejeitado, finite,
  `0.0 <= t <= 0.5`. `cut` exige `0.0`; transição real exige `> 0.0`.
- Última cena deve ser `cut`/`0.0` — validator rejeita, frontend
  canonicaliza (`enforceLastSceneTransition` após reorder/move/drop) e
  o endpoint `/api/slide-video/render` rejeita payload que traga a
  última cena explicitamente non-cut (HTTP 400). Campos ausentes
  continuam valendo `cut`/`0.0` (compatibilidade com clientes antigos).
- **Audio safety cross-field:** para cada boundary não-cut,
  `t <= silence_after_sec + silence_before_sec` (defaults centralizados
  `0.7`/`0.3` em `models.py`). Rejeição clara, nunca corte de fala.
- Render-time repete os bounds com `output_duration_sec` real:
  `t <= min(durA, durB) - 1/fps`.
- **Cumulative overlap safety (runtime):** para cada cena i,
  `incoming_t + outgoing_t <= output_duration_sec_i - 1/fps`, onde
  `incoming_t` é a duração da transição da cena anterior (0 para cut/
  primeira cena) e `outgoing_t` a da própria cena (0 para cut/última
  cena). Sem essa regra, uma cena intermediária curta poderia ter as
  duas transições adjacentes se sobrepondo — o xfade seguinte começaria
  dentro do blend anterior e a cena nunca apareceria isolada.
  Implementado em `validate_transition_timeline` /
  `_check_cumulative_overlap` (transitions.py), chamado antes de montar
  o filter graph; erro `FFmpegError` identifica a cena, as durações e
  a janela segura.

## 4. Pipeline

```
scene source → fit/playback → motion → color → subtitles → scene MP4
scene MP4s → mixed transition chain → audio boundary compaction
          → merged_temp.mp4 → música/ducking → final.mp4
```

### Fast path

Todas as boundaries `cut/0` → concat demuxer atual (inalterado).

### Mixed path (`slide_render/transitions.py`)

- Normalização de cada input: `setpts=PTS-STARTPTS,fps=30` — `fps` por
  último, pois `setpts` depois de `fps` remove a negociação CFR.
- `cut` → `concat=n=2:v=1:a=0`. **`xfade duration=0` é proibido**
  (gate 8A: produz timeline truncada, não é cut).
- Transição real → `xfade=transition=<mapa interno>:duration=t:
  offset=current_duration - t`.
- Após TODA boundary (cut ou xfade): `setpts=PTS-STARTPTS,fps=30`
  novamente — a timebase propagada por concat/xfade não é confiável.
- Duração incremental: cut `+= dur`; xfade `+= dur - t`. Provado em
  chains de 5 e 7 cenas (±1 frame por boundary, quantização).

Mapa interno: `fade→fade`, `slide_left→slideleft`, `slide_right→slideright`,
`zoom→zoomin`. `cut` nunca chega ao xfade.

### Áudio — boundary-silence compaction

Não usa acrossfade. Para cada boundary A→B com `t`:

```
tail_trim_A = min(t, silence_after_sec)
head_trim_B = t - tail_trim_A        # exige <= silence_before_sec
```

Cada input vira `atrim=start=head:end=dur-tail,asetpts=PTS-STARTPTS` e
os segmentos são concatenados (`concat=v:0:a=1`). Fala 100% preservada;
silêncio insuficiente → `FFmpegError` determinístico, sem output parcial.

## 5. Efeitos de cena (`slide_render/effects.py`)

Aplicados em `_build_scene_video` sobre a timeline FINAL — `zoompan`/`crop`
usam `on`/`t` do output, então:

- **loop:** efeito continua sem reiniciar (denominador = frames da
  target_duration, não do source);
- **freeze_last:** câmera continua se movendo sobre o frame clonado;
- **trim:** efeito termina junto com `target_duration`.

| Efeito | Implementação |
|---|---|
| zoom_in/out | `zoompan` `z=min/max(1±0.08·on/frames)`, d=1, s=WxH |
| pan_left/right | `scale` ~110% (par) + `crop=WxH` com `x` linear em `t` |
| ken_burns | `zoompan` zoom 100→108% + drift `x` determinístico |
| grayscale | `eq=saturation=0` |
| warm/cool | `colortemperature` 4500K / 8500K (calibrado no gate 8A; `colorbalance` inerte nesta build — não usado) |

Ordem obrigatória: `fit → playback → motion → color → subtitles`. Legendas
não sofrem zoom/pan/cor.

## 6. Interações preservadas

- **Música/ducking:** mixed path produz `merged_temp.mp4` e converge no
  `mix_background_music()` existente — inalterado.
- **Legendas:** burn-in por cena; durante o xfade há blend curto dos dois
  textos — comportamento MVP documentado.
- **Cancelamento:** todo FFmpeg via `run_ffmpeg(job_id, cancelled_check)`;
  cancelamento limpa temporários e não gera final falso.
- **Codecs de saída:** H.264, 1920×1080, 30fps CFR, yuv420p, BT.709,
  AAC 48k stereo, `+faststart` — mesmo envelope das fases anteriores.

## 7. Limites conhecidos (não-blockers)

- `t ≤ 0.5s` por boundary; uma transição por boundary (o campo é da cena
  de saída).
- ~1 frame de quantização por boundary xfade na duração final.
- Blend de legendas durante a transição é visual e curto por design.
- Fora de escopo (release blockers preservados): licenças de música
  `UNCONFIRMED`; bug pré-existente `audio_source=original`.

## 8. Testes

`tests/test_phase8_transitions.py` (**91 testes, todos PASS**):

- enums, injeção de filtro, duration rules, last-scene, silence bounds;
- migration v1–v3→v4, anti-smuggling, legacy settings, roundtrip v4,
  v5 rejeitado;
- builders de efeitos e mapas internos;
- mixed chain real (5 cenas coloridas, fade+cut+slide) e alternada (7);
- compaction de áudio com silencedetect — fala preservada;
- rejeição por silêncio insuficiente; cancelamento;
- loop/freeze/trim com efeitos na timeline final; legendas após efeitos;
- fast path concat; endpoint `/render` com payloads hostis → 400;
- **cumulative overlap hardening (F8D):** cena intermediária inválida
  rejeitada antes de `run_ffmpeg`, threshold accept/reject, primeira/
  última cena, cut contribuindo zero, 5 cenas mistas, guarda de áudio
  vazio, render real do caso válido;
- **strict last-scene endpoint (F8D):** última cena explícita non-cut
  ou `cut` com `duration != 0` → HTTP 400; campos ausentes e cliente
  antigo → 200 com defaults;
- markers do template (controles, canonicalização, payloads).

Validação adicional:

- **Suíte completa: 446/446 PASS, exit code 0;**
- browser E2E real (Playwright + Chrome do sistema + servidor real):
  import, configuração, reorder, dirty, Save/Open, v3 compat, render
  pelo botão, download — output h264/1080p30/yuv420p/BT.709/AAC48k/
  faststart;
- browser hardening smoke: reorder mudando a última cena,
  canonicalização cut/0, Save/Open, render aceito pelo backend estrito;
- probe pós-hardening de 20 cenas: drift de duração **0.00 frames**.
