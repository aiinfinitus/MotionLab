# Release Readiness — Estado dos Blockers

Documento de acompanhamento dos release blockers auditados no gate R0.
Não é parecer jurídico; registra fatos e decisões de engenharia.

## RLB-01 — Músicas embutidas sem licença — RESOLVED FOR DISTRIBUTION BOUNDARY

**Decisão (R1):** as faixas internas sem prova de licença/proveniência
foram removidas do produto distribuível.

Fatores que motivaram a remoção:

- Nenhum MP3 tinha ID3/metadata, LICENSE, NOTICE ou proveniência
  documentada — todos entraram no commit de baseline herdado.
- `build_desktop.spec` copia `static/` recursivamente e o Inno Setup
  empacota `dist/` inteiro — os arquivos seriam redistribuídos
  comercialmente sem direitos comprovados.

Estado após a remediação:

- `static/audio/` contém apenas `library.json` (`tracks: []`);
  `load_music_library()` retorna `[]` e o endpoint
  `GET /api/slide-video/music-library` responde 200 com lista vazia.
- A opção "Biblioteca" é desabilitada na UI quando não há faixas.
- `music.source=library` permanece **schema válido**: projetos antigos
  que referenciem `library_id` abrem normalmente; a faixa indisponível
  aparece como `music_missing` (estado de runtime, nunca serializado) e
  o render falha com HTTP 400 claro antes de qualquer processamento.
  O projeto não é auto-mutado para `none`.
- `music.source=none` e `music.source=imported` permanecem intactos —
  upload, persistência, relink, mixagem, ducking e fades não dependem
  da biblioteca.
- Faixas poderão retornar ao bundle somente com direitos/licença
  adequadamente comprovados e registrados.

## RLB-02 — `audio_source=original` — RESOLVED

Bug confirmado no R0: `keep_original_audio` chegava ao `VideoScene` mas
nunca era consumido por `slide_render` — a cena renderizava com silêncio
no lugar do áudio original.

Correção integrada pelo PR #10
(`Release readiness: preserve original scene audio`), merge commit
`314ea48d1a0d98daa6b57303af982897ad37ff4b` sobre `main`.

Comportamento após a correção:

- `audio_source=original` / `keep_original_audio=true` preserva a
  primeira faixa de áudio da fonte (sem loudnorm de narração, sem trim
  de silêncio, sem `silence_before`/`silence_after`; áudio toca uma vez,
  com padding de silêncio se menor que o target; saída AAC 48 kHz
  estéreo).
- `normalize_video()` seleciona explicitamente `0:v:0` e `0:a:0?`,
  alinhado com `probe_media()` — a seleção automática do FFmpeg não pode
  desviar para outra faixa via `disposition=default`.
- Duração visual (`video_duration_sec`) e duração de áudio
  (`audio_duration_sec`) são tratadas separadamente da duração do
  container (`duration_sec`), com fallbacks `duration_ts * time_base` e
  `nb_frames / fps`.
- PTS de áudio é zerado antes do trim (`asetpts=PTS-STARTPTS`), sem
  perda de conteúdo em fontes com `start_time > 0`.
- `loop` repete somente o vídeo; `freeze_last` clona o último frame;
  `trim` cai para `freeze_last` quando o vídeo é menor que o target.
- Vídeo sem faixa de áudio é rejeitado (HTTP 400) antes do enqueue e
  novamente no renderer (defense-in-depth).
- Preflight de mídia inválida devolve resposta sanitizada — sem path
  absoluto nem stderr do ffprobe.
- Boundaries adjacentes a cenas com áudio original exigem `cut/0`
  (endpoint rejeita; UI canonicaliza em troca de fonte, reorder por
  botão e drag-and-drop).
- `.asmproj` permanece v4; nenhuma migration; nenhuma dependência nova.
- RLB-01 não foi alterado.

Validação final:

- Targeted RLB-02: 50/50 PASS.
- Full suite: 611/611 PASS, 0 failures, 0 errors, exit 0 (758.6 s).
- Feature HEAD testado: `8b022906db0e873d3440be10fa6e390491350d1b`;
  merge tree byte-idêntico ao feature HEAD (gate transferível).

Rollback: tag `pre-release-original-audio-remediation` →
`67c81cec78b3012703d495dcdeeff6d5c1747c59`.

Known NONBLOCKER: o preflight captura `probe_media` com
`except Exception` amplo; a resposta HTTP externa permanece sanitizada
e os testes de sanitização passam. Pode ser estreitado futuramente.

## R3C-1 — PyMuPDF / PDF rasterization dependency — RESOLVED

