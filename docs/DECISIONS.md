# Decisoes (ADR)

Formato curto: contexto → decisao → consequencias.

## ADR-01 — Base do produto e o shell do ASM

**Contexto.** Tres codigos candidatos: `AnimatedSlidesMaker` (Python/Flask,
filho do whiteboardmaker-desktop), `Kinetostory` (Node/ESM, engine local) e o
pack "video-modelo" (projeto HyperFrames com cenas escritas por agente).

**Decisao.** A base do app e o shell do ASM (Flask local, fila, projetos,
FFmpeg, Kokoro, empacotamento, testes). O Kinetostory entra so como doador de
pecas. O pack editorial nao e base: e benchmark visual.

**Consequencias.** Nada de rewrite do shell. Duas linguagens convivem
(Python app + Node engine), como no ASM. `vendor/` nao e editado; mudancas vao
para `src/`.

## ADR-02 — Visual desenhado por codigo, sem pack externo

**Contexto.** O usuario nao quer depender de banco de imagens/licencas de
terceiros; quer que o proprio app crie as imagens.

**Decisao.** Ilustracao procedural: tokens, objetos parametricos e layouts em
`src/motionlab/illustration/`. Objeto novo = gerador + vocabulario + teste.
Empacotes de terceiros so como material opcional e com licenca auditada.

**Consequencias.** Consistencia visual garantida e zero custo por imagem.
Limite: cenas fotorrealistas nao sao possíveis — o app oferece slot para foto
do usuario e (no futuro, opcional) imagem por IA via BYOK.

## ADR-03 — IA local-first, nuvem como escalonamento

**Contexto.** "Nao gastar com IA" e "precisa entender o texto" apontam para
tensao. O modelo local (3–8B quantizado) roda em CPU na maquina do usuario.

**Decisao.** Politica `offline | hibrido | nuvem`, padrao hibrido: regras +
modelo local; nuvem (BYOK) sobe quando a validacao falha duas vezes, quando o
score fica abaixo do piso, ou quando o usuario escolhe. Uma chamada por video.

**Consequencias.** Custo marginal ~zero, funciona sem internet, privacidade
preservada (so o texto sobe, e so com consentimento). O modelo local precisa
ser bom o suficiente para layouts simples — por isso o vocabulario e fechado
e o contrato e rigido.

## ADR-04 — Contrato antes de inteligencia (JSON, nunca codigo)

**Contexto.** LLM escrevendo HTML/CSS/SVG produz saida inconsistente e risco
de execucao.

**Decisao.** A saida da IA e `VisualBrief v1` (JSON Schema estrito, vocabulario
fechado, limites de tamanho). O prompt nunca mostra HTML/CSS/SVG. Falha de
validacao → proximo nivel da cascata.

**Consequencias.** Saida previsivel e auditavel; o compilador e deterministico;
o renderer nunca recebe conteudo de IA, so decisoes.

## ADR-05 — Tempo medido, nunca estimado

**Contexto.** O pack editorial aprendeu na pratica: estimativa desincroniza
legenda e imagem; o Whisper erra palavras em PT.

**Decisao.** `SyncPlan` so recebe tempos medidos: timestamps do Kokoro ou
alinhamento forcado local (faster-whisper) sempre reconciliado com o
texto-fonte. Estimativas existem so para layout provisorio.

**Consequencias.** Revel por palavra e confiavel (drift <= 1 frame); legendas
nunca substituem o texto original.

## ADR-06 — Um produto, tres sapes, sem fundir codigo

**Contexto.** "Devo juntar tudo?" — fundir Python + Node + HTML em um repo e
uma mistura.

**Decisao.** Um produto (um app, um repositorio) com tres sapes de codigo
com fronteiras claras: `src/motionlab/` (novo), `vendor/asm_shell/` (shell),
`vendor/scene_engine/` (render), `vendor/kinetostory/` (audio/ASR).
`vendor/` e referencia; migracao esta em `docs/MIGRATION.md`.

**Consequencias.** Cada parte mantem seu ritmo; a fronteira entre elas e o
`ScenePlan`/`SyncPlan`, nao imports cruzados.

## ADR-07 — Scene Engine (Chromium headless) como motor de render

**Contexto.** HyperFrames (CLI/`npx`) traz CDN, `check` lento (>14 min no
pack editorial) e versao pinada. O ASM ja estagia Node + Chromium headless.

