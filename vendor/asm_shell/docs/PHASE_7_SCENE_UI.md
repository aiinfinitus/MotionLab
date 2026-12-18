# Fase 7 — Interface de Cenas: Drag-and-Drop + Preview de Áudio

## Delta real implementado

O portão da Fase 7 identificou que listagem de cenas e edição de narração já
estavam implementados. O delta efetivo desta fase:

1. **Drag-and-drop nativo** para reordenação de cenas;
2. **Preview de áudio por cena** (TTS + importado) com player singleton;
3. **Hardening** do endpoint legado `/preview_audio`;
4. **Novo endpoint** `POST /api/slide-video/preview-imported-audio`;
5. **Correção de estado**: campos editados (narração, voz, playback, fonte de
   áudio) agora sincronizam com o objeto da cena — `renderScenes()` não apaga
   mais dados não salvos ao reordenar.

Sem `.asmproj` v4 (`version` permanece **3**), sem bibliotecas externas, sem
alterações no core de render ou no mixer de música.

## Já existente (preservado)

- Listagem de cenas com título, nome de arquivo, duração e controles;
- Edição de narração por cena (textarea → `narration_text` → Save/reload/render);
- Botões ↑/↓ (`moveScene`) — mantidos como fallback e acessibilidade;
- Persistência de `order = idx + 1`, Save/Open/Save As, missing/relink,
  legendas, música global e dirty state.

## Drag-and-drop

- HTML5 Drag and Drop nativo, sem SortableJS/React/Vue;
- Somente o **handle `☰`** (`draggable="true"`, `title`, `aria-label`) inicia
  o arrasto — textarea/selects/inputs nunca são arrastáveis;
- Identidade por `scene.id` (`draggedSceneId`), não por índice — o drop
  localiza `from`/`targetIdx` via `findIndex`, faz `splice` no array `scenes`,
  `renderScenes()` e `markDirty()`;
- Drop antes/depois: `clientY` vs. midpoint do card alvo
  (`drag-over-before`/`drag-over-after`, determinístico);
- Re-render somente no drop confirmado; drop na própria cena e drag cancelado
  são no-op;
- A cena move como objeto completo (id, vídeo, narração, voz, fonte, áudio
  importado, playback, legenda, flags) — verificado em browser.

## Preview de áudio por cena

Botão `▶ Ouvir` / `■ Parar` + hint por cena, ao lado dos controles de áudio.

| `audio_source` | Comportamento |
|---|---|
| `tts` | `POST /preview_audio` (endpoint legado reusado) com **texto e voz atuais do formulário** — não exige Save. Disabled + hint quando textarea vazio. Cada clique gera nova prévia (sem cache; edição torna a anterior stale). |
| `import` | `POST /api/slide-video/preview-imported-audio` → stream do asset atual (não regenera). Funciona para upload fresco (`UPLOADS_DIR/slide_audio`), projeto salvo e fork Save As (`PROJECTS_DIR/<id>/assets`) via `project_id` + `asset_path` resolvido por `resolve_media_path`. Disabled + hint se `audio_missing`/sem path. |
| `silent` | Disabled + "Esta cena não possui áudio." |
| `original` | Disabled + "Prévia de áudio original ainda indisponível." — `keep_original_audio` não é consumido pelo pipeline (`scene_renderer._resolve_narration_audio`); bug preexistente mantido como release blocker, não corrigido nesta fase. |

### Player singleton

Um `HTMLAudioElement` global (`scenePreviewAudio`): iniciar preview em outra
cena para o anterior. Estados: `Gerando...`/`Carregando...` (loading, disabled,
lock global `previewLoadingSceneId` — uma geração por vez), `■ Parar` (playing),
erro restaura botão + `setStatus`. `stopSceneAudioPreview()` pausa, limpa
handlers, revoga blob URL (`URL.revokeObjectURL`) e restaura o botão.

**Preview nunca chama `markDirty()`**, nunca entra no payload nem no manifesto
— arquivos `preview_<uuid>.mp3` ficam em `PREVIEW_AUDIO_DIR` com cleanup de 24h
existente.

### Requests assíncronas: identidade por `scene.id` + contexto de projeto

Callbacks de preview nunca usam o `idx` capturado no clique após um `await`:

- Cada request carrega `{token, sceneId, projectId, contextVersion, controller}`
  (`previewRequestSeq` monotônico + `previewContextVersion` + `AbortController`);
- Após qualquer `await`, `isPreviewRequestCurrent(req)` exige: request ainda
  ativa, mesmo `contextVersion`, mesmo `project.id` e a cena presente — caso
  contrário a resposta (sucesso ou erro) é **descartada** sem tocar DOM,
  player ou status. Blob URL criada por resposta stale é revogada na hora;
- Resposta válida religa o card por `findSceneIndexById(req.sceneId)` — a
  cena pode ter mudado de posição durante a geração (reorder **não**
  invalida a request: o áudio de A toca e o `■ Parar` aparece no card
  atual de A);
- Iniciar preview de outra cena aborta a geração pendente
  (`_cancelPendingPreviewRequest`);
- `invalidateScenePreviewContext()` — incrementa `contextVersion`, aborta a
  request pendente, limpa loading e para o player — é chamada no início de
  `applyProject()` (Open gerenciado, Open externo, Save As) e no New Project
  bem-sucedido. Save normal **não** invalida;
- `previewLoadingSceneId`/`activePreviewSceneId` guardam sempre `scene.id`,
  nunca índice; `renderScenes()` deriva loading/playing/disabled por id.

### Invalidação por mudança da própria cena

