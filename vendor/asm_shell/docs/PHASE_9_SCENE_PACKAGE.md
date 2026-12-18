# Fase 9 — AnimatedScenePackage v1

Importer neutro e seguro de pacotes de cenas animadas, decidido no gate
arquitetural 9A (`PHASE_9A_GATE.md`).

## Decisão arquitetural

```
produtor externo (ex.: Mira, qualquer renderizador)
    └─ AnimatedScenePackage v1 (diretório: manifest.json + scenes/*.mp4)
         └─ slide_import.scene_package
              validate → probe → copy → ImportedScene[]
                   └─ camadas superiores → ProjectScene (.asmproj v4)
```

O importer é **agnóstico de produtor**: `producer` é metadata informativa
e nunca seleciona código, plugin ou comando. O fallback oficial continua
sendo o import direto de MP4 (`POST /api/slide-video/import`).

## Licensing boundary

Mira é uma ferramenta **externa e opcional**. Esta implementação:

- não incorpora, redistribui ou executa código Mira;
- não importa módulos Mira nem copia skills;
- não depende de Node, Puppeteer, Chromium ou screen-recorder;
- não executa HTML/JS/SVG — apenas lê `manifest.json` e copia MP4s.

`AnimatedScenePackage` é um formato neutro; qualquer produtor capaz de
gerar MP4s válidos pode emiti-lo. Bundling/distribution of Mira is
outside this integration and requires separate licensing rights
appropriate to the intended use.

## Formato v1

```
package-root/
    manifest.json      # obrigatório, UTF-8, ≤ 1 MiB
    scenes/
        scene-001.mp4  # únicos arquivos considerados
        scene-002.mp4
```

```json
{
  "format": "AnimatedScenePackage",
  "version": 1,
  "producer": "opcional, informativo (1–128 chars)",
  "scenes": [
    {"id": "scene-001", "video": "scenes/scene-001.mp4", "title": "opcional"}
  ]
}
```

Regras:

- **strict keys**: top-level `{format, version, producer, scenes}` e por
  cena `{id, video, title}`; chave desconhecida é rejeitada (sem feature
  smuggling — extensões exigem version bump);
- `format` exato e case-sensitive; `version` inteiro real, somente `1`;
- `scenes`: lista não vazia, máximo `MAX_SCENES` (50, reutilizado do
  projeto);
- `id`: 1–64 chars `[A-Za-z0-9_.-]`, único, efêmero (não vira
  ProjectScene.id nem é persistido no `.asmproj`);
- `video`: path POSIX relativo sob `scenes/`, extensão `.mp4`, único no
  package; rejeita `..`, `\`, drive/UNC/`file:`, absolutos;
- `title`: opcional, ≤200 chars, metadata de import apenas;
- ordem = ordem do array `scenes` (não ordena por filename);
- arquivos extras (HTML/JS/exe/MP4s não referenciados) são ignorados —
  nunca abertos, copiados ou executados.

## Segurança

- **manifest dentro da trust boundary**: `manifest.json` deve ser arquivo
  físico na raiz — symlink/reparse é rejeitado (`islink`) e o `realpath`
  precisa permanecer dentro do package root;
- **bounded read**: leitura limitada a `MAX_MANIFEST_BYTES + 1` bytes —
  a autoridade é `len(raw)`, não o stat prévio (sem janela TOCTOU de
  tamanho);
- **single snapshot**: cada operação lê o manifest exatamente uma vez —
  metadata e scenes derivam do mesmo snapshot;
- erros de filesystem (stat/open/read) são normalizados para
  `ScenePackageValidationError`/`ScenePackageSecurityError`;
- path textual validado antes de tocar o filesystem;
- resolução via `realpath` + `is_path_inside` (commonpath) — rejeita
  traversal e symlink/junction escape;
- `probe_media` no source **e** na cópia, mais revalidação de
  containment imediatamente antes de cada `copy2` (defesa TOCTOU);
- cópia para staging `.tmp-<uuid>/` + `os.replace` atômico para
  `<uuid>/`; falha limpa o staging e nada permanece no destino;
- nomes de destino gerados (`<uuid>.mp4`); nenhum campo do package
  controla o destino;
- apenas diretórios: `.zip` é rejeitado explicitamente;
- sem subprocess, browser, rede ou eval/exec no importer.

## API

```python
from slide_import.scene_package import (
    inspect_scene_package,   # read-only: valida + probe, retorna inspection
    import_scene_package,    # validate → staging → copy → reprobe → commit
)

