# Arquitetura — MotionLab

> Canonica. Se um documento de `docs/` conflitar com este, este vence.
> Complementos: `docs/CONTRACTS.md`, `docs/DIRECTOR.md`, `docs/ILLUSTRATION.md`,
> `docs/MIGRATION.md`, `docs/DECISIONS.md`.

## 1. Visão

App desktop Windows (molde do WhiteboardMaker: servidor local Flask + UI no
navegador + empacotamento PyInstaller/Inno) que produz **videos explicativos
narrados** em estilo motion editorial. O visual e desenhado por codigo; a IA
decide o que mostrar; a voz e local; a sincronia e medida.

Fluxo de alto nivel:

```
roteiro/tema
   -> Diretor (regras | modelo local | nuvem)      -> VisualBrief v1 (JSON)
   -> Validador (schema + vocabulario)              -> aceito | proximo nivel
   -> Compilador deterministico                     -> ScenePlan v1 (por cena)
   -> Kokoro (TTS local)                            -> audio + timestamps por palavra
   -> Motor de sincronia                            -> SyncPlan v1 (reveals no tempo real)
   -> Biblioteca de ilustracao procedural          -> SVG por cena
   -> Scene Engine (Chromium headless)             -> frames / cenas .mp4
   -> Pacote narrado v2 (validado)                 -> import
   -> FFmpeg (legendas, musica/ducking, loudnorm)  -> MP4 final (+ SRT)
```

## 2. Principios

1. Shell do ASM (Python/Flask) — nao reescrever o que ja resolve fila, projeto,
   TTS, FFmpeg, instalador e testes.
2. Visual 100% procedural; sem pack externo como regra; sem difusao no fluxo.
3. IA local-first, nuvem como escalonamento opcional (BYOK).
4. Contrato antes de inteligencia: JSON validado, vocabulario fechado,
   falha fechada.
5. Determinismo e proveniencia: mesma entrada → mesmos frames; tempos medidos;
   assets com hash.

## 3. Camadas

### 3.1 Shell (vendor/asm_shell, a migrar)
Servidor local Flask, fila de jobs, projetos, `slide_render` (FFmpeg),
`slide_import` (pacotes de cena v1/v2), `slide_project` (`.asmproj` v5),
`utils/ffmpeg_resolver`, `planner` (referencia do padrao de adaptador),
`tools/build_release.py`, PyInstaller + Inno Setup.
Estado: identidade ainda "AnimatedSlidesMaker"; licenca desligada; gates
legais de FFmpeg/Kokoro/edge-tts abertos. Ver `docs/MIGRATION.md`.

### 3.2 Diretor (novo, `src/motionlab/director/`)
Porta unica `plan(request) -> VisualBrief`. Adaptadores: `rules` (zero IA),
`local` (llama.cpp/OpenAI-compatible em localhost), `cloud` (BYOK).
Roteador com politica `offline | hibrido | nuvem`, escamento por validacao e
por score de qualidade. Detalhes em `docs/DIRECTOR.md`.

### 3.3 Contratos (novo, `schemas/` + `src/motionlab/contracts/`)
- `VisualBrief v1` — unico artefato que a IA pode produzir.
- `ScenePlan v1` — plano por cena consumido pelo renderizador.
- `SyncPlan v1` — tempos medidos: palavras, legendas, reveals.
- `SceneSpec v1` (herdado do ASM Scene Engine, `vendor/scene_engine/schemas/`).
- `.proj` — evolucao do `.asmproj` (v5 → v6) com assets por SHA-256.

### 3.4 Ilustracao procedural (novo, `src/motionlab/illustration/`)
Tokens (tema), primitivas SVG, 14 objetos parametricos, 7 layouts, render de
SVG e preview HTML. Detalhes em `docs/ILLUSTRATION.md`.

### 3.5 Voz e sincronia (novo + vendor)
Kokoro ONNX local (voz + timestamps por palavra); Edge TTS como fallback
online rotulado; alinhamento forcado local (faster-whisper, portado do
Kinetostory) para audio importado. `src/motionlab/sync/` amarra palavra →
elemento visual.

