# Roadmap — MotionLab

Cada fase tem **criterio de saida** objetivo. Sem ele, a fase nao fecha.
O estado real do codigo esta no README; aqui esta o plano.

## F0 — Fundacao do repo  [tecnicamente aprovada; pendente de publicacao, CI e merge]

- Fork do shell vendorizado com identidade propria (nome provisorio: MotionLab).
- `.gitignore` cobrindo `out/`, `venv/`, `node_modules/`, `dist/`, `build/`,
  `*.onnx`, `*.gguf`.
- Branch de trabalho por fase.
- Endurecimento de contratos e diretor offline (`F0.3`, incluindo R1–R5):
  `453` testes (`444 passed`, `9 xfailed` estritos, `0 failures/errors/XPASS`).
- Reauditoria independente R5: `MOTIONLAB_F0_3_R5_INDEPENDENT_TECHNICAL_GO_FOR_DOCUMENTATION_RECONCILIATION`.

**Saida:** `git status` limpo, nenhum artefato pesado versionado, `README.md` e
`ARCHITECTURE.md` consistentes com o codigo, reconciliacao documental aprovada,
publicacao controlada, CI verde no SHA publicado e merge autorizado. **F0 ainda
nao esta encerrada.**

## Sequencia vertical ratificada (`T0..T13`, ADR-12)

Legenda de estado: **Implementado**, **Integrado**, **Testado**, **Homologado**,
**Pendente**, **Adiado**.

| Etapa | Escopo | Estado atual | Nota |
|---|---|---|---|
| **T0** | Consolidacao dos doadores (`ASM` e `Kinetostory` congelados; foco no MotionLab) | **Implementado** | Commit documental `4c392f3e`; `vendor/` intacto |
| **T1** | Benchmark visual reproduzivel | **Pendente** | `reference/editorial_pack/` preservado (`45/45`); reprodutibilidade formal ainda nao executada |
| **T2** | Gramatica visual profissional | **Implementado / Testado** (pronto para integracao local) | 7 layouts, 3 temas, 3 formatos, fontes variaveis OFL locais (`SourceSerif4`/`JetBrainsMono`), 5 defeitos F1 resolvidos (`DEFECT-CORE-004/005/006/012/013`) + `SA-FIND-003`; `IR-F001..F004` reconciliados, `IR-F005` preservado; paridade tipografica/renderer obrigatoria na **T7** |
| **T3** | Homologacao visual `>= 8/10` | **Homologado** (ratificacao expressa PO `PO-T3-09..13`) | Veredito `MOTIONLAB_T3_HUMAN_VISUAL_HOMOLOGATION_PASS` sob `AI_ASSISTED_EVALUATION_NOT_HUMAN_WITH_EXPRESS_PO_RATIFICATION` (media ponderada `8,23/10`, `0` defeitos criticos estaticos, excecao delimitada de `18/69` composicoes `< 8,00` preservadas no backlog visual) |
| **T4** | Diretor deterministico com cobertura real + workstream obrigatorio de gramatica processual e representabilidade (`PO-F0-04`) | **Implementado / Testado / Gate Encerrado** (pronto para integracao local) | `T4_PROCESS_GRAMMAR_CLOSURE_GATE` encerrado independentemente (`8dde00c0-8412-44d3-9ea6-fcba5c6dbb8e`): `R4IA-FIND-002`, `R5IA-FIND-001`, `R5IA-FIND-002`, `T4-DIR-OBS-01`, `T4IA-FIND-001` e `T4R1IA-FIND-001` **CLOSED** (`717 passed, 4 xfailed`) |
| **T5** | Kokoro com timestamps medidos | **Homologado** (GO tecnico independente `7/7` + PO `PO-T5-15..20`: `6/6` vozes, 2 commits locais autorizados) | `src/motionlab/tts/` (`kokoro-onnx 0.4.7`, `CPUExecutionProvider`, `747 passed, 4 xfailed`); modelos locais ignorados pelo `.gitignore`; **nao** gera timestamps nativos por palavra (`segment_global_only`), remetendo alinhamento forcado local (`faster-whisper`) para **T6**; `T5-OBS-001/002` obrigatorios antes de **F5/T11** (`PO-T5-16/17`); `T5-OBS-003` coberto em **T6–T9** (`PO-T5-18`); pendencias juridicas preservadas para **F5/T11**; `Supertonic` registrado apenas como avaliacao futura nao autorizada |
| **T6** | Sincronia e legendas | **Implementado / Testado** (nucleo sem TTS); integracao real **Pendente** | Depende de T5; **alinhamento forcado local (`faster-whisper`) obrigatorio** por ausencia de timestamps nativos por palavra no Kokoro; sem timestamp estimado |
| **T7** | Captura deterministica de frames | **Pendente** | Sujeita a `RESIDUAL-GATE-001` (isolamento Chromium) e `RESIDUAL-GATE-003` (12 falhas Scene Engine) |
| **T8** | Montagem MP4 | **Pendente** | FFmpeg (transicoes, legendas, ducking, loudnorm) para `16:9`, `9:16` e `1:1` |
| **T9** | Texto para MP4 em um comando | **Pendente** | Fecha a fatia vertical ponta a ponta |
| **Pos-T9** | Integracao completa do diretor hibrido (`local` + `cloud` BYOK) | **Pendente** (requisito arquitetural) | **Nao** e expansao comercial opcional; mantido conforme ADR-03/ADR-04/ADR-12 |
| **T10** | Interface minima | **Pendente** | Inicialmente em portugues (`pt-BR`); `en-US` e `es-ES` obrigatorios antes do lancamento comercial internacional |
| **T11** | Instalador, licenca e gates legais | **Pendente** | Inclui decisao juridica sobre `vendor/scene_engine/` (`UNLICENSED`), FFmpeg, espeak/Kokoro e `RESIDUAL-GATE-002/004/005` |
| **T12** | Beta fechado | **Pendente** | Inicialmente em portugues (`pt-BR`) |
| **T13** | Correcoes do beta | **Pendente** | Pos-beta fechado |