result = import_scene_package(package_root, destination_root)
# result.scenes: list[ImportedScene] — descritores neutros
```

`ImportedScene` carrega `imported_video_path` (cópia), `duration_sec`,
`width`, `height`, `has_audio` (via probe, nunca do manifest), `title`,
`source_id`, `original_name`. O `scene.id` do package **não** vira
`ProjectScene.id` — a camada HTTP gera UUIDs novos.

## Erros

`ScenePackageError` base; `ScenePackageValidationError` (schema),
`ScenePackageVersionError` (versão inválida/futura),
`ScenePackageSecurityError` (traversal/symlink),
`ScenePackageMediaError` (arquivo ausente/vazio/corrompido/sem vídeo).

## Endpoint e UI (9C)

`POST /api/slide-video/import-scene-package` (`@login_required`):

- multipart: `manifest` (sempre salvo como `manifest.json` — o filename
  multipart é ignorado), `video_count` (1–`MAX_SCENES`), e pares
  `video_N`/`video_path_N` com o path POSIX relativo do package;
- o cliente **nunca** informa um path local — o backend reconstrói o
  package em `TEMP_DIR/scene_package_uploads/<uuid>/` (paths validados:
  POSIX, `scenes/`, `.mp4`, sem `\`/NUL/`:`/absoluto/`..`, colisão
  case-insensitive via `normcase`) e o remove em `finally`;
- limites de transporte: `MAX_SCENE_PACKAGE_VIDEO_BYTES` = 512 MiB por
  MP4, `MAX_SCENE_PACKAGE_TOTAL_VIDEO_BYTES` = 2 GiB total — ambos
  aplicados DENTRO do loop de chunks (nenhum byte além do limite é
  escrito, mesmo sem Content-Length confiável), manifest bounded a
  `MAX_MANIFEST_BYTES + 1`, Content-Length é apenas fast-reject —
  os contadores reais são a autoridade; exceder → 413 + cleanup;
- respostas de erro são sanitizadas: `ScenePackageMediaError` (pode
  encapsular path absoluto via probe) vira mensagem genérica; erros
  declarativos do manifest seguem legíveis; path absoluto residual →
  genérico; detalhe completo vai ao log local;
- staging reconstruído passa por `import_scene_package()` (autoridade
  única de schema/mídia — sem dupla validação);
- MP4s importados aterrissam em `UPLOADS_DIR/scene_packages/<uuid>/`;
- resposta: cenas com `id` = UUID novo do ASM (nunca `source_id` do
  package), `order` da ordem do manifest, `original_name` = basename;
  `producer` vai só no top-level para UX — nada disso persiste no
  `.asmproj`;
- erros: `ScenePackage*` → 400; limites → 413; inesperado → 500 sem
  stacktrace; falha pós-import limpa o `import_dir` órfão.

UI (`videos_de_slides.html`): botão "Importar pacote de cenas" + input
`webkitdirectory` oculto. O JS faz parse do manifest apenas para
selecionar os MP4s a enviar (backend é a autoridade), remove o primeiro
segmento do `webkitRelativePath` (raiz única obrigatória), aplica
`guardDirty`, substitui as cenas (mesmo comportamento do import MP4),
aplica os defaults visuais v4 e marca dirty. Status usa `textContent` —
`producer`/`title` jamais via `innerHTML`. O import é single-flight:
`packageImporting` trava antes de qualquer `await` e o input fica
disabled até o `finally`.

## Limitações (v1)

- somente diretório; ZIP deferido (exigiria zip-slip protection);
- sem execução de Mira pelo ASM — o producer renderiza externamente;
- sem persistência: metadata do package é efêmera; `.asmproj` segue v4,
  placeholders `mira`/`source_document`/etc. permanecem `null`/`[]`;
- import síncrono na request HTTP (ffprobe por cena) — ~4–18s para
  3–10 cenas; async import é candidato futuro se a UX exigir;
- imports órfãos em `UPLOADS_DIR/scene_packages` podem restar se o
  usuário fechar sem salvar — equivalente ao comportamento de uploads
  existente; sem garbage collector nesta versão;
- sem live-link/watch/re-import automático.

## Testes

`tests/test_phase9_scene_package.py` — 67 testes: pacotes válidos,
format/version strict, manifest (ausente/JSON/UTF-8/tamanho), schema de
cena, traversal textual, symlink escape, validação de mídia, extra
files perigosos ignorados, integridade de cópia, atomicidade, defesa
TOCTOU, neutralidade de produtor, audit AST sem execução, performance
(3 cenas ≈6.5s / 10 cenas ≈18s dominados por ffprobe) e compatibilidade
ASM (imported scene → render_scene/render_project com transição e
legenda).

`tests/test_phase9_scene_package_endpoint.py` — 33 testes: multipart
válido, IDs UUID novos, ordem do manifest, producer neutro, traversal no
transporte, filename multipart ignorado, paths duplicados/case-collision,
count estrito (incl. dígitos unicode), campos ausentes, limites de
manifest/per-file/total (413) — total enforcement dentro do loop de
chunks — zero byte, MP4 corrompido, version futura, chaves extras,
fields extras ignorados, sanitização de erro (sem path absoluto),
staging/final-dir cleanup, estrutura da UI e single-flight.
