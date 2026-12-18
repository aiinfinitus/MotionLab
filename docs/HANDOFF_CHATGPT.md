# Handoff para o ChatGPT (e dai para o Devin.ai)

> **Como usar:** cole o bloco "BRIEF" abaixo em uma conversa do ChatGPT e
> peça para ele assumir o papel de *tech lead* do projeto, lendo este
> repositorio como fonte da verdade. O ChatGPT entao conduz o Devin.ai.
>
> O repositorio em `D:\Projetos-Github\MotionLab` e a fonte da verdade; este
> documento e o resumo para contexto de conversa.

---

# BRIEF

## 1. Quem somos e o que estamos construindo

Construindo um **app desktop para gerar videos explicativos narrados**, no mesmo
molde do `whiteboardmaker.online` que ja existe e e vendido
internacionalmente (licenca, instalador Windows, site proprio).

Nome do projeto: **MotionLab** (provisorio — a marca definitiva ainda nao foi
decidida; a identidade esta isolada e pode ser trocada depois).

O produto, em uma frase:

> Voce escreve um texto; o app decide o que mostrar em cada cena, narra em voz
> alta com TTS **local**, desenha as cenas com uma biblioteca **procedural**
> propria, sincroniza cada elemento visual com a palavra falada e exporta MP4
> com legenda karaoke — **sem gastar credito de IA por video**.

## 2. As tres decisoes que definem o produto (nao rever sem motivo)

1. **O visual e desenhado por codigo.** Nao existe banco de imagens de
   terceiros como dependencia; nao existe geracao de imagem por IA no fluxo
   padrao. A IA pode ser *diretor de arte* (escolhe layout/objeto/palavra),
   nunca *desenhista*. Racionalo: maquina de desenvolvimento com GPU de
   entrada e 16 GB de RAM nao sustenta difusao local; e a promessa de
   "video sem gastar credito" e o diferencial comercial.
2. **IA local-first, nuvem como escalonamento.** Padrao: regras deterministicas
   + modelo pequeno local (llama.cpp, Qwen2.5 3B/7B, Apache-2.0). A nuvem
   (OpenAI-compatible, BYOK) so entra quando a validacao falha duas vezes,
   quando o score de qualidade fica abaixo do piso, ou quando o usuario
   escolhe explicitamente. **Uma unica chamada por video** (nao por cena, nao
   por imagem) e **apenas o texto do roteiro** sobe.
3. **Tempo medido, nunca estimado.** Sincronia vem dos timestamps por palavra
   do Kokoro ou de alinhamento forcado local (faster-whisper) reconciliado com
   o texto-fonte. O texto-fonte manda; transcricao nunca substitui a
   narracao.

## 3. Estado atual do repositorio

Rodando hoje, offline e sem IA:

- **Contratos**: `VisualBrief v1`, `ScenePlan v1`, `SyncPlan v1` (JSON Schema
  em `schemas/`) + validador proprio sem dependencias
  (`src/motionlab/contracts/jsonschema_mini.py`).
- **Diretor**: tres adapters (regras/local/nuvem) + roteador com cascata +
  score de qualidade (`src/motionlab/director/`).
- **Compilador** brief → plano de cena (`src/motionlab/contracts/compile.py`).
- **Biblioteca de ilustracao procedural**: 3 temas, 7 layouts, 14 objetos
  parametricos, geracao de SVG e preview HTML
  (`src/motionlab/illustration/`).
- **Motor de sincronia**: alinhamento de palavras e reveals por palavra
  (`src/motionlab/sync/`).
- **Shell do app vendorizado** (Flask local, fila, FFmpeg, Kokoro,
  empacotamento, testes): `vendor/asm_shell/`.
- **Scene Engine** (TypeScript + Chromium headless): `vendor/scene_engine/`.
- **Bridges de Kokoro/faster-whisper**: `vendor/kinetostory/`.
- **Benchmark visual**: `reference/editorial_pack/final.mp4` (62,6 s, 6 cenas,
  preset "Editorial Forest") + os scripts que o geraram.

Nao existe ainda: TTS ligado ao fluxo, captura de frames, montagem final do
MP4, interface do usuario, licenca/ativacao, instalador.

## 4. Arquitetura em uma pagina

```
roteiro/tema
  -> Diretor (rules | local | cloud)      -> VisualBrief v1 (JSON, validado)
  -> Compilador deterministico             -> ScenePlan v1 (por cena)
  -> Kokoro (TTS local)                    -> audio + timestamps por palavra
  -> Motor de sincronia                    -> SyncPlan v1 (reveals no tempo real)
  -> Biblioteca de ilustracao procedural   -> SVG por cena
  -> Scene Engine (Chromium headless)      -> frames / cenas .mp4
  -> Pacote narrado v2 (import validado)   -> cena entra no projeto
  -> FFmpeg (legendas, musica/ducking, loudnorm) -> MP4 final + SRT
```

