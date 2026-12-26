# MotionLab

App desktop que transforma um texto em **video explicativo narrado**, com
motion graphics desenhados por codigo. Roda offline, sem gastar credito de IA
por video.

> Nome provisorio. O nome definitivo do produto ainda nao foi decidido — o
> pacote nao depende do nome: a identidade esta isolada em `src/motionlab/__init__.py`
> e na configuracao do shell.

> Foco de produto (2026-12-25): o MotionLab e o produto unico; `AnimatedSlidesMaker` e `Kinetostory` sao doadores congelados — ver [ADR-12 em docs/DECISIONS.md](docs/DECISIONS.md#adr-12--foco-no-produto-unico-e-congelamento-dos-doadores-2026-12-25).

## O proposito (em uma frase)

Você escreve (ou cola) um texto; o app decide o que mostrar em cada cena,
narra em voz alta com TTS local, desenha as cenas com uma biblioteca
procedural propia, sincroniza cada imagem com a palavra falada e exporta MP4
(16:9, 9:16, 1:1) com legenda karaoke.

## Estado atual (F1 — fundacao da gramatica visual)

Ja existe e roda neste repositorio:

| Peca | Onde | Estado |
|---|---|---|
| Contrato `VisualBrief v1` + validador proprio (sem dependencias) | `schemas/`, `src/motionlab/contracts/` | pronto |
| Diretor em 3 niveis (regras / modelo local / nuvem) + roteador + score | `src/motionlab/director/` | pronto (local e nuvem precisam de provedor configurado) |
| Compilador brief → plano de cena | `src/motionlab/contracts/compile.py` | pronto |
| Biblioteca de ilustracao procedural (3 temas, 7 layouts, 14 objetos) | `src/motionlab/illustration/` | pronto (precisa de revisão visual humana) |
| Motor de sincronia (alinhamento + reveals por palavra) | `src/motionlab/sync/` | pronto (falta ligar ao TTS real) |
| Shell do app (Flask + fila + FFmpeg + Kokoro + empacotamento) | `vendor/asm_shell/` | vendorizado, ainda com identidade "AnimatedSlidesMaker" |
| Scene Engine (TypeScript + Chromium headless) | `vendor/scene_engine/` | vendorizado |
| Bridges de Kokoro e faster-whisper | `vendor/kinetostory/` | vendorizado |
| Pack editorial de referencia (6 cenas + MP4 final) | `reference/editorial_pack/` | benchmark visual |

**Nao** existe ainda: TTS integrado ao fluxo, captura de frames, montagem final
do MP4, interface do usuario, licenca/ativacao, instalador.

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