**Decisao.** Usar o Scene Engine do ASM como motor de frames; o HyperFrames
fica apenas como referencia de estilo.

**Consequencias.** Render offline e deterministico; sem CDN; reaproveita o
empacotamento ja planejado. Custo: preciso mapear `ScenePlan` → `SceneSpec v1`
e implementar a captura de frames (F4).

## ADR-08 — Sem geracao de imagem por IA no fluxo padrao

**Contexto.** A maquina de desenvolvimento (GPU de entrada, 16 GB RAM) nao
sustenta difusao local; nuvem cobra por imagem e quebra a promessa de custo.

**Decisao.** Fora do MVP. Slot opcional BYOK previsto, sempre explicitado.

**Consequencias.** A promessa "video sem gastar credito" se mantem; o
diferencial visual esta na gramatica procedural, nao em imagens geradas.

## ADR-09 — Formatos 16:9 e 9:16 desde o inicio

**Contexto.** YouTube longo e Shorts/Reels sao canais de venda diferentes; o
ASM ja produz 1080p30 unico formato.

**Decisao.** `ScenePlan` carrega `format`; layouts tem composicao propria por
formato (nao escala); 1:1 entra no F6.

**Consequencias.** Evita o classico "video 16:9 cortado para 9:16"; cada
formato tem respiro proprio.

## ADR-10 — Licenca comercial so na F5

**Contexto.** O ASM roda em `disabled-personal-use` (sem servidor de licenca,
sem telemetria). Monetizacao internacional exige ativacao.

**Decisao.** Reativar `license_client`/`update_client` do ASM apenas na F5,
com chave em DPAPI e canal de update assinado; ate la, build pessoal.

**Consequencias.** Fases F1–F4 sem dependencia de servidor; gates legais
(FFmpeg GPL, Kokoro/espeak, modelo local, fontes, musica) fechados na F5 com
revisao juridica.

## ADR-11 — IA nao escreve nem escolhe o desenho final

**Contexto.** O usuario quer "imagens sincronizadas com a narracao".

**Decisao.** A IA escolhe *o que* e *quando* (keyword + target). O desenho e
codigo; a animacao e CSS/GSAP com tempos medidos.

**Consequencias.** Determinismo, marca visual estavel e possibilidade de
auditoria: o video inteiro pode ser reproduzido a partir de um `.proj`.

## ADR-12 — Foco no produto unico e congelamento dos doadores (2026-12-25)

**Contexto.** Com os contratos, o diretor offline, a biblioteca procedural e o
motor de sincronia ja presentes no MotionLab, manter evolucao paralela nos
repositorios doadores (`AnimatedSlidesMaker` e `Kinetostory`) dispersa o
esforco e atrasa o primeiro video narrado ponta a ponta.

**Decisao.** O MotionLab passa a ser o produto unico (juncao das pecas do
shell do ASM e das bridges do Kinetostory). `AnimatedSlidesMaker` e
`Kinetostory` ficam **congelados** como doadores: nenhuma feature nova neles;
se o MotionLab precisar corrigir alguma peca vinda deles, a correcao vai para
`src/` do MotionLab, nao para o repositorio doador nem para `vendor/`.

**Adiado explicitamente (reordenacao do roadmap):**

- **Diretor local (GGUF) e nuvem (BYOK) completos** — ficam para depois da
  fatia vertical texto -> MP4 (o diretor por regras basta para provar o
  produto).
- **Data-story e mapas** (graficos/mapa do Kinetostory + gate factual) — so
  pos-beta (F6).
- **Packs de tema vendaveis, dublagem multi-idioma, batch, brand kit e
  4K/60 fps** — so pos-beta (F6).
- **Alinhamento forcado de audio importado e Edge TTS** — so pos-beta.
- **UI alem de PT (EN/ES), timeline visual, mixer avancado, cobranca publica
  e site de vendas** — so pos-beta, salvo decisao explicita de produto.

**Consequencias.** O caminho critico ate o beta fechado e: gramatica visual
aprovada (portao visual >= 8/10), diretor de regras com cobertura real, Kokoro
com timestamps medidos, sincronia/karaoke, captura deterministica, montagem
MP4, fatia vertical em um comando, UI minima, instalador/licenca e kit de beta.
