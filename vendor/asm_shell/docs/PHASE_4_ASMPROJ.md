# Fase 4 — Formato de Projeto `.asmproj`

Formato nativo de projeto do AnimatedSlidesMaker: um manifesto JSON UTF-8 que
descreve um vídeo de slides (configurações + cenas) com **referências externas**
a vídeos e áudios — nenhum binário é embutido.

## 1. Estrutura do arquivo

Extensão: `.asmproj` — JSON UTF-8.

```json
{
  "format": "AnimatedSlidesMakerProject",
  "version": 1,
  "project": {
    "id": "55e8…",
    "name": "Operação K-129",
    "created_at": "2025-…",
    "updated_at": "2025-…"
  },
  "settings": {
    "width": 1920, "height": 1080, "fps": 30,
    "video_fit_mode": "contain",
    "silence_before_sec": 0.3, "silence_after_sec": 0.7,
    "transition_type": "cut",
    "normalize_narration": true,
    "trim_trailing_silence": true,
    "trailing_silence_keep_sec": 0.35,
    "trailing_silence_threshold_db": -45.0,
    "bg_music": "none", "bg_music_volume": 0.15
  },
  "scenes": [
    {
      "id": "…", "order": 1,
      "video": {"path": "assets/cena1.mp4", "path_type": "relative", "filename": "cena1.mp4"},
      "playback_mode": "loop",
      "audio_source": "tts",
      "narration_text": "Texto…",
      "narration_voice": "pt-BR-FranciscaNeural",
      "audio": {"path": "…", "path_type": "absolute", "filename": "…"} | null
    }
  ],
  "source_document": null,
  "ai": null,
  "storyboard": null,
  "generated_assets": [],
  "mira": null
}
```

`audio_source`: `tts | imported | original | silent`. `silence_before/after`
são globais (`settings`) — o modelo de render atual não os mantém por cena.

Os blocos `source_document`, `ai`, `storyboard`, `generated_assets`, `mira`
são **placeholders reservados**: devem permanecer `null`/`[]`. Um `.asmproj`
com conteúdo nesses blocos é **rejeitado** pelo validador — versões futuras
os definirão.

## 2. Versionamento

`CURRENT_PROJECT_VERSION = 1` (`slide_project/serializer.py`).

- `serialize_project(project)` → dict
- `project_to_json` / `project_from_json`
- `validate_project(dict)` → projeto normalizado (aplica defaults, checa tipos)
- `migrate_project(dict)` — registry de migrações; aceita v1; versão futura ou
  inválida → `ProjectMigrationError` claro.

Abertura rejeita: JSON inválido, não-objeto, `format` errado, `version`
desconhecida, `playback_mode`/`path_type`/`audio_source` fora dos enums,
`project.id` malicioso.

## 3. Caminhos

Cada referência de asset:

```json
{"path": "assets/cena1.mp4", "path_type": "relative", "filename": "cena1.mp4"}
```

- **relative** — resolvido via `safe_join(project_dir, path)`; traversal
  (`../`, absoluto disfarçado) é rejeitado na validação e na resolução.
- **absolute** — tratado como entrada não confiável: extensão validada,
  normalizado via realpath; fora das raízes permitidas é carregado mas
  sinalizado como `external` (não abre automaticamente para uso genérico).

`make_ref()` prefere `relative` quando o arquivo está dentro do diretório do
projeto; caso contrário `absolute`.

## 4. Arquivos ausentes

A abertura **nunca falha** por asset ausente. `resolve_assets()` marca por
cena: `video_missing`, `audio_missing`, `expected_video_path`,
`expected_audio_path` — estado calculado, **não persistido** no `.asmproj`.

### Relink

`POST /api/slide-project/relink` aceita upload do arquivo substituto
(extensão validada, gravado em `UPLOADS_DIR`) ou path sob raízes permitidas.
Atualiza somente a cena indicada, limpa o flag de ausente e devolve o projeto
normalizado. O frontend marca o projeto como sujo.

## 5. Salvamento atômico e backup

`save_project_atomic()` (`slide_project/io.py`):

1. serializa → 2. valida → 3. escreve `*.tmp` no mesmo diretório →
4. `flush` + `os.fsync` → 5. se o destino existe, `copy2` para
`*.asmproj.bak` (um único backup) → 6. `os.replace(tmp, target)`.

O `.tmp` é removido em qualquer falha; o arquivo original só é substituído
pela operação atômica final.

## 6. Projetos gerenciados

```
USER_DATA_DIR/projects/<project_id>/
    <nome>.asmproj
    assets/          # criado junto; cópia de assets NÃO é automática nesta fase
```

Save/Save-As recebem **nome**, nunca caminho absoluto — o backend decide o
destino. Nomes com `..`, separadores, drive/UNC, NUL ou controles são
rejeitados (400), não apenas sanitizados. `project_id` aceita apenas
`[A-Za-z0-9_-]{8,64}`.

Exportar é separado: `GET /api/slide-project/export/<project_id>` devolve o
manifesto como download HTTP — sem escrita em path arbitrário.

> **Consolidação futura:** a estrutura `assets/` permite uma fase posterior
> "Consolidar projeto" que copie os assets externos para dentro do projeto,
> tornando-o transportável. Não implementado nesta fase.

## 7. Arquitetura

- **Stateless**: não há singleton de sessão. O browser mantém o objeto do
  projeto; cada operação envia o projeto completo, o backend valida e devolve
  o projeto normalizado. `project_id` identifica o projeto quando necessário
  (save, export, render).
