# Geração de cena narrada via ASM Scene Engine (Fase 9C2)

O AnimatedSlidesMaker invoca o ASM Scene Engine como **processo filho
isolado** para produzir um `AnimatedScenePackage` v2 narrado, que é então
importado pelo **mesmo importer** do upload manual. O app nunca absorve
interna do engine nem muta projeto sem passar pelo pacote validado.

```
UI (painel "Gerar cena animada")
  → POST /api/scene-engine/generate  (multipart: scene_spec, sync_plan?, meta)
  → job LocalJobManager (job_type="scene_generation")
  → local_render/scene_engine.py
       spawn: argv array, shell=False, request por arquivo JSON
       stderr asm-progress → job.params.gen_phase_label
       stdout → resultado asm-scene-generation/1
  → import_scene_package()  (mesma autoridade do upload manual)
  → cena narrada entra no projeto só depois do import
```

## Configuração do runtime

O app não assume checkout de desenvolvimento. Ordem de resolução
(`config/scene_engine.py`):

1. `ASM_SCENE_ENGINE_CMD` — JSON argv array, `{entry}` substituído pelo
   comando (`generate-narrated-scene`, `describe-providers`);
2. `ASM_SCENE_ENGINE_ROOT` — root de instalação; vira
   `<node> <root>/dist/src/cli/{entry}.js` (node de `ASM_NODE_EXE` ou PATH);
3. `scene-engine.json` ao lado do app: `{"command": [...]}` ou
   `{"engine_root": "...", "node": "..."}`.

Sem configuração, o painel exibe "não configurado" e o endpoint retorna
503 — falha fechada, nunca quebra o produto.

## Endpoints

| rota | função |
|---|---|
| `GET /api/scene-engine/status` | configured + providers (disponibilidade, capacidades, rede) |
| `GET /api/scene-engine/voices?provider=&language=` | inventário de vozes via boundary |
| `POST /api/scene-engine/generate` | inicia job de geração (multipart) |
| `POST /api/scene-engine/cancel/<job_id>` | cancela: flag + kill da árvore do filho |
| `POST /api/scene-engine/discard-import` | descarta mídia importada fora de contexto |

Status/progresso usam o endpoint existente `GET /api/slide-video/status/<id>`
(`params.gen_phase_label` carrega a fase amigável).

## UI

- SceneSpec entra como **arquivo** `.json` — a UI nunca edita spec;
- plano de sincronização opcional (arquivo `.json`; sem plano →
  política default do engine: narração manda na duração, sem inventar
  comportamento visual);
- beats com ids determinísticos `beat-NNN` (até 50, 1000 chars cada);
- provider/voz descobertos via boundary; idioma filtra o inventário;
- indicadores: online/offline, "sem chave de API", precisão do timing;
- geração single-flight (cliente + endpoint 409), progresso por fase,
  cancelamento com kill da árvore do processo-filho;
- projeto trocado durante a geração → mídia importada é descartada
  (`discard-import`), nunca aplicada ao projeto errado.

## Segurança

- `shell=False`, argv arrays, executáveis explícitos;
- request via arquivo (nunca argv solto); stdout/stderr limitados;
- erros sanitizados: kind → mensagem pt-BR fixa, sem paths/tracebacks;
- `package_path` do resultado precisa ser exatamente o `output_dir`
  do workspace do job;
- import exclusivamente via `import_scene_package` (validação de pacote
  intacta — sem bypass, sem duplicação de semântica);
- cancelamento mata só o processo-filho registrado (`_ACTIVE_PROCS`),
  `taskkill /T` no Windows — nada de kill amplo;
- workspace do job (`TEMP_DIR/scene_gen/<uuid>`) removido no `finally`;
  mídia final já é project-owned em `uploads/scene_packages/<id>`.

## Distribuição empacotada (estado em 9C2)

O build PyInstaller embute ffmpeg/ffprobe, assets Kokoro e as libs
Python de TTS, mas **não** embute Node.js nem o payload `dist/` do
engine — e `sys.executable` congelado não executa a bridge Python.
Portanto, em instalação empacotada o recurso fica "não configurado"
até haver payload do engine + runtime Node + Python para a bridge.
Distribuição empacotada do Scene Engine é trabalho futuro; a UI degrada
sem quebrar o fluxo existente.
