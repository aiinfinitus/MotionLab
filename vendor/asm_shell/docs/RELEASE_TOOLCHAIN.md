# Release Toolchain — AnimatedSlidesMaker (Phase 11)

Versões exatas do toolchain de release. A fonte de verdade da versão
do produto é `VERSION`; toolchain é pinado aqui e no `release-manifest.json`
gerado por `tools/build_release.py`.

## Toolchain pinado

| Ferramenta | Versão | Origem |
|---|---|---|
| Python | 3.14.2 | python.org (64-bit) |
| pip | 25.3 | venv bootstrap |
| PyInstaller | 6.19.0 | pip — instalar com `pip install pyinstaller==6.19.0 pyinstaller-hooks-contrib==2026.4` |
| Inno Setup | 6.x (`C:\Program Files (x86)\Inno Setup 6\ISCC.exe`) | jrsoftware.org |
| Node.js (runtime) | 22.22.2 | staging, SHA-256 (`packaging/scene_engine/manifest.json`) |
| Chromium headless shell | 153.0.8010.12 / rev 1243 | staging, SHA-256 |
| FFmpeg / ffprobe | 7.1.1 essentials (gyan.dev) | staging, SHA-256 (`packaging/ffmpeg/manifest.json`) |
| ASM Scene Engine | commit `e663ad83d7a2487caef1e69bedd2eb59be2e5c02` | sibling repo, gate no manifest |
| Kokoro model | v1.0 fp16 (SHA-256 pinado) | `tools/stage_kokoro.py` + cache |

## Procedimento canônico

```powershell
cd animatedslidesmaker-desktop
python -m venv .venv-release
.venv-release\Scripts\python -m pip install -r requirements-lock.txt pyinstaller==6.19.0 pyinstaller-hooks-contrib==2026.4
.venv-release\Scripts\python tools/build_release.py --offline
```

`build_release.py` executa, fail-closed: git state → assets tracked →
VERSION → staging FFmpeg/Scene Engine/Kokoro (hash/commit verificados)
→ validação do env contra o lock → PyInstaller → auditoria de bundle →
bundle de licenças → secret scan → Inno Setup → `release-manifest.json`.

## Dependências não versionadas (inputs externos controlados)

| Input | Como obter | Verificação |
|---|---|---|
| FFmpeg/ffprobe archives | `tools/fetch_ffmpeg_pair.py` (ou cache offline) | SHA-256 no manifest |
| Node + Chromium + engine | `tools/stage_scene_engine.py --engine-root <repo>` | SHA-256 + commit pinado |
| Kokoro binaries | BuildCache local (`%LOCALAPPDATA%\AnimatedSlidesMaker\BuildCache\kokoro\`) ou `--source` | SHA-256 no manifest |
| ASM-Scene-Engine source | clone do repo irmão no commit pinado | `expected_commit` no manifest |
