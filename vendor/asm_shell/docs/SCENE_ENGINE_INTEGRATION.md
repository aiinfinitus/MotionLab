# ASM Scene Engine — Integração (AnimatedScenePackage v1 + v2)

Fase 9A. O importer `slide_import.scene_package` aceita pacotes
`AnimatedScenePackage` produzidos externamente — incluindo pacotes
narrados gerados pelo ASM Scene Engine — sem acoplamento a nenhum
produtor ou provider.

## Versões suportadas

| version | conteúdo | status |
|---|---|---|
| 1 | `manifest.json` + `scenes/*.mp4` (visual-only) | suportado, congelado |
| 2 | v1 + bloco `narration` opcional por cena | suportado |
| ≥3 | futuro | rejeitado (`ScenePackageVersionError`) |

A validação de v1 é estritamente a original: chave `narration` em
manifest v1 é rejeitada (strict keys).

## Pacote v2

```
package-root/
    manifest.json
    scenes/scene-001.mp4  ...
    narration/
        scene-001.audio.wav      # bytes de narração (wav|mp3|m4a|aac|ogg|flac)
        scene-001.timing.json    # ASMNarrationTiming v1
        scene-001.attachment.json  # ASMNarrationAudioAttachment v1
```

Cena v2 com narração:

```json
{"id": "scene-001", "video": "scenes/scene-001.mp4",
 "narration": {"audio": "narration/scene-001.audio.wav",
               "timing": "narration/scene-001.timing.json",
               "attachment": "narration/scene-001.attachment.json",
               "lead_in_ms": 0, "tail_hold_ms": 499}}
```

- `narration` opcional por cena — pacotes mistos são válidos.
- `lead_in_ms`/`tail_hold_ms` (opcionais, padrão 0): padding visual
  fora do domínio narrado.

## Validação de narração (antes de qualquer cópia)

Espelho Python dos contratos TypeScript — nenhum runtime Node:

1. **Paths**: POSIX relativo, somente sob `narration/`, stem igual ao do
   vídeo (`scenes/scene-001.mp4` → `narration/scene-001.*`), realpath +
   commonpath — traversal, absolutos, `\`, symlinks externos rejeitados.
2. **Timing**: formato/versão, `scene_id`, duração >0, segmentos
   ordenados sem overlap, words contidas, limites de tamanho.
3. **Attachment**: formato/versão, `scene_id`, SHA-256 hex, media keys.
4. **Integridade**: `attachment.narration_sha256` == SHA-256 da
   serialização canônica do timing (espelho de `stableStringify`);
   `attachment.audio_sha256` == SHA-256 dos bytes do áudio.
5. **Mídia**: ffprobe no áudio — container/codec/sample_rate/channels
   == `attachment.media`; duração probeada ≈ `attachment.duration_ms`
   (≤2 ms); `|audio_ms − timing.duration_ms| ≤ 100 ms` (política 8C).
6. **Vídeo**: `|video_ms − (lead_in + timing + tail_hold)| ≤ 1 frame
   real + 1 ms` (quantização final de frame — tolerância derivada do
   FPS probeado, não arbitrária).

## Import

- **Atomicidade**: validação completa → staging → `os.replace`. Falha
  em qualquer cena aborta o pacote inteiro; staging removido.
- **Posse**: vídeo/áudio/JSONs são copiados para o destino gerenciado
  (`UPLOADS_DIR/scene_packages/<uuid>/` no fluxo do endpoint) —
  re-hash e re-probe do áudio após a cópia (TOCTOU). Apagar o pacote
  original não afeta a mídia importada.
- **Ordem/identidade**: ordem do manifest preservada; `source_id`
  mantém o id do pacote (o ASM gera seus próprios ids de cena).
- **Provider-neutral**: nenhum branch por produtor/provider — Edge,
  Kokoro ou WAV manual seguem o mesmo caminho. Nenhuma TTS, rede ou
  código do pacote é executada durante o import.

## Persistência (.asmproj v4 — sem bump)

O áudio de narração entra pelo modelo existente:
`audio_source="imported"` + `audio_path`/`audio_ref`. Save/reload
preserva vídeo+áudio+ordem (verificado em
`tests/test_phase9a_narrated_package.py`).

Os arquivos `timing.json`/`attachment.json` ficam no diretório
gerenciado do import e são devolvidos na resposta do endpoint
(`scenes[].narration.{audio_path,timing_path,attachment_path,...}`),
mas **não são referenciados pelo .asmproj** — persistir timing no
projeto exigiria decisão de schema (avaliar em fase futura).

## Endpoint

`POST /api/slide-video/import-scene-package` — wire format v2 aditivo:

- `manifest`, `video_count`/`video_{i}`/`video_path_{i}` — como v1;
- `extra_count`/`extra_{i}`/`extra_path_{i}` — recursos de narração
  (paths restritos a `narration/`, sufixos contratuais, limites
  próprios: JSON ≤ 256 KiB, áudio ≤ 256 MiB, extras totais ≤ 1 GiB).

Resposta: `scenes[].narration` presente apenas em cenas narradas.

## O que NÃO está implementado (fases futuras)

- Mixagem final narração↔vídeo↔música (compositing) — Phase 9B.
- Renderização de legendas a partir do NarrationTiming.
- UI de import (wizard/seletor) — Phase 9C.
- Nenhuma mudança em música, ducking, transições ou render final.

## Testes

- `tests/test_phase9a_narrated_package.py` — 38 casos: narrado,
  visual-only v2, misto, hashes, durações, corpus malicioso,
  atomicidade, save/reload, endpoint, sem-rede.
- `tests/test_phase9_scene_package.py` — v1 intacto (versão futura
  agora é ≥3).
- Prova cross-repo (artefatos, fora do repo):
  `D:\ASM-Scene-Engine-Test-Artifacts\phase-9a\` — pacote exportado pelo
  Scene Engine importado pelo importer real com SHA-256 preservado,
  incluindo WAV/MP4 reais de Edge e Kokoro (Phase 8E).
