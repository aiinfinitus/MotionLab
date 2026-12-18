# Migracao — do shell vendorizado para o app

O shell em `vendor/asm_shell/` vem do `AnimatedSlidesMaker`, que por sua vez
deriva do `whiteboardmaker-desktop`. Ele ja funciona (fila, projetos, TTS,
FFmpeg, legendas, transicoes, empacotamento, testes). O trabalho aqui e
**recortar, renomear e reaproveitar** — nao reescrever.

## Mapa: o que usar, o que descartar

| Pasta vendorizada | Destino | Observacao |
|---|---|---|
| `app_desktop.py`, `run.py` | `src/app/` | renomear identidade, remover `whiteboard` legado, manter rotas de slide-video |
| `config/settings.py` | `src/app/config/` | `APP_NAME`, `APP_VERSION`, diretorios de AppData, flags de licenca |
| `local_render/job_queue.py`, `processor.py` | `src/app/local_render/` | fila de jobs: base do produto |
| `slide_render/` | `src/app/slide_render/` | FFmpeg: normalizacao, legendas ASS, transicoes, efeitos, musica/ducking |
| `slide_import/` | `src/app/slide_import/` | importador de pacote de cena v1/v2 — **nao contorne** |
| `slide_project/` | `src/app/slide_project/` | `.asmproj` v5 → `.proj` v6 |
| `engine/kokoro_tts.py`, `engine/audio.py` | `src/app/engine/` | TTS local + normalizacao/duracao |
| `engine/render.py`, `vectorize.py`, `hand.py` | **descartar** | motor whiteboard legado (nao e o produto novo) |
| `planner/` | `src/app/planner/` (ou `src/motionlab/director/`) | referencia de padrao: adapters, schema, validacao, BYOK/DPAPI |
| `ai/` | **descartar** (por enquanto) | geracao de imagem por provider — fora do MVP |
| `utils/`, `tools/`, `update_client/`, `license_client/` | `src/app/...` | ffmpeg resolver, build/release, update, licenca (reativar na F5) |
| `templates/`, `static/` | `src/app/templates/` | UI: renomear, internacionalizar, repor do zero na F4/F5 |
| `tests/` | `src/app/tests/` | hundreds de casos; ajustar ao novo namespace |
| `assets/` (icones, maos) | `src/app/assets/` | modelo Kokoro **nao** versionado (baixado/staged) |
| `packaging/scene_engine/manifest.json` | `src/app/packaging/scene_engine/` | manifesto de runtime com hashes |

## Ordem sugerida de migracao

1. **Identidade** — `APP_NAME`, `APP_VERSION`, `AppData`, executavel, Inno
   (`AppName`, `AppId`, `DefaultDirName`), icones, banner do `run.py`.
2. **Namespace** — `AnimatedSlidesMaker` → novo nome em codigo, templates,
   testes e docs (use `rg -n "AnimatedSlidesMaker"`).
3. **Cortar legado** — remover motor whiteboard (imagens → desenho a mao),
   `/upload`, `/upload_batch` e o motor `local_render/pipeline.py` legado,
   mantendo o caminho de cenas (`/api/slide-video/*`).
4. **Ligar o novo nucleo** — `src/motionlab/director` no endpoint de "novo
   video"; `src/motionlab/contracts/compile.py` gerando `ScenePlan`;
   `src/motionlab/illustration` renderizando; `src/motionlab/sync` aplicando
   o `SyncPlan`.
5. **TTS no fluxo** — `engine/kokoro_tts.py` por cena, com timestamps por
   palavra; se o provider nao der timestamps, cai no alinhamento local.
6. **Empacotamento** — `tools/build_release.py` + `tools/stage_scene_engine.py`
   + FFmpeg/FFprobe com hash; testes de instalacao e desinstalacao.

## Riscos

- **Testes quebram com o rename.** hundreds de casos citam nomes; renomeie em
  lote e rode a suite antes de comecar a mexer no conteudo.
- **Divida entre o engine (Node) e o app (Python).** A fronteira e o
  `ScenePlan`/pacote v2; nunca importe Node dentro do Flask.
- **Legado whiteboard e grande.** Corte pelo que o produto novo usa, nao pelo
  que e "interessante".