A auditoria R3A identificou PyMuPDF como dependência
ativa do endpoint `/api/extract_pdf`.

A remediação substituiu PyMuPDF por pypdfium2
sem alterar o contrato funcional do endpoint.

Correção integrada pelo PR #11
(`Release readiness: replace PyMuPDF with pypdfium2`),
merge commit:

f861971980a217b75d9c9c5ca86009ec75591894

Estado após remediação:

- `requirements.txt` usa `pypdfium2>=4.30.0`;
- PyMuPDF foi removido dessa dependência runtime;
- `/api/extract_pdf` usa `pypdfium2.PdfDocument`;
- máximo de 15 páginas preservado;
- render scale 2.0 preservado;
- saída JPEG/data URI preservada;
- ordem de páginas preservada;
- `clean_pdf_margins` preservado;
- bitmap, page e document têm lifecycle explícito;
- não existe fallback runtime para fitz/PyMuPDF.

Validação:

- Targeted PDF: 10/10 PASS.
- Endpoint regression: 42/42 PASS.
- Selected broad regression: 135/135 PASS.
- Adversarial: 24/24 PASS.
- Full suite: 621/621 PASS, 0 failures, 0 errors,
  exit code 0.
- Feature HEAD testado:
  66f5323ea72a855f9ea3934bea2cfdd6501c52ec
- Merge tree byte-idêntico ao feature HEAD auditado.

Rollback:

pre-release-pdf-remediation
→
02a1bbbbac3335bd581656c14cfd31cf3e8eb0a8

Boundary de compliance:

- esta etapa resolve somente o blocker específico
  de PyMuPDF no runtime;
- evidências de licença do pypdfium2/PDFium,
  incluindo BUILD_LICENSES aplicáveis,
  devem entrar no bundle de NOTICE/licenças em R3C-7;
- esta resolução NÃO significa aprovação final
  para release comercial.

## R3C-2 — PyAV runtime dependency — RESOLVED

A auditoria R3C-2A confirmou que PyAV tinha exatamente
dois call-sites runtime ativos — mas NÃO eram dois usos
de duração:

1. `engine/audio.py:get_audio_duration` — leitura de
   duração de áudio;
2. `local_render/pipeline.py:_video_has_audio` — detecção
   de existência de stream de áudio.

A remediação foi integrada pelo PR #12
(`Release readiness: remove PyAV runtime dependency`),
merge commit:

b9322ac3ee4d021ee2f14503ed01ff4647e7131b

Estado após remediação:

- `av>=11.0.0` removido de requirements;
- zero runtime `import av`;
- zero runtime `av.open`;
- `get_audio_duration()` usa lazy
  `slide_render.media_probe.probe_media`;
- duração usa `audio_duration_sec` com fallback para
  `duration_sec`;
- falha de probe continua degradando para `0.0`;
- `_video_has_audio()` usa ffprobe via
  `_get_ffprobe_path()`;
- detecção permanece baseada em existência de stream
  de áudio (não em codec_name truthiness);
- falhas de ffprobe degradam para `False`;
- zero mudança de UI, schema ou API.

Validação:

- Targeted: 17/17 PASS.
- Relevant regression: 203/203 PASS.
- Adversarial: PASS.
- Full suite: 638/638 PASS, 0 failures, 0 errors,
  exit code 0.
- Feature HEAD testado:
  b9b93f11641933de0a5742be8b5b44abdd280988
- Merge tree byte-idêntico ao feature HEAD auditado.

Rollback:

pre-release-pyav-remediation
→
c426829101da54315d9558ea956039b0826cf65e

Known semantic boundary:

- A implementação PyAV anterior priorizava
  `container.duration` antes da duração do stream de áudio.
- A nova implementação prioriza `audio_duration_sec`
  antes de `duration_sec`.
- O adversarial provou diferença real para container de
  vídeo (3.0s container + 1.0s audio: old 3.0s, new 1.0s),
  porém os callers legítimos atuais passam áudio
  normalizado MP3/WAV; max delta no corpus legítimo:
  0.038s.
- Classificação: semantic difference exists but is
  unreachable in current legitimate caller domain.
  Não é equivalência universal.

Known MINOR:

- um valor sintético `+Inf` injetado via mock poderia
  passar pelo guard local; porém `probe_media` filtra
  valores não-finitos upstream — unreachable no path real
  auditado.

Boundary cross-phase:

- R3C-2 resolve somente a dependência runtime PyAV;
- NÃO resolve deterministic ffprobe packaging;
- imageio-ffmpeg fornece ffmpeg, não ffprobe; ffprobe
  pode vir de PATH;
