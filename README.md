# MotionLab

App desktop que transforma um texto em **video explicativo narrado**, com
motion graphics desenhados por codigo. Roda offline, sem gastar credito de IA
por video.

> Nome provisorio. O nome definitivo do produto ainda nao foi decidido — o
> pacote nao depende do nome: a identidade esta isolada em `src/motionlab/__init__.py`
> e na configuracao do shell.

> Foco de produto (2026-12-25; reconciliado em 2026-12-26): o MotionLab e o produto unico; `AnimatedSlidesMaker` e `Kinetostory` sao doadores congelados — ver [ADR-12 em docs/DECISIONS.md](docs/DECISIONS.md#adr-12--foco-no-produto-unico-e-congelamento-dos-doadores-2026-12-25-reconciliado-em-2026-12-26).

## O proposito (em uma frase)

Você escreve (ou cola) um texto; o app decide o que mostrar em cada cena,
narra em voz alta com TTS local, desenha as cenas com uma biblioteca
procedural propria, sincroniza cada imagem com a palavra falada e exporta MP4
(16:9, 9:16, 1:1) com legenda karaoke.

## Estado atual (F0.3 — commit documental local autorizado; publicacao, CI remota, merge e encerramento da F0 NAO executados)

**F1, F2 e R6 ainda nao foram iniciadas.** Estados historicos de auditoria
(`R4`: `NO_GO`; `R5`: `INDEPENDENT_TECHNICAL_GO_FOR_DOCUMENTATION_RECONCILIATION`)
nao significam encerramento da F0 nem publicacao concluida. A sequencia
prioritaria ate o beta fechado e a fatia vertical `texto -> MP4` (`T0..T13` em
`docs/ROADMAP.md`), com `T5` bloqueada ate o fechamento do
`T4_PROCESS_GRAMMAR_CLOSURE_GATE` (`R4IA-FIND-002`, `R5IA-FIND-001` e
`R5IA-FIND-002`). Decisoes formais do Product Owner em
[docs/PRODUCT_OWNER_DECISIONS.md](docs/PRODUCT_OWNER_DECISIONS.md). O beta
fechado inicia em portugues (`pt-BR`); `en-US` e `es-ES` sao obrigatorios
antes do lancamento comercial internacional.

Ja existe e roda neste repositorio:

| Peca | Onde | Estado |
|---|---|---|
| Contrato `VisualBrief v1` + validador proprio (sem dependencias) | `schemas/`, `src/motionlab/contracts/` | implementado e testado |
| Diretor em 3 niveis (regras / modelo local / nuvem) + roteador + score | `src/motionlab/director/` | `rules` implementado e testado (suficiente para `T0..T9`); integracao completa do diretor hibrido (`local`/`cloud`) planejada apos `T9` como requisito arquitetural |
| Compilador brief → plano de cena | `src/motionlab/contracts/compile.py` | implementado e testado |
| Biblioteca de ilustracao procedural (3 temas, 7 layouts, 14 objetos) | `src/motionlab/illustration/` | implementado (revisao e homologacao visual humana pendentes em `T2/T3`) |
| Motor de sincronia (alinhamento + reveals por palavra) | `src/motionlab/sync/` | implementado e testado (integracao ao TTS real pendente em `T5/T6`) |
| Shell do app (Flask + fila + FFmpeg + Kokoro + empacotamento) | `vendor/asm_shell/` | vendorizado como referencia; doador congelado; ainda com identidade "AnimatedSlidesMaker" |
| Scene Engine (TypeScript + Chromium headless) | `vendor/scene_engine/` | vendorizado como referencia (`UNLICENSED` — decisao juridica pendente) |
| Bridges de Kokoro e faster-whisper | `vendor/kinetostory/` | vendorizado como referencia; doador congelado |
| Pack editorial de referencia (6 cenas + MP4 final) | `reference/editorial_pack/` | benchmark visual (`45/45` arquivos preservados) |

**Nao** existe ainda (pendente): TTS integrado ao fluxo (`T5`), captura
deterministica de frames (`T7`), montagem final do MP4 (`T8`), fluxo
texto → MP4 em um comando (`T9`), interface minima (`T10`), instalador/licenca
e gates legais (`T11`), beta fechado (`T12`) e correcoes do beta (`T13`).
`Edge TTS` esta adiado; alinhamento forcado de audio importado esta adiado
condicionalmente (`faster-whisper` retorna ao caminho critico se Kokoro nao
fornecer timestamps confiaveis).

## Como rodar o PoC (sem IA, sem rede)

```powershell
cd D:\Projetos-Github\MotionLab

# 1) texto -> brief (diretor de regras) -> SVG + preview HTML
py -3.14 tools\demo_brief_to_scene.py --out out

# 2) brief pronto -> SVG + preview HTML
py -3.14 tools\demo_brief_to_scene.py --file examples\brief_sample.json --out out

# 3) validar um brief
py -3.14 tools\validate_brief.py examples\brief_sample.json
```

Abra `out\s01.html` no navegador: e o preview da cena com reveal por CSS.

## Estrutura

```
MotionLab/
├─ ARCHITECTURE.md          visao canonica do sistema
├─ AGENTS.md                regras para agentes (Devin/Codex/Claude)
├─ README.md
├─ docs/
│  ├─ ROADMAP.md            fases F0..F6 com criterio de saida
│  ├─ DECISIONS.md          ADRs (decisoes e porque)
│  ├─ CONTRACTS.md          VisualBrief, ScenePlan, SyncPlan, .proj
│  ├─ DIRECTOR.md           regras/local/nuvem, roteamento, score
│  ├─ ILLUSTRATION.md       tokens, objetos, layouts, como estender
│  ├─ MIGRATION.md          como o shell vendorizado vira o app
│  ├─ HANDOFF_CHATGPT.md    brief completo para o ChatGPT + Devin.ai
│  └─ LEGENDS.md            origem e licenca de cada peca copiada
├─ schemas/                 JSON Schema dos contratos
├─ src/motionlab/           codigo novo (contracts, director, illustration, sync)
├─ tools/                   CLI: demo, validacao
├─ examples/                brief de exemplo
├─ vendor/                  codigo herdado (asm_shell, scene_engine, kinetostory)
└─ reference/editorial_pack/  benchmark visual (Hermes/video-modelo)
```

## Principios (nao negociar)

1. **Visual desenhado por codigo.** Sem pack de imagens externo como regra; sem
   geracao de imagem por IA no fluxo padrao.
2. **IA local-first.** Regras + modelo local sao o padrao; nuvem e escalonamento
   opcional com BYOK; nunca ha mais de uma chamada por video.
3. **Contrato antes de inteligencia.** IA devolve JSON validado contra vocabulario
   fechado; falhou, o app cai para o proximo nivel. **Nenhum LLM escreve codigo.**
4. **Tempo medido, nunca estimado.** Sincronia vem de timestamps do TTS ou de
   alinhamento forcado local; o texto-fonte manda sobre a transcricao.
5. **Fechado por padrao.** Entradas nao confiaveis (.proj, pacotes, briefs) sao
   validadas; falhas de validacao abortam o caminho.

## Licenca e legal (pendente antes de vender)

FFmpeg como executavel GPL separado (decisao do ASM), licencas de Kokoro,
phonemizer/espeak, do modelo local, fontes OFL, musica com proveniencia, e o
`LICENSE/NOTICE/EULA` do produto. Detalhes em `docs/DECISIONS.md` e
`vendor/asm_shell/docs/RELEASE_READINESS.md`.