- **Dirty state** é do frontend: edit → `*`, save/open/new → limpo.
  `beforeunload` + diálogo Salvar/Descartar/Cancelar em Novo/Abrir.

### Endpoints

| Endpoint | Uso |
|---|---|
| `POST /api/slide-project/new` | cria projeto vazio |
| `POST /api/slide-project/save` | salva em `PROJECTS_DIR/<id>/` |
| `POST /api/slide-project/save-as` | salva sob novo id/nome |
| `POST /api/slide-project/open` | `{project_id}` ou upload `.asmproj` |
| `POST /api/slide-project/relink` | substitui asset ausente |
| `GET  /api/slide-project/list` | projetos gerenciados |
| `GET  /api/slide-project/export/<id>` | download do manifesto |

Render: `POST /api/slide-video/render` aceita `project_id` opcional; com ele,
refs relativas são resolvidas contra `PROJECTS_DIR/<id>/` por cena — sem
estado global.

## 8. Segurança

`.asmproj` é entrada não confiável: extensão, tamanho (≤5 MB), JSON, schema,
tipos, enums e ids são validados antes de qualquer uso. Todo o tratamento de
paths reutiliza `utils/path_security.py`. Nenhum conteúdo do projeto é
executado.

## 9. Testes

`tests/test_phase4_project.py` — 52 testes:

- serialização/preservação (playback, narração, settings, ordem, Unicode);
- validação (format, version, enums, JSON inválido, placeholders);
- paths (relativo/absoluto/traversal/cross-project/ausente);
- I/O (save, overwrite, `.bak`, atomicidade, falha preserva original);
- endpoints (new/save/save-as/open/export/list/relink, ids e nomes hostis);
- isolamento (projetos A/B independentes, opens sequenciais);
- E2E real: criar → 2 MP4 (loop + freeze_last) → salvar → abrir → render →
  mover asset → missing → relink → render.

## 10. Correção relacionada

O E2E expôs um bug da Fase 3: `freeze_duration` em notação científica
(`2.1e-05`) quebrava o filtro `tpad` do ffmpeg quando vídeo e áudio tinham
duração quase idêntica. Durações agora são formatadas em ponto fixo
(`%.6f`) em `slide_render/scene_renderer.py`.

## 11. Rollback

Branch: `feature/phase4-project-format`. Baseline em `main@2e54d2c`.
Para reverter: `git checkout main` — nenhum dado de produção é migrado;
projetos `.asmproj` já salvos permanecem em `USER_DATA_DIR/projects/` e são
ignorados por versões anteriores.

## 12. Limitações

- Assets não são copiados para `assets/` automaticamente (consolidação futura).
- `.asmproj` externo via upload terá refs relativas marcadas como ausentes —
  comportamento esperado; use relink.
- Um único `.bak`; sem histórico de versões.
- Sem autosave, sem múltiplos manifestos por diretório de projeto.
- `silence_before/after` permanecem globais até o modelo suportar por cena.

## 13. Formato v5 — narração por cena (Fase 9B1)

`CURRENT_PROJECT_VERSION = 5`. A única adição do v5 é a chave **opcional**
`narration` por cena — persistência formal dos contratos
`ASMNarrationTiming`/`ASMNarrationAudioAttachment` importados de um
AnimatedScenePackage v2 (Fase 9A).

Motivo do bump: o validador reconstrói a cena com whitelist de chaves —
`narration` num manifesto rotulado v4 seria descartado silenciosamente por
builds antigos (perda silenciosa de dados). Migração v4→v5 é identidade +
anti-smuggling (`narration` embutido em manifesto v4 é removido).

```json
"narration": {
  "scene_id": "<identidade de narração do pacote>",
  "lead_in_ms": 0,
  "tail_hold_ms": 499,
  "timing": { /* ASMNarrationTiming v1 — doc completo */ },
  "attachment": { /* ASMNarrationAudioAttachment v1 — doc completo */ }
}
```

Regras:

- ausente → cena sem narração (forma idêntica ao v4);
- exige `audio_source = "imported"` e ref `audio` presente — narração nunca
  existe sem o áudio ao qual se refere;
- `scene_id` deve ser igual a `timing.scene_id` = `attachment.scene_id`
  (identidade de narração do pacote, distinta do `id` interno da cena);
- `attachment.narration_sha256` deve igualar o SHA-256 canônico do `timing`
  persistido — verificado em todo load;
- `attachment.audio_sha256` é verificado contra os bytes do áudio no
  bind/save quando o arquivo existe; no load normal a ausência gera
  `audio_missing` (bloco preservado) — verificação completa de bytes fica
  para import/save/gate de render;
- o bloco não contém paths — a associação ao áudio é pela ref `audio` da
  cena + `audio_sha256`;
- `lead_in_ms`/`tail_hold_ms` são facts do manifesto do pacote, propagados
  ao projeto via `narration-index.json` (gravado no diretório gerenciado
  do import) e pelo descritor do endpoint — nunca inventados;
- nada é provider-específico: `timing.source`/`language` são metadados
  neutros preservados; nenhuma lógica depende do gerador do áudio;
- ms permanecem inteiros em todo o pipeline (sem conversão para segundos).

Origens do bloco no save (`project_from_client`): (1) forma embedded
(enviada pelo cliente, validada chave a chave); (2) descritor do import
(paths confinados em `USER_DATA_DIR` + SHAs conferidos com os docs);
(3) derivação por sidecars `<stem>.timing.json`/`.attachment.json` +
`narration-index.json` — apenas para áudios com o marcador `.audio.` do
import de pacote; áudio comum nunca deriva narração.