Camadas do sistema: **shell** (vendorizado, precisa ser recortado/renomeado),
**diretor** (novo), **contratos** (novo), **ilustracao** (novo), **voz/sync**
(novo + vendor), **render** (Scene Engine + FFmpeg), **persistencia/
distribuicao** (`.proj` v6, Inno Setup, licenca).

## 5. O que o Devin.ai deve fazer (ordem)

1. **F0 — Fundacao**: `git init`, `.gitignore` (ja pronto), identidade do app
   no shell vendorizado (renomear `AnimatedSlidesMaker` → MotionLab), suite de
   testes do vendor rodando.
2. **F1 — Gramatica visual** (a fase que decide se o produto vende): revisar
   os 7 layouts contra o benchmark, embutir as fontes OFL, grade editorial,
   composicoes proprias para 16:9 e 9:16, teste de regressao visual por
   layout (hash de frame).
3. **F2 — Diretor hibrido**: gerenciador do modelo local (GGUF com hash),
   sidecar llama.cpp, BYOK em DPAPI, UI de escolha de modo, testes com
   adapters `fake`.
4. **F3 — Voz e sincronia**: Kokoro por cena com timestamps, alinhamento
   local para audio importado, legenda karaoke (ASS/libass) + SRT, reveal por
   palavra com drift <= 1 frame.
5. **F4 — Frames e montagem**: `ScenePlan` → `SceneSpec v1` → frames
   deterministicos, pacote narrado v2, import validado, FFmpeg final, fila com
   progresso/cancelamento.
6. **F5 — Produto e comercial**: interface, `.proj` v6, licenca/trial/update,
   UI EN/PT/ES, site e checkout, gates legais (FFmpeg GPL como exe separado,
   Kokoro/espeak, modelo local, fontes, musica) + `NOTICE`/`EULA`.
7. **F6 — Expansao**: packs de tema, data-story, dublagem, batch, 4K.

## 6. Regras que o agente nao pode quebrar

- Nenhum LLM escreve HTML/CSS/JS/SVG; saida de IA e sempre JSON validado
  contra vocabulario fechado.
- Nenhum tempo estimado no sync.
- Nenhum asset externo obrigatorio.
- Falha fecha o caminho (nunca fallback silencioso que produza saida invalida).
- Offline e o padrao; nada de rede no fluxo normal.
- O texto-fonte manda sobre a transcricao.
- `vendor/` e referencia: mudancas vao para `src/`.
- Criterio visual: o frame tem que ficar no nivel do
  `reference/editorial_pack/final.mp4`.

## 7. Como verificar

```powershell
cd D:\Projetos-Github\MotionLab
py -3.14 tools\demo_brief_to_scene.py --out out                    # diretor de regras
py -3.14 tools\demo_brief_to_scene.py --file examples\brief_sample.json --out out
py -3.14 tools\validate_brief.py examples\brief_sample.json
```

## 8. Como pedir coisas ao ChatGPT

Sugestao de prompt para a conversa:

> "Voce e o tech lead do MotionLab. Leia `ARCHITECTURE.md`, `AGENTS.md`,
> `docs/CONTRACTS.md`, `docs/ROADMAP.md` e `docs/DECISIONS.md` no repo
> `D:\Projetos-Github\MotionLab`. Contexto do negocio: app desktop Windows que
> gera videos explicativos narrados, com visual 100% desenhado por codigo, IA
> apenas como diretor de arte (local-first, nuvem opcional via BYOK), e custo
> por video ~zero. O objetivo e vender internacionalmente como o
> whiteboardmaker.online. Escolha a proxima fase util (F1 hoje), detalhe as
> tarefas, e me passe os prompts para o Devin.ai executar no repo."

## 9. Pendencias que exigem decisao humana (nao decidir sozinho)

- **Nome/marca** do produto e do dominio (ainda em aberto).
- **Preco/licenca** e canal de venda (AppSumo/Dealify ja funcionaram antes).
- **Revisao juridica** dos gates de licenca (FFmpeg, Kokoro/espeak, edge-tts,
  modelo local, fontes, musica).
- **Decisao sobre o Scene Engine `UNLICENSED`** antes de distribuir.
- **Escopo da F6** (packs, dublagem, batch) e o preco de cada pack.

# FIM DO BRIEF
