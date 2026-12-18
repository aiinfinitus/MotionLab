# Third-Party Components — AnimatedSlidesMaker (R3C-7)

Inventário de componentes redistribuídos no pacote. Fonte de verdade
machine-readable: `packaging/licenses/inventory.json`. Textos reais
são copiados para `dist/.../THIRD_PARTY_LICENSES/` por
`tools/build_license_bundle.py` durante `tools/build_release.py`.

**Limite:** este documento registra evidência de engenharia. Itens
marcados `LEGAL_REVIEW_REQUIRED` **não estão aprovados para release
comercial público** — é gate externo (§52).

## Componentes

| Componente | Versão | Licença | Redistribuído | Status |
|---|---|---|---|---|
| FFmpeg + ffprobe (gyan.dev essentials) | 7.1.1 | GPL-3.0-or-later (`--enable-gpl`, libx264) | sim (subprocess boundary — R3C-3 Arch. A) | **LEGAL_REVIEW_REQUIRED** |
| Node.js runtime | 22.22.2 | MIT | sim | ENGINEERING_COMPLETE |
| Chromium headless shell (Playwright rev 1243) | 153.0.8010.12 | BSD-3-Clause | sim | ENGINEERING_COMPLETE |
| Kokoro-82M ONNX weights + voices | v1.0 fp16 | Apache-2.0 | sim | **LEGAL_REVIEW_REQUIRED** (confirmar redistribuição dos weights + voices derivadas) |
| espeak-ng (`espeakng_loader` → espeak-ng.dll + data) | loader 0.2.4 | GPL-3.0 | sim (DLL + data files) | **LEGAL_REVIEW_REQUIRED** |
| phonemizer-fork | lock | GPL-3.0 | sim | **LEGAL_REVIEW_REQUIRED** |
| edge-tts | lock | LGPL-3.0 (exceto srt_composer.py MIT) | sim | **LEGAL/PRODUCT REVIEW REQUIRED** — invoca serviço online Microsoft; termos do serviço não avaliados |
| onnxruntime | lock | MIT | sim | ENGINEERING_COMPLETE |
| opencv-python | lock | Apache-2.0 + notices | sim | ENGINEERING_COMPLETE |
| pypdfium2 / PDFium | lock | BSD-3-Clause / Apache-2.0 | sim | ENGINEERING_COMPLETE |
| Python 3.14 runtime (via PyInstaller) | 3.14.2 | PSF-2.0 | sim | ENGINEERING_COMPLETE |
| Scene Engine JS deps (ajv, playwright, playwright-core) | engine lock | MIT / Apache-2.0 | sim | ENGINEERING_COMPLETE |
| PyInstaller | 6.19.0 | GPL-2.0-or-later + bootloader exception | não (build tool) | ENGINEERING_COMPLETE |
| Demais pacotes do `requirements-lock.txt` | pins | por pacote — textos copiados do dist-info | sim | ENGINEERING_COMPLETE |

## Notas arquiteturais (fatos, não conclusões legais)

- **FFmpeg:** executável separado invocado via subprocess
  (`_internal/bin/ffmpeg.exe`), nunca linkado. Config `--enable-gpl`
  `--enable-version3` com libx264/x265/libass/libmp3lame — o texto
  GPL do próprio pacote gyan.dev é incluído e a correspondência de
  fonte é o commit upstream documentado em
  `packaging/ffmpeg/manifest.json` + FFMPEG_DISTRIBUTION_ARCHITECTURE.md.
- **espeak-ng:** distribuído como `espeak-ng.dll` + `espeak-ng-data`
  dentro do wheel `espeakng_loader`; invocado pela `phonemizer-fork`
  via ctypes/loader, consumido pelo `kokoro-onnx`. Não há executável
  CLI separado.
- **edge-tts:** provider de TTS opcional; requer rede e serviço
  Microsoft. Kokoro é o caminho local/default — edge-tts pode ser
  removido ou gated se a revisão de termos não aprovar.
- **EULA:** não existe texto legal aprovado — estado
  `EULA_REQUIRED_BEFORE_PUBLIC_RELEASE`. O instalador não exibe nem
  exige aceitação de EULA.

## Regeneração do bundle

```powershell
.venv-release\Scripts\python tools/build_release.py --offline
# ou isolado:
.venv-release\Scripts\python tools/build_license_bundle.py --dist dist\AnimatedSlidesMaker
```
