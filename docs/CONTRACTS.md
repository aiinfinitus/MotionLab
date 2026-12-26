# Contratos

Quatro contratos governam o sistema. Mudar qualquer um deles e um evento
grande: atualize o schema, o validador, o compilador e este documento juntos.

| Contrato | Schema | Quem produz | Quem consome |
|---|---|---|---|
| `VisualBrief v1` | `schemas/visual_brief_v1.json` | Diretor (regras/local/nuvem) | Compilador, validador |
| `ScenePlan v1` | `schemas/scene_plan_v1.json` | Compilador | Renderizador procedural |
| `SyncPlan v1` | `schemas/sync_plan_v1.json` | Motor de sincronia (tempos medidos) | Renderizador, legendas, montagem |
| `SceneSpec v1` | `vendor/scene_engine/schemas/scene-spec-v1.schema.json` | Adaptador (F4) | ASM Scene Engine |

## VisualBrief v1 — o unico artefato que a IA pode produzir

```json
{
  "version": "1",
  "language": "pt-BR",
  "theme": "editorial-forest",
  "format": "16:9",
  "title": "Video explicativo por codigo",
  "scenes": [
    {
      "id": "s01",
      "layout": "title",
      "narration": "Texto que sera falado em voz alta.",
      "headline": "Titulo curto visivel",
      "subhead": "Linha de apoio",
      "blocks": [{ "id": "b0", "title": "Cartao 1", "meta": "apoio", "index": "01", "object": "clock" }],
      "steps":  [{ "id": "s0", "title": "Passo 1", "meta": "detalhe" }],
      "stat":   { "value": "80%", "label": "do total", "delta": "+12" },
      "objects":[{ "id": "o0", "kind": "chart", "variant": "default" }],
      "reveals":[{ "target": "b0", "keyword": "sincronia", "intent": "reveal" }],
      "source_ref": "opcional: referencia da origem do dado"
    }
  ]
}
```

Regras do contrato:

- `layout` ∈ {title, cards_row, big_stat, process, quote, summary, comparison}.
- `objects[].kind` ∈ vocabulario de `contracts/vocabulary.py` (14 tipos).
- `narration` e o texto que sera falado: **nao pode conter numero que nao
  esteja no proprio texto** (garantia factual minima).
- `reveals[].target` aponta para `blocks[].id`, `steps[].id`, `objects[].id` ou
  `"stat"` somente quando a cena contem `stat`.
- IDs de `blocks`, `steps` e `objects` sao unicos conjuntamente no escopo de
  cada cena. IDs podem se repetir em cenas diferentes. `stat` e alvo reservado:
  nenhum bloco, etapa ou objeto pode usar `id: "stat"`.
- `blocks[].object`, quando presente, usa o mesmo vocabulario fechado de
  `objects[].kind`.
- `reveals[].keyword` deve aparecer literalmente em `narration` (o score de
  qualidade mede isso).
- `additionalProperties: false` em tudo: campo novo exige schema novo.

Politica normativa de correspondencia de `keyword`:

- antes da comparacao, keyword e narracao sao normalizadas para NFC; formas
  canonicamente equivalentes NFC/NFD representam o mesmo texto;
- depois aplica-se `casefold` Unicode e uma nova normalizacao NFC, de modo que
  a comparacao use uma forma canonica estavel sem depender da caixa original;
- acentos nao sao transliterados nem removidos: `acao` e `ação` permanecem
  distintos;
- a ocorrencia e literal e contigua: espacos e pontuacao presentes dentro da
  keyword devem ser exatamente os mesmos na narracao;
- a ocorrencia deve comecar e terminar em fronteira de palavra Unicode. Letras,
  digitos, `_` e marcas combinantes Unicode contam como constituintes de palavra;
  pontuacao adjacente nao impede uma palavra completa, mas prefixo/sufixo dentro
  de uma palavra maior nao conta;
- nao se usa similaridade semantica, LLM, transcricao ou correcao automatica;
  o texto-fonte de `narration` nunca e alterado pelo validador.

## ScenePlan v1 — o plano por cena

Derivado deterministicamente do brief. Carrega `format`, `width`, `height`,
`layout`, `theme`, `headline`, `subhead`, `footer`, `blocks`, `steps`, `stat`,
`objects` e `reveals` (com `at_ms` real, preenchido pelo `SyncPlan`).

`duration_ms` no plan e **provisorio** (estimativa de layout) ate o TTS
medir; o valor final vem do `SyncPlan`.

## SyncPlan v1 — tempos medidos

Por cena: `duration_ms`, `words[]` (`i`, `text`, `start_ms`, `end_ms`),
`cues[]` (legenda por frase) e `reveals[]` (`target`, `at_ms`, `keyword`,
`intent`).

Invariantes verificadas pelo validador:

- palavras ordenadas e sem sobreposicao;
- `end_ms >= start_ms`;
- `at_ms` dentro da duracao da cena: `0 <= at_ms <= duration_ms`, com o
  instante final incluso. Timestamp negativo ou maior que a duracao e invalido;
  nao existe fallback nem estimativa para `at_ms` ausente.

Fontes legitimas de tempo:

1. **Kokoro local** — timestamps por palavra do proprio sintetizador (padrao).
2. **Alinhamento forcado local** — faster-whisper (portado do Kinetostory)
   reconciliado com o texto-fonte (audio importado, Edge TTS, gravacao do
   usuario).

Proibido: estimar tempo de palavra sem medicao.

## `.proj` (projeto do usuario) — v6

Evolucao do `.asmproj` v5 do ASM. Estrutura:

```
project.json      { version, settings, scenes[], music, brand, brief }
assets/           midia do projeto (project-owned), referenciada por SHA-256
```

Regras: assets copiados para dentro do projeto; hash verificado na importacao
e no save; migracao de versao explicita e sem "smuggling" (versao futura
rejeitada).

## Contrato do pacote de cena narrado (herdado)

`vendor/scene_engine/schemas/` define `narration-audio-attachment-v1`,
`narration-timing-v1`, `narration-sync-plan-v1` e `scene-spec-v1`. O import
valida tudo (paths, hashes, duracao via ffprobe, coerencia audio↔video dentro
de 1 frame). **Nao contorne esse import**: qualquer caminho novo de media tem
que passar por ele.
