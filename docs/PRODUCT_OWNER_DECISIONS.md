# Registro de Decisoes do Product Owner — MotionLab

> Registro versionavel de adjudicacoes e diretrizes formais do Product Owner
> (`RAFAEL_BAZILIO`). Nenhum texto historico ausente e reconstruido ou
> apresentado como citacao literal: lacunas de proveniencia sao identificadas
> explicitamente ate o arquivamento dos originais.

---

## 1. Decisoes `PO-R5-01` a `PO-R5-06` (remediacao F0.3-R5)

**Proveniencia consolidada atual (`DOC-FIND-001`):** ratificacao consolidada
emitida pelo Product Owner (`RAFAEL_BAZILIO`) em `2026-12-26` sob o token
`MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED`
(`PO_R5_01_TO_06 = PRESERVED` / ratificacao consolidada).

**Lacuna historica original preservada:** os textos individuais literais
originais de `PO-R5-01` a `PO-R5-06` **nao** estao arquivados como documentos
autonomos no repositorio nem nos pacotes `P03`, `P04` ou `P05`. Os registros
abaixo refletem a ratificacao consolidada atual e **nao** constituem
transcricoes literais historicas.

| ID | Texto efetivamente ratificado nesta autorizacao consolidada | Data da ratificacao atual | Escopo | Restricoes | Fonte e token autorizativo | Status | Relacao com ADRs / requisitos / roadmap |
|---|---|---|---|---|---|---|---|
| `PO-R5-01` | Ratificacao consolidada da preservacao do mandato de remediacao direcionada F0.3-R5 sobre `R4IA-FIND-001` (lacuna historica literal original preservada). | 2026-12-26 | Remediação F0.3-R5 | Nao apresentar como transcricao literal historica; `P04`/`P05` imutaveis | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` (ref. coletiva `P04` linha 5) | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | F0.3-R5 / `R4IA-FIND-001` |
| `PO-R5-02` | Ratificacao consolidada da preservacao do nao agravamento de `R4IA-FIND-002` na R5 (nota verificada em `P04/FINDINGS_AND_GATE_RECONCILIATION.md` linha 20; lacuna historica literal original preservada). | 2026-12-26 | Nao agravamento de `R4IA-FIND-002` na R5 | Guardas de nao regressao; sem correcao editorial na R5; nao apresentar como transcricao literal historica | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` (ref. `P04/FINDINGS_AND_GATE_RECONCILIATION.md` l. 20) | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | `R4IA-FIND-002` / `T4_PROCESS_GRAMMAR_CLOSURE_GATE` |
| `PO-R5-03` | Ratificacao consolidada da preservacao do escopo autorizado da F0.3-R5 (lacuna historica literal original preservada). | 2026-12-26 | Remediação F0.3-R5 | Nao apresentar como transcricao literal historica; `vendor`/`schemas` intactos | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` (ref. coletiva `P04` linha 5) | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | F0.3-R5 |
| `PO-R5-04` | Ratificacao consolidada da preservacao do escopo autorizado da F0.3-R5 (lacuna historica literal original preservada). | 2026-12-26 | Remediação F0.3-R5 | Nao apresentar como transcricao literal historica | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` (ref. coletiva `P04` linha 5) | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | F0.3-R5 |
| `PO-R5-05` | Ratificacao consolidada da preservacao do escopo autorizado da F0.3-R5 (lacuna historica literal original preservada). | 2026-12-26 | Remediação F0.3-R5 | Nao apresentar como transcricao literal historica | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` (ref. coletiva `P04` linha 5) | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | F0.3-R5 |
| `PO-R5-06` | Ratificacao consolidada da preservacao do escopo autorizado da F0.3-R5 (lacuna historica literal original preservada). | 2026-12-26 | Remediação F0.3-R5 | Nao apresentar como transcricao literal historica | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` (ref. coletiva `P04` linha 5) | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | F0.3-R5 |

---

## 2. Decisoes `PO-AG-01` a `PO-AG-10` (reconciliacao ADR-12 e roadmap vertical)

**Proveniencia consolidada atual (`DOC-FIND-001`):** ratificacao consolidada
emitida pelo Product Owner (`RAFAEL_BAZILIO`) em `2026-12-26` sob o token
`MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED`
(`PO_AG_01_TO_10 = PRESERVED` / ratificacao consolidada).

**Lacuna historica original preservada:** os textos literais individuais
mapeados um-a-um para cada identificador `PO-AG-01`..`PO-AG-10` **nao** constam
como arquivo autonomo no repositorio nem nos pacotes `P03`, `P04` ou `P05`. Os
registros abaixo refletem a ratificacao consolidada atual e **nao** constituem
transcricoes literais historicas.

**Diretrizes substantivas consolidadas ratificadas (sem atribuicao arbitraria
a IDs individuais nao arquivados, exceto `PO-AG-05` explicitamente citado):**

- MotionLab como produto unico; `AnimatedSlidesMaker` e `Kinetostory`
  congelados como doadores; correcoes em `src/`; `vendor/` como referencia.
