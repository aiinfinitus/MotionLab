# Narração Persistida no Render Final (Fase 9B2)

Documento do modelo temporal e das decisões de integração da narração
de `AnimatedScenePackage` v2 (persistida no `.asmproj` v5) dentro do
pipeline de render existente do AnimatedSlidesMaker.

## Escopo

Entrada já validada pela Fase 9B1: `scene.narration = {scene_id,
lead_in_ms, tail_hold_ms, timing, attachment}` + áudio de narração como
asset do projeto (`audio_source="imported"`). Esta fase consome esse
bloco no render — **sem** novo motor, sem TTS, sem providers, sem rede.

## Entrypoint e fluxo

```
POST /api/slide-video/render
  → bind_client_narration()        (mesma porta do save: embedded /
                                    descritor / sidecar + SHA do áudio)
  → process_slide_job
    → render_scene() por cena
        → _verify_narration_integrity()   (gate de render)
        → _render_narrated_timing()       (modelo temporal)
        → _prepare_subtitles()            (cues do timing)
        → _build_scene_video()            (freeze_last forçado)
    → render_project() → concat | merge_scenes_with_transitions()
    → mix_background_music()              (sidechain ducking)
  → final.mp4
```

## Gate de integridade de render

`_verify_narration_integrity` roda **antes de qualquer composição
FFmpeg** e revalida o bloco embedded (`validate_narration_block` —
estrutura, `scene_id` consistente, `attachment.narration_sha256 ==
SHA-256 canônico do timing`) e então compara `attachment.audio_sha256`
com o SHA-256 real dos bytes do áudio resolvido.

- Erros ao chamador são sanitizados (sem path, stack ou internals);
  o detalhe vai apenas ao log.
- Áudio ausente → falha explícita; nunca fallback silencioso para
  vídeo-only.
- O endpoint também verifica a identidade (bind + `_verify_audio_identity`),
  portanto a falha é detectada tanto na requisição quanto no renderer
  (defesa em profundidade para callers diretos de `render_scene`).

## Autoridade temporal

Para cena narrada:

```
duração da cena = lead_in_ms + timing.duration_ms + tail_hold_ms
```

- **Vídeo é a autoridade visual**: `target_duration` = duração real do
  stream de vídeo, validada contra o modelo com tolerância de um frame
  real do vídeo + 1 ms (mesma política do importer,
  `VIDEO_FRAME_SLACK_MS`). Divergência material → render rejeitado.
- **Áudio é a autoridade de fala**: a narração entra em `lead_in_ms`
  relativo ao início da cena — nunca em `silence_before` nem t=0. O
  áudio final é `silêncio(lead) + narração + padding(tail)`; nada é
  esticado (`atempo`/`rubberband` nunca usados) e nada é re-trimado —
  `trim_trailing_silence` é desligado para cenas narradas porque o
  timing declarado é autoridade. `loudnorm` respeita
  `settings.normalize_narration` (ganho, não duração).
- **Duração de áudio**: medida (ffprobe) deve ficar dentro de 100 ms
  de `timing.duration_ms` (política `AUDIO_DURATION_TOLERANCE_MS` do
  importer); narração que excederia `lead + janela` além da tolerância
  é rejeitada.
- **Playback mode**: cena narrada renderiza com semântica
  `freeze_last` — o vídeo importado já possui a duração correta; nunca
  retimado por loop/trim. Fim da fala ≠ fim da cena: o tail_hold é
  silêncio visual, sem pad de fala nem loop de narração.

## Política de áudio

| Combinação | Comportamento |
|---|---|
| narration + áudio importado (ref `audio`) | narração é a faixa falada; áudio original do MP4 não entra no mix |
| narration + `keep_original_audio` | rejeitado (400 no endpoint; FFmpegError no renderer) |
| narration + `narration_text` (TTS) | rejeitado (400 — combinação ambígua); TTS nunca é invocado |
| narration sem áudio resolvível | rejeitado (400 / "áudio de narração ausente") |
| cena comum sem narration | comportamento legado intacto (TTS/import/original/silent) |

O endpoint só faz bind de narration quando a cena usa áudio importado
(front-end envia `scene.narration` apenas com `source === 'import'`).

## Legendas (prioridade de fonte)

1. `subtitle_mode="custom"` → `subtitle_text` estimado na janela da
   narração `[lead_in, lead_in + duração medida]` (comportamento legado).
2. `auto`/`inherit` + cena narrada → **`build_timed_cues(timing,
   offset=lead_in)`** — cues do `NarrationTiming`:
   - `words[]` presente → agrupamento legível com o limite existente
     `MAX_BLOCK_CHARS`; o cue cobre primeiro `start_ms` → último
     `end_ms` do grupo (sem uma legenda por palavra, sem re-estimativa);
   - segmento sem `words` → um cue por segmento com seu próprio
     `[start_ms, end_ms]` — **nenhum timestamp de palavra fabricado**.
   - Timestamps são deslocados por `lead_in` para a timeline da cena;
     nada se estende pelo tail hold salvo o próprio timing.
3. Cena sem narration → `build_cues` estimado por peso (inalterado).

Legendas são queimadas por cena (`.ass` temporário único, cleanup
garantido) — offsets globais de projeto são emergentes da concatenação
e respeitam as transições (overlap visual durante o blend).

`captions_enabled=false` / `subtitle_mode="none"` → narração renderiza
sem gerar arquivo de legenda.

Nota de estilo: `build_ass(background=True)` usa `BorderStyle=3` (caixa
opaca). No libass o campo `Outline` dessa combinação funciona como
padding da caixa — com `Outline=0` a caixa ficava colada aos glifos e a
legenda branca era invisível sobre fundos claros (defeito pré-existente
que afetava igualmente legendas de TTS legado). A caixa agora recebe
padding proporcional ao corpo (`max(2, fontsize*0.2)`), sem alterar
cores, posição ou tamanho.

## Transições

`compute_audio_boundary_trims` aceita budgets por cena:
`head_budgets[i]`/`tail_budgets[i]` = `lead_in`/`tail_hold` para cenas
narradas, `silence_before/after` globais para as demais. Assim a
compactação de silêncio de fronteira remove apenas silêncio real do
pacote — fala nunca é cortada nem crossfaded; transição que excede o
headroom é rejeitada com erro explícito.

## Música e ducking

Sem mudança de algoritmo: `mix_background_music` aplica
`sidechaincompress` keyed pela faixa de áudio do vídeo merged. Como a
narração só ocupa o domínio `[lead_in, lead_in+duration]`, o ducking
segue a fala naturalmente — lead-in toca música em nível normal, fala
ducka, tail-hold retorna conforme release do compressor.

## Boundaries explícitas

- O render **não** usa o pacote original, o Scene Engine, a rede nem
  providers — apenas assets do projeto + bloco persistido.
- `.asmproj` permanece v5; `AnimatedScenePackage` permanece v2.
- Nenhuma nova dependência; o resolver FFmpeg/FFprobe é inalterado.
