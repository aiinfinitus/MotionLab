# Procedencia e licencas

Cada peca deste repositorio veio de algum lugar. Este arquivo registra a
origem, a licenca e o que **nao** foi copiado — para o `NOTICE` do produto e
para a revisao juridica da F5.

## Codigo novo (nesta pasta)

| Caminho | Autor | Licenca |
|---|---|---|
| `src/motionlab/**` | escrito para este projeto | a definir no `LICENSE` do produto |
| `schemas/*.json` | idem | idem |
| `tools/*.py` | idem | idem |
| `docs/**` | idem | idem |

## Codigo herdado (vendorizado)

| Origem | Destino | Licenca / observacao |
|---|---|---|
| `AnimatedSlidesMaker/animatedslidesmaker-desktop` (derivado do `whiteboardmaker-desktop`) | `vendor/asm_shell/` | projeto do proprio usuario; revisar `LICENSE` do `whiteboardmaker-desktop` antes de distribuir |
| `ASM-Scene-Engine` (TypeScript, `UNLICENSED` no package.json) | `vendor/scene_engine/` | **UNLICENSED**: precisa de decisao de licenca propria antes de distribuir |
| `Kinetostory` (Node/ESM, bridges Kokoro e faster-whisper) | `vendor/kinetostory/` | revisar licenca do repo de origem |
| Pack "video-modelo" (HyperFrames, skills MIT, assets) | `reference/editorial_pack/` | codigo/skills MIT (ha `LICENSE-youtube-agent-skill.txt`); **trilha sonora CC BY 3.0** (exige credito); fontes OFL (Source Serif 4, JetBrains Mono) |

## Dependencias de terceiros (a resolver na F5)

| Item | Licenca | Decisao |
|---|---|---|
| FFmpeg / FFprobe | GPLv3 (build gyan.dev) | executar como executavel separado, subprocesso apenas (decisao ja tomada no ASM — `vendor/asm_shell/docs/FFMPEG_DISTRIBUTION_ARCHITECTURE.md`) |
| Kokoro (modelo + `kokoro-onnx`) | Apache-2.0 | modelo nao versionado; baixado/staged com hash |
| espeak-ng / phonemizer | GPLv3 (espeak) | decisao pendente: distribuir binario ou usar `phonemizer-fork` |
| edge-tts | servico online | usar so como fallback rotulado; revisar termos |
| faster-whisper / whisper.cpp | MIT / MIT | ok para redistribuicao |
| llama.cpp + Qwen2.5-3B/7B | MIT / Apache-2.0 | **ok**; modelo baixado com hash, nao versionado |
| Source Serif 4, JetBrains Mono | OFL | embutir com NOTICE |
| Chromium headless (Playwright) | BSD-3 | redistribuicao explicitamente adiada no ASM — resolver na F5 |

## O que NAO foi copiado (e por que)

| Item | Motivo |
|---|---|
| `venv/`, `venv_stable/` (1,3 GB) | ambiente local, nao fonte |
| `dist/`, `build/`, `InnoSetup_Output/` (1,4 GB) | artefatos de build |
| `packaging/scene_engine/runtime/` (540 MB) | runtime baixado/staged com hash |
| `assets/kokoro/kokoro-v1.0.fp16.onnx` (169 MB) | modelo pesado: baixa/staged com hash |
| `node_modules/`, `dist/` do Scene Engine | dependencias instaladas |
| `.mypy_cache`, `.pytest_cache`, `.ruff_cache`, `__pycache__` | cache |
| `scratch/`, `out*.mp4`, `test_*.wav`, `frame_*.jpg` | lixo de teste do projeto antigo |
| `.git/` dos repos de origem | historico nao se aplica aqui |

> Nota: os arquivos de lixo citados acima ainda estao em
> `vendor/asm_shell/` (copiados antes da limpeza). Remover com o launcher de
> lixeira (`rm -- "<caminho>"`) antes do primeiro commit.

## Checklist da F5 (licenca)

- [ ] `LICENSE` do produto + `NOTICE` de terceiros
- [ ] decisao sobre `UNLICENSED` do Scene Engine
- [ ] decisao espeak/phonemizer
- [ ] termos de uso do edge-tts
- [ ] proveniencia de toda musica/asset embutido
- [ ] licenca do modelo local exibida no app
- [ ] revisao juridica dos termos edge-tts/Kokoro/FFmpeg
