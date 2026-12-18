# Roadmap — MotionLab

Cada fase tem **criterio de saida** objetivo. Sem ele, a fase nao fecha.
O estado real do codigo esta no README; aqui esta o plano.

## F0 — Fundacao do repo  [em andamento]

- Fork do shell vendorizado com identidade propria (nome provisorio: MotionLab).
- `.gitignore` cobrindo `out/`, `venv/`, `node_modules/`, `dist/`, `build/`,
  `*.onnx`, `*.gguf`.
- Branch de trabalho por fase.

**Saida:** `git status` limpo, nenhum artefato pesado versionado, README e
ARCHITECTUREBatman consistentes com o codigo.

## F1 — Gramatica visual (a fase que decide o produto)

Objetivo: o visual do app tem que ser digno de venda.

- Revisar os 7 layouts em `src/motionlab/illustration/layouts.py` contra o
  benchmark `reference/editorial_pack/final.mp4`.
- Tipografia real (embutir Source Serif 4 + JetBrains Mono, OFL) em vez de
  fallback de sistema.
- Grade editorial: cabecalho/rodape, numeracao, respiro, safe area.
- Layouts por formato: 16:9 e 9:16 com composicoes proprias (nao escala).
- Objetos: revisar proporcoes e sombras; 8 a 10 objetos usados com frequencia.
- Temas: 3 (editorial-forest, dossier, noir) com contraste verificado.
- Teste de regressao visual: render de referencia por layout (hash de frame).

**Saida:** 1 cena de 60 s gerada sem IA, com nota visual >= 8/10 contra o
benchmark, e os tres formatos compondo bem.

## F2 — Diretor hibrido

- `rules`: melhorar cobertura (numero → big_stat; pergunta → quote;
  enumeracao → cards_row).
- `local`: gerenciador de modelo (download do GGUF com hash, versao pinada,
  Apache-2.0), sidecar llama.cpp, decodificacao presa ao JSON Schema.
- `cloud`: BYOK em DPAPI, aviso de custo antes da chamada faturavel, log local
  do que foi enviado.
- Roteador: politica por politica (offline/hibrido/nuvem), escalonamento por
  validacao e por score, e a UI de escolha.
- Testes: adaptadores `fake` cobrindo toda a suite; local e nuvem fora da CI.

**Saida:** o mesmo texto produz o mesmo VisualBrief em qualquer nivel; a
cascata de queda funciona; o app funciona sem rede e sem chave.

## F3 — Voz e sincronia

- Kokoro: porta do `vendor/asm_shell/engine/kokoro_tts.py` para a API do
  diretor, com vozes por idioma e velocidade por cena.
- Timestamps por palavra vindos do Kokoro; verificacao contra ffprobe.
- Alinhamento forcado local (faster-whisper, portado do Kinetostory) para
  audio importado e Edge TTS.
- Legenda karaoke (ASS/libass) no estilo "pill" do pack editorial + SRT.
- Revel por palavra: `SyncPlan` aplicado ao `ScenePlan`, drift <= 1 frame.

**Saida:** um video com voz, legenda karaoke e imagem entrando exatamente na
palavra falada — medido, nao estimado.

## F4 — Captura de frames e montagem final

- Ponte com o Scene Engine (`vendor/scene_engine`): ScenePlan → SceneSpec v1 →
  frames PNG deterministicos (ou composicao HTML equivalente).
- Pacote narrado v2 por cena; import pelo validador existente.
- FFmpeg: transicoes, legendas, musica + ducking, loudnorm, H.264/AAC,
  faststart; perfis 16:9/9:16/1:1.
- Fila: progresso, cancelar, erro sanitizado.

**Saida:** MP4 final completo, gerado em maquina limpa, sem rede.

## F5 — Produto e comercial

- Interface: entrada de texto/projeto, timeline de cenas, preview por cena,
  reordenacao, mixer de musica, exportacao.
- `.proj` v6 com migracao, autosave, undo, assets por hash.
- Licenca/ativacao (reativar o `license_client` do ASM) + trial + update.
- UI em EN/PT/ES; site, checkout, documentacao, EULA.
- Gates legais: FFmpeg (GPL, exe separado), Kokoro/espeak, modelo local,
  fontes, musica, imagens de terceiros; bundle NOTICE.

**Saida:** instalador assinado, checkout ativo, um usuario pagante criando
video sem tocar em codigo.

## F6 — Expansao (pos-F5)

- Packs de tema vendaveis (novo tema = tokens + layouts + objetos).
- Data-story (graficos e mapa do Kinetostory) como layout adicional.
- Dublagem multi-idioma (mesmo roteiro, N vozes).
- Batch: lista de topicos → N videos; brand kit (logo, cores, intro/outro).
- 4K/60 fps; timeline visual (opcional).

## Fora de escopo (decidido)

Geracao de imagem por difusao no fluxo padrao; mobile; colaboracao;
telemetria; assinatura/assinatura cloud obrigatoria.
