# Fase 6 — Música de Fundo e Mixagem Avançada

Documento técnico da implementação. Estado: implementado em
`feature/phase6-music-mixing` (não mergeado).

## 1. Arquitetura

A música é **global ao projeto**: aplicada uma única vez sobre o
`merged_temp.mp4` (pós-concatenação de todas as cenas), nunca por cena.
Isso garante trilha contínua entre cenas e sidechain sobre o envelope de
voz completo (incluindo `silence_before`/`silence_after` e pausas).

```
cenas renderizadas
  → concat + re-encode uniforme → merged_temp.mp4
  → slide_render/background_music.py
       probe vídeo (duração D, has_audio)
       probe música (stream de áudio, duração)
       loudnorm 2-pass → music_normalized.wav (no job dir)
       passada única FFmpeg:
         [1:a] atrim=0:D, afade_in, afade_out, volume  → música preparada
         (ducking ON) [mus][voz]sidechaincompress → [ducked]
         [voz][ducked|mus] amix=inputs=2:duration=first:normalize=0
         → alimiter → [aout]
       -c:v copy · AAC 48 kHz stereo · -movflags +faststart · -t D
  → final.mp4
```

`project_renderer.render_project` só cria `merged_temp.mp4`, chama
`mix_background_music` quando `music_config.path` existe e devolve
`final.mp4`. Sem música, `merged_temp.mp4` vira `final.mp4` (inalterado).

## 2. `.asmproj` v3 — bloco `music`

`CURRENT_PROJECT_VERSION = 3`. Bloco de primeiro nível (fora de
`settings`):

```json
"music": {
  "source": "none",          // none | library | imported
  "library_id": null,        // obrigatório se source=library
  "asset": null,             // AssetRef, obrigatório se source=imported
  "volume": 0.50,            // float [0.0, 1.0], não-bool
  "ducking_enabled": true,   // bool estrito
  "fade_in_sec": 1.0,        // [0.0, 10.0]
  "fade_out_sec": 2.0        // [0.0, 10.0]
}
```

Modelo: `ProjectMusic` (`slide_project/models.py`), com campos derivados
não persistidos: `music_missing`, `expected_music_path`,
`resolved_music_path`.

Regras de consistência validadas em `validator._validate_music`:
`source=none` exige `library_id`/`asset` nulos; `library` exige
`library_id` e `asset` nulo; `imported` exige `asset` e `library_id`
nulo. `NaN`/`±Infinity`, bool-como-número e strings são rejeitados.

## 3. Migrações

- `v1 → v2 → v3` (cadeia existente + `_migrate_v2_to_v3`)
- `v2 → v3` direto
- **Anti-smuggling**: um manifesto `version=2` contendo bloco `music`
  v3 tem o bloco descartado e reconstruído apenas dos campos legítimos.
- **Legado**: `settings.bg_music`/`bg_music_volume` mapeados:
  - ausente/`"none"` → `source=none` (defaults 0.50/true/1.0/2.0)
  - faixa conhecida (`upbeat.mp3`, `feliz.mp3`, `corporate.mp3`,
    `corporativo.mp3`, `inspiring.mp3`, `lofi.mp3`, `misterio.mp3`) →
    `source=library` com ID canônico
  - faixa desconhecida (ex.: `calm.mp3`) → `source=none`
  - `bg_music_volume` válido em [0,1] é preservado; inválido → 0.50
- `bg_music`/`bg_music_volume` são removidos de `settings` no v3
  (fonte única de verdade). Nenhum outro setting é perdido.

## 4. Biblioteca interna

`static/audio/library.json` — 4 faixas canônicas (dedup por md5 do gate;
arquivos duplicados não foram removidos nesta fase):

| id | filename | license_status |
|---|---|---|
| corporate | corporativo.mp3 | unconfirmed |
| inspiring | inspiring.mp3 | unconfirmed |
| upbeat | upbeat.mp3 | unconfirmed |
| misterio | misterio.mp3 | unconfirmed |

**LICENÇA NÃO CONFIRMADA** para todas — sem LICENSE/attribution no repo.
Não afirmar uso comercial; distribuição dessas faixas fica bloqueada até
regularização. O frontend recebe `id`/`label`/`license_status` via
`GET /api/slide-video/music-library` e envia apenas `library_id`; o
backend resolve `id → filename → static/audio/` (nunca aceita
filename/path do cliente). ID desconhecido → HTTP 400.

A opção inválida `calm.mp3` foi removida do fluxo/UI.

## 5. Música importada

- Upload: `POST /api/slide-video/import-music` (campo `audio`) →
  `UPLOADS_DIR/slide_music/`; nome interno seguro + `original_name` só
  como metadado visual.
- Extensões: as já definidas por `ALLOWED_AUDIO_EXTENSIONS`
  (mp3/wav/m4a/aac/ogg).
- Validação no upload: extensão, tamanho > 0, e probe real exigindo
  stream de áudio (arquivo sem áudio → 400).
- O arquivo original é preservado — **não há normalização no upload**;
  a normalização ocorre em render, mantendo o projeto reproduzível.
- Persistência: `music.asset` usa `AssetRef` + `resolve_asset_ref` +
  `allowed_media_roots(project_id)` — mesmo esquema das cenas; paths
  arbitrários, traversal e cross-project são rejeitados.
- `field="music"` no endpoint de relink: novo arquivo vai para
  `PROJECTS_DIR/<id>/assets/` e atualiza só `music.asset`.

## 6. Missing / relink / Save As

- Projeto com música ausente **abre normalmente**; `music_missing=true`
  e `expected_music_path` expostos via `project_to_client` (estado
  derivado, não persistido). Render com música imported ausente → erro
  explícito (nunca fallback silencioso).