- Fatia vertical `texto -> MP4` como prioridade (`T0..T13`); diretor por
  regras suficiente para o primeiro fluxo vertical.
- Integracao completa do diretor hibrido (`local` + `cloud` BYOK) **apos T9**,
  preservada como requisito arquitetural (nao condicionada exclusivamente a
  demanda paga) — referenciada explicitamente como `PO-AG-05`.
- `Edge TTS` adiado (pos-beta).
- Alinhamento forcado de audio importado adiado condicionalmente;
  `faster-whisper` retorna ao caminho critico se Kokoro nao fornecer
  timestamps confiaveis.
- Beta fechado inicialmente em portugues (`pt-BR`); `en-US` e `es-ES`
  obrigatorios antes do lancamento comercial internacional.
- Formatos `16:9`, `9:16` e `1:1` preservados (alinhado ao ADR-09).
- Site proprio de vendas e cobranca publica pertencem a **F5** (requisitos do
  lancamento comercial, nao expansao opcional da F6); podem ser adiados ate
  depois do beta fechado, sem decidir nome definitivo, preco, canal de vendas
  ou solucao de pagamento (`DOC-FIND-002`).

| ID | Texto efetivamente ratificado nesta autorizacao consolidada | Data da ratificacao atual | Escopo | Restricoes | Fonte e token autorizativo | Status | Relacao com ADRs / requisitos / roadmap |
|---|---|---|---|---|---|---|---|
| `PO-AG-01` | Ratificacao consolidada do conjunto de diretrizes ADR-12 / roadmap vertical (lacuna historica literal individual preservada). | 2026-12-26 | Diretrizes ADR-12 / roadmap | Nao apresentar como transcricao literal historica; sem atribuicao arbitraria | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-12 / `docs/ROADMAP.md` |
| `PO-AG-02` | Ratificacao consolidada do conjunto de diretrizes ADR-12 / roadmap vertical (lacuna historica literal individual preservada). | 2026-12-26 | Diretrizes ADR-12 / roadmap | Nao apresentar como transcricao literal historica; sem atribuicao arbitraria | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-12 / `docs/ROADMAP.md` |
| `PO-AG-03` | Ratificacao consolidada do conjunto de diretrizes ADR-12 / roadmap vertical (lacuna historica literal individual preservada). | 2026-12-26 | Diretrizes ADR-12 / roadmap | Nao apresentar como transcricao literal historica; sem atribuicao arbitraria | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-12 / `docs/ROADMAP.md` |
| `PO-AG-04` | Ratificacao consolidada do conjunto de diretrizes ADR-12 / roadmap vertical (lacuna historica literal individual preservada). | 2026-12-26 | Diretrizes ADR-12 / roadmap | Nao apresentar como transcricao literal historica; sem atribuicao arbitraria | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-12 / `docs/ROADMAP.md` |
| `PO-AG-05` | Ratificacao consolidada: integracao completa do diretor hibrido apos `T9`, preservada como requisito arquitetural (nao expansao comercial opcional); lacuna historica literal original preservada. | 2026-12-26 | Diretor hibrido / `T9` | Nao apresentar como transcricao literal historica | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` (mandato F0.3 §7) | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-03 / ADR-12 / `Pos-T9` / F2 |
| `PO-AG-06` | Ratificacao consolidada do conjunto de diretrizes ADR-12 / roadmap vertical (lacuna historica literal individual preservada). | 2026-12-26 | Diretrizes ADR-12 / roadmap | Nao apresentar como transcricao literal historica; sem atribuicao arbitraria | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-12 / `docs/ROADMAP.md` |
| `PO-AG-07` | Ratificacao consolidada do conjunto de diretrizes ADR-12 / roadmap vertical (lacuna historica literal individual preservada). | 2026-12-26 | Diretrizes ADR-12 / roadmap | Nao apresentar como transcricao literal historica; sem atribuicao arbitraria | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-12 / `docs/ROADMAP.md` |
| `PO-AG-08` | Ratificacao consolidada do conjunto de diretrizes ADR-12 / roadmap vertical (lacuna historica literal individual preservada). | 2026-12-26 | Diretrizes ADR-12 / roadmap | Nao apresentar como transcricao literal historica; sem atribuicao arbitraria | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-12 / `docs/ROADMAP.md` |
| `PO-AG-09` | Ratificacao consolidada do conjunto de diretrizes ADR-12 / roadmap vertical (lacuna historica literal individual preservada). | 2026-12-26 | Diretrizes ADR-12 / roadmap | Nao apresentar como transcricao literal historica; sem atribuicao arbitraria | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-12 / `docs/ROADMAP.md` |
| `PO-AG-10` | Ratificacao consolidada do conjunto de diretrizes ADR-12 / roadmap vertical (lacuna historica literal individual preservada). | 2026-12-26 | Diretrizes ADR-12 / roadmap | Nao apresentar como transcricao literal historica; sem atribuicao arbitraria | Ordem PO `2026-12-26` / `MOTIONLAB_F0_3_FINAL_DOCUMENTARY_LOCAL_COMMIT_AUTHORIZED` | `RATIFIED_BY_CURRENT_CONSOLIDATED_AUTHORIZATION` | ADR-12 / `docs/ROADMAP.md` |

---

## 3. Decisoes `PO-F0-01` a `PO-F0-10` (adjudicacao final F0.3)

**Autoridade:** `RAFAEL_BAZILIO` (`PRODUCT_OWNER`) | **Data da ratificacao:** `2026-12-26` | **Token de autorizacao:** `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | **Fonte:** ordem formal de execucao recebida na sessao documental F0.3 em `2026-12-26`.