- deterministic ffmpeg/ffprobe packaging foi concluído
  em R3C-4 (PR #13, merge
  `90cf73c61b011179807cacc95b85053bca454630`).

## R3C-3 — FFmpeg distribution architecture — DECIDED (ENGINEERING)

A auditoria R3C-3A fingerprintou a arquitetura FFmpeg atual:

- ffmpeg resolvido: `imageio-ffmpeg` 0.6.0 wheel → gyan.dev
  FFmpeg 7.1 essentials, SHA256
  `2ce797a0f88d7f067180338fb227f7b1928ea727bd9a4d7a1d022f7c52af71a3`;
- `--enable-gpl` e `--enable-version3` presentes → classe
  efetiva GPLv3-family; `--enable-nonfree` ausente;
- `libx264`, `libx265`, `libass`, `libmp3lame` habilitados;
- wrapper imageio-ffmpeg BSD-2-Clause NÃO muda a licença do
  executável FFmpeg embutido;
- ffprobe resolvia apenas via PATH (Chocolatey gyan 7.1.1) —
  versão/proveniência diferente do ffmpeg; o wheel não traz
  ffprobe (resolvido em R3C-4);
- zero bindings in-process libav/PyAV; comunicação somente
  subprocess argv + arquivos + stdout/stderr.

Decisão de engenharia (documento completo:
`docs/FFMPEG_DISTRIBUTION_ARCHITECTURE.md`):

- **Architecture A selecionada**: AnimatedSlidesMaker
  proprietário + `ffmpeg.exe`/`ffprobe.exe` como executáveis
  GPL separados, boundary somente-subprocess;
- `libx264`/H.264 preservado como encoder principal;
- Architecture B (LGPL-only) NÃO selecionada — perderia
  libx264/filtros GPL-part; impacto HIGH;
- Architecture C (FFmpeg do sistema) NÃO selecionada —
  dependência de PATH, version drift, UX offline;
- par determinístico matched ffmpeg+ffprobe: implementado e
  integrado em R3C-4 (PR #13, merge
  `90cf73c61b011179807cacc95b85053bca454630`);
- NOTICE/licenças/source-correspondence/EULA: deferido a R3C-7;
- legal review permanece obrigatório antes do release
  comercial — isto NÃO é aprovação comercial/jurídica.

## R3C-4 — Deterministic FFmpeg/FFprobe packaging — RESOLVED (ENGINEERING)

A Architecture A de R3C-3 foi implementada: `ffmpeg.exe` e
`ffprobe.exe` são executáveis externos separados usados via
subprocess; nenhum binding in-process libav/PyAV foi
reintroduzido.

Par pinned (manifest tracked em
`packaging/ffmpeg/manifest.json`; binários/archive não
versionados no Git):

- provider: `GyanD/codexffmpeg`; version/tag: `7.1.1`;
  variant: `essentials_build`; platform/arch: windows/x64;
- archive SHA256:
  `04861D3339C5EBE38B56C19A15CF2C0CC97F5DE4FA8910E4D47E5E6404E4A2D4`;
- ffmpeg SHA256:
  `b90225987bdd042cca09a1efb5e34e9848f2d1dbf5fbcd388753a44145522997`;
- ffprobe SHA256:
  `05e8fa639450f8191635192871ae37a3ec3e4638fa12f3b7d49c6522ba16a8ed`;
- upstream source commit:
  `db69d06eeeab4f46da15030a80d539efb4503ca8`.

Contratos de runtime:

- frozen runtime exige par bundled matched em `_internal/bin/`;
- sem fallback de PATH/Conda/imageio/`IMAGEIO_FFMPEG_EXE`
  em modo frozen;
- source/dev mantém fallbacks controlados documentados;
- resolução de ffprobe centralizada em
  `utils.ffmpeg_resolver.get_ffprobe_path()`;
- fetch/staging valida hash do archive, hashes dos
  executáveis, versão, configuração, flag nonfree proibida
  e componentes requeridos (token-boundary matching);
- staging usa promoção transacional em nível de diretório
  (candidate/backup) com rollback para falhas tratadas;
- cache offline verificado suportado.

Fresh PyInstaller proof (dist auditado):

- exatamente 1 `ffmpeg.exe` autoritativo + 1 `ffprobe.exe`
  autoritativo;
- artefatos PyAV: 0; PyMuPDF/fitz: 0;
  duplicata imageio FFmpeg: 0;
