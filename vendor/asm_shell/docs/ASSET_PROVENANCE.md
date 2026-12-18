# Asset Provenance — AnimatedSlidesMaker

Ledger de proveniência dos assets visuais embutidos no pacote
distribuível (R3C-5). Todo arquivo listado aqui é entregue ao usuário
final via `build_desktop.spec`. Assets de runtime do Scene Engine são
regidos pelo ledger próprio do engine (`ASM-Scene-Engine/
docs/ASSET_PROVENANCE.md` — ícones builtin são geometria vetorial
original do projeto).

## First-party (Phase 11 — gerados deterministicamente)

Todos os assets abaixo são **originais do projeto**, produzidos por
`tools/generate_first_party_assets.py` (PIL, coordenadas fixas, sem
arte de terceiros, sem texto de marca herdada). Regenerável a qualquer
momento; os bytes versionados correspondem à revisão atual do script.

| path | propósito | origem | licença | sha256 |
|---|---|---|---|---|
| `static/logo.png` (500×500, 3266 B) | favicon + logo nas telas login/dashboard | gerado in-repo (Phase 11) | do projeto | `db6aa70318d7ef88…` |
| `static/hands/hand-default-preview.png` (256×256, 14665 B) | preview da mão na UI do gerador whiteboard | gerado in-repo (Phase 11) | do projeto | `4bebf3840a23d65a…` |
| `assets/hands/drawing-hand.png` (361×493, 4909 B) | overlay de mão no pipeline whiteboard | gerado in-repo (Phase 11) | do projeto | `8b623a9f98a22440…` |
| `assets/hands/hand-mask.png` (361×493, 2168 B) | máscara de composição da mão | gerado in-repo (Phase 11) | do projeto | `91809f3baf710f44…` |
| `assets/app.ico` / `assets/icon.ico` (10398 B) | ícone do exe/instalador | derivado do logo pelo mesmo gerador | do projeto | `b8af241cb8284d3b…` |
| `assets/kokoro/README.md` | instrução de staging dos modelos | in-repo | do projeto | — |

## Substituição Phase 11

Os assets anteriores (`logo.png` com marca "WhiteboardMaker", mão com
texto "WHITEBOARD" no marcador, variantes `*-caneta.png` não referenciadas)
tinham proveniência herdada não comprovada e foram **substituídos** —
não versionados, não redistribuídos. `build_desktop.spec` passou a
listar assets explicitamente (nenhum glob de diretório), então arquivos
locais não rastreados não podem mais entrar no pacote silenciosamente.

## Ícones builtin do Scene Engine

`builtin_icon` assets são SVG vetorial original do ASM Scene Engine —
ver `D:\Projetos-Github\ASM-Scene-Engine\docs\ASSET_PROVENANCE.md`.

## Assets binários não versionados (hash-pinados)

| path | origem | verificação |
|---|---|---|
| `assets/kokoro/*.onnx,*.bin` | cache local verificado (`tools/stage_kokoro.py`) | `packaging/kokoro/manifest.json` SHA-256 |
| `packaging/ffmpeg/bin/*` | `tools/fetch_ffmpeg_pair.py` (gyan.dev pinado) | `packaging/ffmpeg/manifest.json` SHA-256 |
| `packaging/scene_engine/runtime/*` | `tools/stage_scene_engine.py` | `packaging/scene_engine/manifest.json` SHA-256 + commit pinado |