### `T4_PROCESS_GRAMMAR_CLOSURE_GATE` (encerrado independentemente — `PO-F0-04` / `PO-F0-05`)

```ini
F0_SCOPE_EXCEPTION = APPROVED_AND_BOUNDED_HISTORICAL
T4_PROCESS_GRAMMAR_CLOSURE_GATE = CLOSED
T4_R2_INDEPENDENT_VERDICT = MOTIONLAB_T4_R2_INDEPENDENT_TECHNICAL_GO_PROCESS_GRAMMAR_CLOSED
T5_AUTHORIZATION = ELIGIBLE_UPON_CONTROLLED_INTEGRATION_AND_GOVERNANCE_APPROVAL
```

Criterios minimos obrigatorios verificados na reauditoria independente final T4-R2
(sessao `8dde00c0-8412-44d3-9ea6-fcba5c6dbb8e`, sem enfraquecer `SA-REQ-048`):

- [x] `R4IA-FIND-002` encerrado.
- [x] `R5IA-FIND-001` encerrado.
- [x] `R5IA-FIND-002` encerrado (incluindo fechamento de `T4IA-FIND-001` e `T4R1IA-FIND-001`).
- [x] Nenhuma rejeicao indevida nos casos representaveis adjudicados.
- [x] Nenhuma cena contendo marcador processual isolado sem justificativa semantica.
- [x] Nenhuma perda silenciosa de conteudo.
- [x] Nenhuma regressao nos casos anteriormente aprovados (`717 passed, 4 xfailed, 0 failed`).
- [x] Preservacao de contratos e fail-closed.
- [x] Verificacao tecnica em sessao separada (`8dde00c0-8412-44d3-9ea6-fcba5c6dbb8e`).

**Itens explicitamente adiados (sem alterar requisitos arquiteturais):**
- `Edge TTS` (pos-beta).
- Alinhamento forcado de audio importado (**adiado condicionalmente** — retorna ao caminho critico se Kokoro nao fornecer timestamps confiaveis).
- **Requisitos de lancamento comercial da F5 (pos-beta fechado, nao expansao opcional da F6):** site proprio de vendas e cobranca publica podem ser adiados ate depois do beta fechado. Nome definitivo, preco, canal de vendas e solucao de pagamento permanecem nao decididos.
- Expansao comercial opcional (F6): data-story/mapas, packs vendaveis, dublagem multi-idioma, batch, brand kit, 4K/60 fps, timeline visual e mixer avancado.

## F1 — Gramatica visual (a fase que decide o produto)  [nao iniciada]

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

## F2 — Diretor hibrido  [requisito arquitetural preservado; integracao completa apos T9]

- `rules`: melhorar cobertura (numero → big_stat; pergunta → quote;
  enumeracao → cards_row); **workstream obrigatorio pre-`T5` (`T4_PROCESS_GRAMMAR_CLOSURE_GATE`)**
  cobrindo `R4IA-FIND-002`, `R5IA-FIND-001` e `R5IA-FIND-002` (`PO-F0-04/05`).
- `local`: gerenciador de modelo (download do GGUF com hash, versao pinada,
  Apache-2.0), sidecar llama.cpp, decodificacao presa ao JSON Schema.
- `cloud`: BYOK em DPAPI, aviso de custo antes da chamada faturavel, log local
  do que foi enviado.
- Roteador: politica por politica (offline/hibrido/nuvem), escalonamento por
  validacao e por score, e a UI de escolha.
- Testes: adaptadores `fake` cobrindo toda a suite; local e nuvem fora da CI.

**Saida:** o mesmo texto produz o mesmo VisualBrief em qualquer nivel; a
cascata de queda funciona; o app funciona sem rede e sem chave.

## F3 — Voz e sincronia  [pendente]

- Kokoro: porta do `vendor/asm_shell/engine/kokoro_tts.py` para a API do
  diretor, com vozes por idioma e velocidade por cena.
- Timestamps por palavra vindos do Kokoro; verificacao contra ffprobe.
- Alinhamento forcado local (faster-whisper, portado do Kinetostory): adiado
  condicionalmente para audio importado; **retorna ao caminho critico se
  Kokoro nao fornecer timestamps confiaveis**.
- `Edge TTS`: adiado (pos-beta).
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