- DLL FFmpeg do OpenCV videoio mantida separadamente;
- hashes empacotados == manifest;
- PATH-stripped: PASS; PATH-poison: PASS;
- media smoke real H.264/libx264 + AAC: PASS;
- startup empacotado sem ffmpeg/ffprobe de sistema: PASS.
- Não afirma clean-clone reproducibility (R3C-6).

Validação:

- PR #13 `Release readiness: make FFmpeg packaging deterministic`;
- feature HEAD testado: `cfe691a925755628207ceec6e69b6b3a2d59f6f4`;
- merge commit: `90cf73c61b011179807cacc95b85053bca454630`;
- merged tree: `6a4f7865e0314a0c4586e9732845624de975b964`
  (byte-identical à tested feature tree);
- packaging targeted: 36/36 PASS; broader regression:
  373/373 PASS; full suite: 674/674 PASS, 0 failures,
  0 errors, exit 0.

Rollback: `pre-release-ffmpeg-packaging` →
`193422c035d24fb04250efb0080dadba8f53bb34` (tag preservada;
não mover/deletar).

Known MINOR: crash abrupto do processo de staging pode deixar
diretórios residuais `bin.__new__*`/`bin.__bak__*`; eles não são
selecionados como autoridade de runtime e staging subsequente
validado ainda produz o par canônico. Não resolvido.

Boundaries: R3C-4 resolve o boundary técnico de empacotamento
determinístico FFmpeg/FFprobe. NÃO fecha: R3C-6 (build spec
formal versionado, dependency locking, clean-clone
reproducibility) e R3C-7 (textos de licença FFmpeg/GPL,
source correspondence, third-party NOTICE, EULA carve-out,
compliance bundle, revisão jurídica final). Isto não é
aprovação comercial/jurídica.

## Tarefas release-readiness ainda pendentes

### Phase 11 — Release Engineering & Distribution Validation

- **R3C-5 — ENGINEERING_COMPLETE.** Os assets legados com marca
  "WhiteboardMaker" (`static/logo.png`, mãos/máscaras do pipeline
  whiteboard, preview da home) foram **substituídos por assets
  first-party gerados deterministicamente** por
  `tools/generate_first_party_assets.py` (documentados com SHA-256 em
  `docs/ASSET_PROVENANCE.md`). Exceções de `.gitignore` foram
  corrigidas com paths explícitos; `git ls-files` prova tracking de
  todo asset shipped. `app.ico`/`icon.ico` regenerados do logo
  first-party.
- **R3C-6 — ENGINEERING_COMPLETE.** `requirements-lock.txt` (pins
  `==`, gerado de venv limpo instalado a partir de
  `requirements.txt`), `VERSION` como fonte única de versão
  (settings.py + spec version resource + Inno `/DAppVersion`),
  toolchain pinado em `docs/RELEASE_TOOLCHAIN.md`, orquestrador
  canônico `tools/build_release.py` fail-closed, manifest
  `dist/release-manifest.json`.
- **R3C-7 — ENGINEERING_COMPLETE, LEGAL_REVIEW_REQUIRED.**
  `packaging/licenses/inventory.json` + `tools/build_license_bundle.py`
  montam `THIRD_PARTY_LICENSES/` (270 textos reais de
  dist-info/archives upstream) + `THIRD_PARTY_NOTICES.txt` dentro do
  pacote. Componentes marcados LEGAL_REVIEW_REQUIRED: FFmpeg
  (GPLv3 build), espeak-ng/phonemizer-fork (GPLv3), Kokoro weights
  (Apache-2.0, confirmar redistribuição), edge-tts (LGPL-3.0 +
  termos do serviço online Microsoft — decisão de produto pendente).
- **Kokoro:** `packaging/kokoro/manifest.json` pinado com SHA-256 +
  bytes; `tools/stage_kokoro.py` staging determinístico
  (`--source`/`--offline`/`--verify`); spec fail-closed
  (`KOKORO_STAGE_ERROR`) se artefato faltar ou divergir.
- **Scene Engine:** `expected_commit` pinado em
  `packaging/scene_engine/manifest.json`; `stage_scene_engine.py`
  recusa HEAD divergente ou repo dirty (flags explícitas para
  override).
- **Decisões de produto pendentes (fora do escopo Phase 11):**
  EULA/legal review externo antes de release comercial público;
  updater (inexistente — upgrade = reinstalação manual);
  licensing mode (permanece `disabled-personal-use`);
  disponibilidade de Windows VM/Sandbox para fresh-machine gate
  definitivo (Phase 11 usou instalação real Inno em diretório
  isolado + PATH sem dev tools — nível WEAKER da hierarquia).
