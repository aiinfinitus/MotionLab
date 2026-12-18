# LLM Planner Architecture — Phase 10A

Camada de inteligência semântica **acima** do ASM Scene Engine.
O Scene Engine permanece determinístico e LLM-free; toda a lógica de
provider vive em `planner/` dentro do backend do AnimatedSlidesMaker.

```
texto/tópico
  → PlannerAdapter (provider-neutral)
  → ASMStoryboardPlan v1            (único artefato do LLM)
  → compilador determinístico
  → SceneSpec + NarrationScript + NarrationSyncPlan  (por cena)
  → pipeline existente 9C2/9D (boundary, TTS, render, package, import)
```

## Fronteiras

**O LLM decide** (semântica): quais conceitos viram cenas, qual
`visual_type` se aplica, quais elementos textuais aparecem, o que é
narrado e qual beat revela/enfatiza cada elemento.

**O LLM nunca decide** (render): coordenadas, CSS, HTML, JS, SVG, FFmpeg,
paths, executáveis, aritmética de frames. Tudo isso é do compilador e do
engine.

## Contratos

### ASMStoryboardPlan v1 — `planner/schema/storyboard_plan_v1.json`

Schema estrito (`additionalProperties: false`). Bounds: 3–5 cenas,
≤12 elementos/cena, 1–6 beats/cena, ids `^[a-z0-9_-]{1,48}$`, beats
`beat-NNN`, textos limitados (title 90, elemento 240, beat 500,
summary 400). Vocabulário fechado em `planner/vocabulary.py`:

- `visual_type`: title, key_points, process, timeline, comparison,
  statistic, quote, split, cause_effect, diagram, summary
  (mapeados 1:1 para layouts slot-driven do engine)
- `kind` de elemento: concept, step, statistic, label, callout, icon_ref
- `relationships`: sequence, cause, contrast, part_of
- `intent` de beat→elemento: reveal, draw, emphasize, count, highlight
- `theme`: somente temas registrados do engine
- `icon`: somente chaves do registry builtin (44 ícones)

### Compilador — `planner/compile.py`

`compile_storyboard_plan(plan)` → lista de `CompiledScene`
(`scene-001..N`). Propriedades do compilador (§34): ids concretos,
layout, efeitos (`_INTENT_EFFECT`: reveal→fade_up, highlight→fade_in,
emphasize→scale_in, draw→draw, count→count_up), durações, pads de
narração (300 ms lead / 400 ms tail), cores literais por tema
(SceneSpec exige `#hex` — tokens não passam no schema).

Todo `CompiledScene` passa nos **validators autoritativos do engine**
— verificado por `tools/validate_contracts.mjs` (schema + semântica +
sync + targets existentes).

### Providers — `planner/adapters/`

`PlannerAdapter.plan(PlannerRequest) → PlannerResult` (protocol
neutro). Adapters:

- `fake.py` — `DeterministicFakePlannerAdapter`: zero rede/credencial,
  3 cenas (title→process→summary) derivadas deterministicamente do
  texto. Usado por toda a suíte de testes.
- `openai.py` — `OpenAIPlannerAdapter`: **Responses API** com
  Structured Outputs (`text.format.type=json_schema`, `strict:true`),
  `store:false` (stateless), zero tools. HTTP direto via `requests`
  (dependência já existente — zero SDK novo).

### Reparo e retry — políticas separadas (§93)

- **Transporte** (429/5xx/conn): ≤1 retry, respeita `Retry-After`
  (cap 10 s). Timeout default 120 s configurável.
- **Semântico** (schema-válido mas inválido): ≤1 repair com a lista de
  issues (path+message), mesmo provider/modelo. Depois falha fechado
  (`semantic_invalid`).

### Entrada — `normalize_request`

`mode` ∈ `topic` (conhecimento geral) | `source_text` (ancorado no
texto — §78/§79). Bounds: não-vazio, ≤20 000 chars (§16), tema
registrado. A API key (`OPENAI_API_KEY`) só existe no adapter —
nunca em request, plano, spec, projeto ou log (§9/§11).

### Identidade e logging

`canonical.stable_json` (chaves ordenadas, UTF-8) + SHA-256:
`request_identity` (texto normalizado + versões + modelo — sem key)
e `plan_identity` (plano validado). Metadados de diagnóstico
(provider/model/usage/duration/repairs) ficam fora do SceneSpec.

### Prompt injection (§57)

Texto-fonte vai delimitado em `<<< >>>` no user message — é conteúdo,
não instrução. O system prompt (`planner/prompts/planner_v1.txt`,
`PROMPT_ID: asm-storyboard-planner-v1`, versionado no repo — §53)
reforça: plano só usa o vocabulário permitido. A camada de segurança
do validador rejeita HTML, `javascript:`, URLs, paths e caracteres de
controle em **toda** string do plano — fail-closed mesmo se o modelo
desobedecer.

## Live gate

Sem `OPENAI_API_KEY`: todos os testes passam com fake/mock; live gate
é env-skip (`TestLiveOpenAI`). Com chave: plano real gpt-6.1-sol →
validação → compilação → boundary 9C2/9D → TTS (Kokoro PT-BR
recomendado, offline) → pacotes → render final.

## Fora de escopo (10A)

UI de produto, PDF/DOCX/web, geração de imagem, hand/pointer, cache de
planos, Anthropic/Gemini/local, prompts em dashboard externo, billing
de API. Cada um é fase própria.