`invalidatePreviewForScene(sceneId)` é chamada sempre que uma entrada que
alimenta a prévia muda — texto (`narration_text`), voz (`narration_voice`),
fonte (`audio_source`), remoção de áudio importado e upload de novo arquivo:

- Se a request em voo pertence à cena: `AbortController.abort()`, request e
  loading limpos — resposta stale (sucesso ou erro) é descartada;
- Se a cena está tocando: `stopSceneAudioPreview()` — a prévia deixou de
  representar o estado atual;
- O card é religado por `scene.id` e os controles atualizados;
- **Não** incrementa `previewContextVersion` — o projeto não mudou.

`uploadAudio` captura `scene.id` + `project.id` + `previewContextVersion`
antes do `await`. Após a resposta, se o contexto mudou (Open/New/Save As) ou
a cena sumiu, o resultado é descartado — nada de modelo, UI, dirty ou status
do projeto novo é tocado (o arquivo pode ficar órfão em `UPLOADS_DIR`, fora
de qualquer manifesto; cleanup futuro). Válido, escreve no objeto atual
(`scenes[findSceneIndexById(sceneId)]`) e religa o card por id — reorder
durante upload não desvia a escrita para a cena errada.

### Lifecycle do player: callbacks vinculados à instância

`_playScenePreview` cria o `Audio` em variável local e todo callback
(`ended`, `error`, `play().catch`) só age se a instância ainda for o player
ativo (`scenePreviewAudio === audio && activePreviewSceneId === req.sceneId`).
Uma Promise rejeitada ou evento tardio de um `Audio` antigo não para o player
novo, não revoga o blob dele e não exibe erro stale.

### `removeImportedAudio` — sincronização completa

Além do DOM, o objeto da cena é totalmente atualizado:
`audio_source='tts'`, `imported_audio_id/path/name` limpos, `audio_ref=null`,
`audio_missing=false`, `expected_audio_path` limpo. Consequências verificadas
em browser: `renderScenes()`/reorder não restaura o rádio `import`; Save e
Save As não carregam nem copiam referência/asset de áudio removido.

## Segurança

- `POST /preview_audio` hardening: `text` deve ser string não vazia ≤
  `MAX_NARRATION_LEN`; `voice` string ≤ `MAX_VOICE_LEN` (default
  FranciscaNeural quando ausente — sem whitelist rígida);
- `/preview-imported-audio`: POST com JSON (path nunca na URL), `project_id`
  validado por `validate_project_id`, `asset_path` resolvido apenas dentro de
  `allowed_media_roots(project_id)` com `ALLOWED_AUDIO_EXTENSIONS`, `probe_media`
  confirma stream de áudio. Traversal, absoluto externo, UNC, cross-project,
  extensão inválida e arquivo sem áudio → 400;
- Frontend usa `fetch → blob → URL.createObjectURL` → `HTMLAudioElement`;
- Dados de cena continuam aplicados via `textContent`/`.value` (XSS verificado
  em browser: narração e filename hostis não injetam elementos).

## Endpoints

| Rota | Mudança |
|---|---|
| `POST /preview_audio` | Hardening de validação (tipos e tamanhos) |
| `POST /api/slide-video/preview-imported-audio` | **Novo** — stream seguro do asset importado |

## Testes

- `tests/test_phase7_scene_ui.py` — **67 testes**: estrutura do template (11),
  endpoint TTS (11), endpoint imported (11), persistência de ordem/Save As/v3
  (5), render order real com frames RGB (1), hardening assíncrono do preview
  — marcadores estruturais (16), invalidação por input da cena + sincronização
  de remove/upload — marcadores estruturais (6), lifecycle assíncrono —
  player por instância + contexto de upload — marcadores estruturais (6);
- Browser race audit (Playwright + Chrome, fetch controlado por gate,
  `D:\AnimatedSlidesMaker-Test-Artifacts\phase7-hardening\`) — **26 checks**:
  inflight+reorder, inflight+2 reorders, inflight+open, inflight+new,
  imported+open (blob não criado/abort), old-vs-new response, erro stale
  ignorado, erro current exibido, text-edit/voice-edit/source-silent/
  source-import em voo, imported-remove em voo, playback ativo + edição,
  remove + reorder, stale play()/error/ended do Audio antigo ignorados,
  ended do player atual funciona, upload+reorder/open/new/save-as
  descartados, stale upload error silencioso;
- Remove-persist audit — **5 checks**: payload pós-remove sem refs, remove +
  save + reopen limpo, manifesto em disco sem `audio_path`/`audio_ref`,
  Save As sem refs no fork, asset de áudio removido não copiado;
- E2E browser real (Playwright + Chrome, artefatos em
  `D:\AnimatedSlidesMaker-Test-Artifacts\phase7\`) — **36 checks**: 4 cenas
  A/B/C/D coloridas → drag D→topo e A→depois de B → D B A C → previews
  (imported + TTS real + singleton + dirty imutável) → XSS → Save → reload →
  ordem/narração/fontes → render → sequência de cores do MP4 = D B A C.

Nota: Chrome headless não inicia HTML5 DnD via eventos de mouse sintetizados
por CDP; o E2E despacha `DragEvent` reais no browser, exercitando a cadeia
completa dos handlers (dragstart → drop → splice → render → dirty). O disparo
nativo do `dragstart` no handle foi confirmado pontualmente em browser.

## Fora de escopo (futuro)

Remover cena, duplicar cena, collapse/expand, thumbnails, waveform, timeline,
correção de `audio_source=original`, whitelist de vozes, cache de TTS por hash.