### 3.6 Render
Scene Engine (Node + Chromium headless headless) como processo filho isolado;
saida em pacote narrado v2 validado pelo mesmo importer; FFmpeg para
transicoes, legendas ASS, musica com ducking, loudnorm e multiplexacao.
Perfis: 16:9 (1920x1080), 9:16 (1080x1920), 1:1 (1080x1080).

### 3.7 Persistencia e distribuicao
`.proj` com assets *project-owned* e hash; instalador Inno Setup com runtimes
estagiados (Node, Chromium, FFmpeg/FFprobe, Kokoro, llama.cpp) e manifesto de
hash; cliente de licenca/ativacao e update (reativar no ASM so na fase
comercial); UI em EN/PT/ES.

## 4. Politica de IA

| Nivel | Quando | Custo | Saida |
|---|---|---|---|
| `rules` | padrao, sempre disponivel | zero | VisualBrief deterministico |
| `local` | padrao quando ha modelo instalado | zero | VisualBrief via JSON Schema |
| `cloud` | escalonamento (validacao falhou 2x, score baixo, usuario forcou) | BYOK, 1 chamada/video | VisualBrief via Structured Outputs |

Regras: apenas o texto do roteiro sobe; nada de audio, imagens, caminhos ou
chaves; log local do que foi enviado; sem telemetria.

## 5. Fluxo de um video

1. **Entrada** — texto, .txt/.md, ou fonte do usuario; tags opcionais
   (`[número]`, `[comparação]`, `[imagem: balança]`).
2. **Direcao** — VisualBrief aceito (qualidade >= piso) ou fallback.
3. **Compilacao** — ScenePlan por cena (layout, blocos, objetos, reveals).
4. **Voz** — Kokoro por cena; opcao Edge TTS; audio medido por ffprobe.
5. **Sincronia** — timestamps por palavra → reveals posicionados no tempo real;
   legendas karaoke geradas a partir do texto-fonte.
6. **Desenho** — SVG por cena; frames capturados pelo Chromium.
7. **Montagem** — pacote narrado v2 → import validado → FFmpeg → MP4 + SRT.
8. **Projeto** — `.proj` salvo com brief, versoes de modelo e hashes.

## 6. Matriz de falha

| Falha | Resposta |
|---|---|
| Nuvem indisponivel/sem chave | local → rules |
| Modelo local ausente | cloud (se houver chave) → rules |
| Brief invalido (contrato) | proximo nivel da cascata |
| Brief valido mas score baixo | proximo nivel (exceto rules) |
| Sem internet | local → rules |
| TTS local indisponivel | Edge TTS rotulado "online" |
| Audio importado sem tempo | alinhamento local; se falhar, sem reveal por palavra (legenda por frase) |
| Pacote de cena invalido | import abortado, cena nao entra no projeto |
| Render FFmpeg falha | job falha com erro sanitizado, sem path absoluto |

Regra: **nenhuma dessas falhas pode impedir a entrega de um video** sem que o
usuario veja um motivo claro.

## 7. Security e privacidade

- Entradas nao confiaveis: `.proj`, pacotes de cena, briefs, arquivos de
  usuario — schema estrito, limites de tamanho, realpath/commonpath, sem
  execucao de codigo vindo do conteudo.
- IA nunca produz codigo executavel; saida e JSON validado.
- Nuvem: apenas texto; BYOK; chave em DPAPI (padrao do `planner/` do ASM).
- Sem telemetria, sem identificacao de maquina, sem chamada de licenca no
  fluxo de criacao.
- Logs sanitizados: sem path absoluto, sem stacktrace, sem chave.

## 8. Criterio de qualidade (gate visual)

O "uau" e um frame no nivel do `reference/editorial_pack/final.mp4`. Criterios
concretos:

- layout sem colisao e dentro da safe area (16:9, 9:16, 1:1);
- contraste minimo do texto sobre o fundo do tema;
- revelacao no instante da palavra (drift <= 1 frame);
- tipografia que cresce sem estourar o bloco (PT/EN podem ser 30% mais longos);
- loudness -14 LUFS, sem black stretch nem flicker;
- determinismo: mesma entrada → mesmo hash de frame.

## 9. Fases

Ver `docs/ROADMAP.md` (F0 a F6). A proxima acao util e a F1: transformar os
7 layouts em algo visualmente aprovado e ligar o TTS real.