- Relink restaura `music.asset` e marca o projeto dirty.
- `copy_project_local_assets` cobre `music.asset`: Save As copia a
  música de `PROJECTS_DIR/<A>/assets/` para `PROJECTS_DIR/<B>/assets/`
  e re-aponta a ref (mesmo contrato das cenas; teste real remove o
  asset de A e B continua válido).

## 7. Loudness, volume, ducking, limiter

- **Voz**: `-16 LUFS / TP -1.5` por cena (intacto, etapa anterior).
- **Música**: `loudnorm` 2-pass para `I=-23.0, TP=-3.0, LRA=11.0`
  → WAV intermediário no job dir. Fallback: falha de medição/aplicação
  → warning + arquivo original (nunca vazio, nunca silencioso).
- **Volume**: ganho linear pós-normalização. `0.0`=mute, `0.5`≈-6 dB,
  `1.0`=unitário. Default de novos projetos: **0.50** (UI 0–100%).
- **Ducking**: `sidechaincompress` com
  `threshold=0.02, ratio=6, attack=20ms, release=500ms, detection=rms`
  (constantes internas; UI expõe apenas ON/OFF). Silêncio real no
  foreground não reduz a música; recuperação validada em teste.
- **Mix**: `amix=inputs=2:duration=first:normalize=0` — elimina a
  atenuação implícita de ~6 dB da voz do `normalize` default.
- **Limiter**: `alimiter=limit=0.891251` (~-1 dBFS), `attack=5ms,
  release=50ms, level=false` — sem auto-level que alteraria o balanço.
- Saída de áudio: **AAC 48 kHz estéreo**; `-t D` (sem música após o
  último frame).

## 8. Fades, loop/trim

- Defaults `fade_in=1.0s`, `fade_out=2.0s`, limites [0, 10s].
- `_clamp_fades`: se `in+out > D`, ambos reduzidos proporcionalmente
  (razão preservada); nunca duração negativa.
- Loop: **apenas `-stream_loop -1`** no input da música (sem `aloop` —
  o gate identificou acúmulo de buffer do `aloop` com input infinito);
  `atrim=0:D` limita à duração exata. Música mais longa → trim; igual →
  uso direto.
- **Seam**: sem crossfade nesta fase. Auditado no E2E: descontinuidade
  abaixo do pior delta natural do conteúdo →
  *NONBLOCKING — loop crossfade futuro*.

## 9. Faststart e cor

Comando final inclui `-movflags +faststart` (correção do finding do
gate: saída antiga tinha `moov` após `mdat`). Teste parseia boxes
top-level reais: `moov < mdat`. Vídeo via `-c:v copy` preserva H.264,
yuv420p, range tv, BT.709 completo — verificado por ffprobe antes/depois.

## 10. Segurança

- `library_id` resolvido server-side; filename nunca vem do cliente.
- `asset_path` só dentro de `allowed_media_roots(project_id)`
  (realpath + commonpath): traversal e cross-project → 400.
- Upload: `secure_filename`, extensão whitelisting, probe de áudio.
- XSS: `original_name` sanitizado; UI usa `textContent`.
- `music` block validado também em `project_from_client`
  (`_music_from_client`): tipos e ranges rejeitados no save.

## 11. Cancelamento e cleanup

Toda chamada FFmpeg passa por `run_ffmpeg` com `job_id` +
`cancelled_check` (normalização, mix). Cancelamento mata o subprocesso,
não serve saída parcial e o `_cleanup_job_dir` do `slide_processor`
remove o job dir (incluindo `music_normalized.wav`). Nenhum temporário
fora do job dir — nunca em `PROJECTS_DIR`, repo ou `static/audio`.

## 12. Erros explícitos

`MusicError`/HTTP 400 para: `library_id` inválido, asset imported
ausente, arquivo sem stream de áudio, duração ≤ 0, extensão não
permitida, arquivo corrompido, path não autorizado, falhas fatais de
FFmpeg. Música configurada nunca é ignorada silenciosamente.

## 13. Testes

`tests/test_phase6_music.py` — **77 testes** organizados em:
validação do bloco v3 (18), migrações (11), biblioteca (4), mixagem real
com FFmpeg (22: ducking objetivo ≥8 dB, recuperação, mute, normalize=0,
loop/trim/equal, fades, clamp, limiter, AAC, faststart, BT.709, vídeo
sem áudio, cleanup, cancelamento, corrupto, concorrência), normalização
(4), endpoints (13), persistência/Save As/missing/render (5).

## 14. E2E

`D:\AnimatedSlidesMaker-Test-Artifacts\phase6\` — projeto real de 3
cenas (voz determinística + legenda auto / áudio importado + legenda
custom / silenciosa sem legenda), música custom de ~5 s exigindo loop,
`volume=0.50`, ducking ON, fades 1.0/2.0, fluxo save v3 → reload →
render via `process_slide_job`. Evidências: `e2e_results.json`,
`e2e_final.mp4`, `e2e_final_noduck.mp4` (referência), WAVs do seam,
frames de legenda.

## 15. Limitações conhecidas

- **PREEXISTING BUG — `audio_source=original`**: `keep_original_audio`
  não chega ao output ("original" vira silêncio). Bug anterior à Fase 6,
  fora do escopo — não corrigido nem agravado pelo mixer. Deve ser
  tratado antes do release comercial.
- Crossfade de loop não implementado (seam auditado como não-severo).
- Preview de mix no browser: fora de escopo (preview = player simples
  da faixa isolada).
- Parâmetros de ducking/limiter não são expostos na UI.
- Faixas da biblioteca com licença não confirmada: uso bloqueado para
  distribuição até regularização.
