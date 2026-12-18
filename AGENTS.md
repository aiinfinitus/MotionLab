# AGENTS.md — regras para quem programa neste repositorio

Voce esta lendo isto porque vai mexer no codigo. siga na ordem.

## 1. O que este projeto e

App desktop (Windows, Python + navegador local) que gera videos explicativos
narrados. O visual e **desenhado por codigo** (SVG/HTML parametrico). A IA
decide **o que** mostrar, nunca **como** desenhar, e devolve sempre JSON.

## 2. Ordem de trabalho (nao altere)

1. `ARCHITECTURE.md` — o desenho do sistema.
2. `docs/CONTRACTS.md` — os contratos que voce nao pode quebrar.
3. `docs/ROADMAP.md` — a fase atual e o criterio de saida dela.
4. `docs/DECISIONS.md` — o que ja foi decidido e por que.
5. `AGENTS.md` (este arquivo) — como trabalhar aqui.

## 3. Regras inviolaveis

- **Nenhum LLM escreve HTML/CSS/JS/SVG.** Saida de IA e `VisualBrief v1`,
  validado contra `schemas/visual_brief_v1.json` e o vocabulario fechado de
  `src/motionlab/contracts/vocabulary.py`.
- **Nenhum tempo estimado no sync.** `SyncPlan` so recebe tempos medidos
  (timestamps do TTS ou alinhamento local). `estimate_duration_ms()` existe
  apenas para layout provisorio e nunca substitui a medicao.
- **Nenhum asset externo obrigatorio.** Ilustracao vem de
  `src/motionlab/illustration/objects.py`. Novo objeto = novo gerador + nova
  entrada no vocabulario + teste.
- **Falha fecha o caminho.** `ContractError` aborta; nao existe fallback
  silencioso que produza saida invalida.
- **Offline e o padrao.** Nenhuma chamada de rede no fluxo normal. Nuvem
  (BYOK) e opcional, uma chamada por video, e so texto do roteiro sai.
- **O texto-fonte manda.** Transcricao e diagnostico; nunca substitui a
  narracao (mesma regra do `vendor/kinetostory/src/alignment.js`).
- **Nao mexa em `vendor/` para "arrumar" bugs.** As mudancas vao para `src/`.
  `vendor/` e referencia/ponto de partida; as correcoes vao no codigo novo.
  Se um bug do vendor precisa ser corrigido, corrija em `src/` e documente.

## 4. Onde mexer em cada tarefa

| Tarefa | Onde |
|---|---|
| Novo layout de cena | `src/motionlab/illustration/layouts.py` + `vocabulary.py` + `schemas/visual_brief_v1.json` |
| Novo objeto procedural | `src/motionlab/illustration/objects.py` + `vocabulary.py` |
| Novo tema | `src/motionlab/illustration/tokens.py` |
| Melhorar decisao do diretor | `src/motionlab/director/rules.py` (offline) ou `prompts.py` (IA) |
| Novo contrato | `schemas/` + `src/motionlab/contracts/loaders.py` + `docs/CONTRACTS.md` |
| TTS / timestamps | `vendor/asm_shell/engine/kokoro_tts.py` (fonte) + `src/motionlab/sync/` |
| Captura de frames / render | `vendor/scene_engine/` + `vendor/asm_shell/slide_render/` |
| Interface do usuario | `vendor/asm_shell/templates/` + `app_desktop.py` (ao migrar, ver `docs/MIGRATION.md`) |
| Empacotamento/licenca | `vendor/asm_shell/tools/`, `build_desktop.spec`, `inno_setup.iss` |

## 5. Como validar

```powershell
cd D:\Projetos-Github\MotionLab

# PoC visual (offline, sem IA)
py -3.14 tools\demo_brief_to_scene.py --out out
py -3.14 tools\demo_brief_to_scene.py --file examples\brief_sample.json --out out

# contrato
py -3.14 tools\validate_brief.py examples\brief_sample.json
py -3.14 tools\validate_brief.py --scene-plan out\scene_plans.json

# suite herdada do shell (quando mexer no vendor/)
cd vendor\asm_shell
.\venv\Scripts\python.exe -m pytest tests -q
```

Criterio de aceite visual: o frame gerado tem que ficar no nivel do
`reference/editorial_pack/final.mp4` (62,6 s, 6 cenas, preset "Editorial
Forest"). Se nao ficar, o trabalho visual nao esta pronto.

## 6. Estilo de codigo

- Python 3.11+ (o alvo e 3.11/3.14). Sem dependencia nova sem justificativa:
  o PoC roda com **stdlib apenas** de proposito (o usuario nao deve instalar
  nada para ver o app funcionar offline).
- Portuguese nos textos de interface e comentarios; identificadores em ingles.
- Docstrings curtas, com o "por que", nao o "o que".
- Nada de `print` no runtime: use `logging`.
- Tipos anotados nas funcoes publicas.

## 7. Git

- Branch por fase: `f1/gramatica-visual`, `f2/diretor`, ...
- Um commit por concern; mensagem no padrao do repo anterior
  (`feat:`, `fix:`, `docs:`, `test:`).
- Nao commite `out/`, `venv/`, `node_modules/`, `dist/`, `build/`, `*.onnx`.

## 8. Perguntas que ja tem resposta (nao reabra)

- "Uso IA para gerar as imagens?" — Nao. A imagem e codigo. IA pode ser o
  *diretor de arte* (JSON), nunca o *desenhista*.
- "Preciso de GPU?" — Nao. Kokoro, Chromium e ffmpeg rodam em CPU.
- "Por que nao reuso o Kinetostory inteiro?" — Runtime e escopo diferentes;
  colhemos as pecas (alinhamento, bridges, contratos), nao o repo.
- "Por que o HyperFrames nao e o motor?" — Dependencia de CDN/npx e check lento;
  o motor proprio usa Chromium ja estagiado pelo ASM.
- "Por que a nuvem sobe?" — Uma chamada por video, so o texto, com BYOK e
  consentimento; e o ultimo nivel da cascata, nao o primeiro.