| ID | Texto autorizado | Data | Escopo | Restricoes | Fonte de autorizacao | Status | Relacao com ADRs / requisitos / roadmap |
|---|---|---|---|---|---|---|---|
| `PO-F0-01` | Aceitar o GO tecnico da R5 dentro do dominio efetivamente auditado, sem declarar representabilidade universal. | 2026-12-26 | Reauditoria R5 (`P05`) | Nao generalizar alem do dominio auditado | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | `SA-G06`, `SA-G08`, `W2`, `W8`, `P05` |
| `PO-F0-02` | `R5IA-FIND-001` permanece `OPEN_NON_BLOCKING_DEFERRED_TO_F2_T4`, mediante excecao formal e delimitada ao criterio de encerramento da F0. Registrar que existe rejeicao indevida de entrada contratualmente representavel e tensao com `SA-REQ-048`. Nao declarar o defeito corrigido. | 2026-12-26 | `R5IA-FIND-001` / excecao delimitada F0 | Excecao **nao** enfraquece permanentemente `SA-REQ-048`; nao marcar como corrigido | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | `SA-REQ-048`, `docs/known_defects_register.json`, `T4_PROCESS_GRAMMAR_CLOSURE_GATE` |
| `PO-F0-03` | `R5IA-FIND-002` permanece `OPEN_NON_BLOCKING_DEFERRED_TO_F2_T4`. Registrar a degradacao semantica da cena isolada contendo apenas o marcador numerico. Nao declarar o defeito corrigido. | 2026-12-26 | `R5IA-FIND-002` | Registrar degradacao semantica (`scene[0].narration="1."`); nao marcar como corrigido | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | `SA-REQ-047`, `W2`, `T4_PROCESS_GRAMMAR_CLOSURE_GATE` |
| `PO-F0-04` | Consolidar `R4IA-FIND-002`, `R5IA-FIND-001` e `R5IA-FIND-002` em workstream obrigatorio de gramatica processual e representabilidade na `T4`. | 2026-12-26 | Workstream `T4` / F2 | Obrigatorio; escopo consolidado | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | `docs/ROADMAP.md` (`T4`, `F2`) |
| `PO-F0-05` | Os tres achados deverao ser corrigidos e verificados antes da autorizacao da `T5`. Nao adiar para integracao hibrida pos-`T9`, beta ou F6. | 2026-12-26 | Gate `T4 -> T5` | `T5_AUTHORIZATION = BLOCKED_UNTIL_T4_PROCESS_GRAMMAR_CLOSURE` | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | `T4_PROCESS_GRAMMAR_CLOSURE_GATE`, `T5` |
| `PO-F0-06` | Reconciliar o contador `REPRESENTABLE_PROCESS_REJECTIONS = 0`. Registrar que o denominador historico compreendia exclusivamente processos numerados multietapa abrangidos pelo corpus autoritativo. Nao modificar retroativamente `P04` ou `P05`. Nao apresentar o contador como prova de ausencia universal de rejeicoes indevidas. | 2026-12-26 | Integridade historica de metricas | `P04` e `P05` imutaveis | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | `P04`, `P05`, `docs/known_defects_register.json` |
| `PO-F0-07` | Arquivar as decisoes do Product Owner com proveniencia verificavel. | 2026-12-26 | Governanca documental | Sem fabricar textos historicos ausentes | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | Este arquivo (`docs/PRODUCT_OWNER_DECISIONS.md`) |
| `PO-F0-08` | Apresentar o diff documental final para aprovacao antes do commit. | 2026-12-26 | Controle de mudancas | `COMMIT_AUTHORIZED = NO` nesta missao | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | `FINAL_DOCUMENTATION_DIFF.patch` |
| `PO-F0-09` | Preservar todos os demais requisitos arquiteturais, achados e gates residuais. | 2026-12-26 | Integridade de requisitos e gates | Sem encerrar artificialmente gates futuros (`RESIDUAL-GATE-001..006`, `UNLICENSED`, Chromium `NOT_VERIFIED`, 9 XFAIL) | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | `docs/residual_gates_register.json`, `docs/known_defects_register.json` |
| `PO-F0-10` | Nao iniciar R6, F1 ou F2. Nao publicar ou executar merge. | 2026-12-26 | Limites de execucao | `PUSH/MERGE/PR/CI/F1/F2/R6 = NO` | `MOTIONLAB_F0_3_FINAL_PO_ADJUDICATION_AUTHORIZED` | `RATIFIED` | Governanca F0.3 |
