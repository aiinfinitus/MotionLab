# WhiteboardMaker Desktop — Progress & Technical Summary

**Data de início:** 07/04/2026  
**Versão do app:** 1.0.0  
**Status geral:** ✅ Passo 2 concluído — validação end-to-end completa

---

## Atualizacao 06/05/2026 - v1.1.1

- Kokoro ONNX integrado como backend TTS local separado do Edge TTS.
- Vozes Kokoro usam prefixo `kokoro:`; o caminho Edge TTS nao importa nem depende do Kokoro.
- Vozes adicionadas na interface: PT-BR, Ingles US/UK, Espanhol e Italiano.
- Voz `pm_santa` renomeada na interface para `Papai Noel - PT-BR Masculina`.
- Launcher agora detecta porta ocupada e usa porta local alternativa, corrigindo o erro `[WinError 10013]` quando `127.0.0.1:7860` esta ocupada.
- Build PyInstaller atualizado para empacotar ONNX Runtime, SoundFile, phonemizer, espeak-ng e dados `language_tags`.
- Modelos Kokoro ficam em `assets/kokoro` apenas para build local e sao ignorados pelo git:
  - `kokoro-v1.0.fp16.onnx`
  - `voices-v1.0.bin`
- Validado em dev e no executavel empacotado: `/preview_audio` com `kokoro:pf_dora` retornou HTTP 200.
- Instalador gerado: `InnoSetup_Output/WhiteboardMaker_Setup_FINAL_V111.exe` (~351 MB).

---

## Projetos Criados

| Projeto | Caminho | Status |
|---|---|---|
| `whiteboardmaker-desktop` | `GitHub/whiteboardmaker-desktop/` | ✅ Funcional (base) |
| `whiteboardmaker-license-server` | `GitHub/whiteboardmaker-license-server/` | ✅ Funcional e testado |

O projeto original `whiteboardpro-desktop` **não foi alterado**.

---

## Estrutura: whiteboardmaker-desktop

```
whiteboardmaker-desktop/
├── app_desktop.py              ← Flask local (ponto de entrada do servidor)
├── run.py                      ← Launcher: sobe Flask + abre navegador automaticamente
├── requirements.txt
├── .env.example
├── .gitignore
│
├── config/
│   └── settings.py             ← Config central (URLs, portas, paths, constantes)
│
├── engine/                     ← Cópia EXATA da engine do projeto original
│   ├── __init__.py
│   ├── render.py               ← SketchRenderer (geração de frames)
│   ├── vectorize.py            ← TraceEngine (raster → paths)
│   ├── path_sampler.py         ← PathSampler (equidistância de pontos)
│   ├── hand.py                 ← HandAsset (overlay da mão)
│   ├── audio.py                ← TTS via edge-tts
│   └── settings.py             ← Enums de qualidade, mão, cor
│
├── local_render/
│   ├── pipeline.py             ← generate_sketch_video() — render 100% local
│   ├── job_queue.py            ← LocalJobManager (substitui Redis + Celery)
│   └── processor.py            ← Conecta LocalJobManager ao pipeline
│
├── auth_client/
│   └── client.py               ← login() / register() → chama license-server
│
├── license_client/
│   └── client.py               ← activate() / validate() / check_license_status()
│                                  Persistência criptografada local (Fernet)
│                                  Modo offline com grace period de 7 dias
│
├── update_client/
│   └── client.py               ← check_for_update() → consulta license-server
│
├── utils/
│   └── machine_id.py           ← get_machine_id() — SHA-256(hostname+OS+user+UUID)
│
├── templates/
│   ├── login_desktop.html      ← Login + fluxo de ativação de licença
│   ├── dashboard_desktop.html  ← Dashboard com upload, lote, polling, download
│   └── meus_videos_desktop.html
│
├── static/
│   ├── audio/                  ← Trilhas de fundo (corporate, upbeat, inspiring)
│   └── temp/                   ← Previews de áudio temporários
│
├── assets/
│   └── hands/                  ← Assets de mão copiados do projeto original
│       ├── drawing-hand.png
│       ├── hand-mask.png
│       ├── drawing-hand-caneta.png
│       └── hand-mask-caneta.png
│
└── build/
    └── whiteboardmaker-desktop.spec  ← PyInstaller spec (onefolder, pronto para build)
```

---

## Estrutura: whiteboardmaker-license-server

```
whiteboardmaker-license-server/
├── app.py                      ← FastAPI (ponto de entrada)
├── database.py                 ← SQLAlchemy + SQLite
├── models.py                   ← User, License, Activation, AppVersion
├── seed.py                     ← Dados de teste (usuário + licença + versão)
├── requirements.txt
├── .env.example
├── .gitignore
│
├── routes/
│   ├── auth.py                 ← POST /auth/register, POST /auth/login
│   ├── license.py              ← POST /license/activate, /validate, /deactivate-device, GET /me
│   ├── updates.py              ← GET /updates/check?version=X
│   └── admin.py                ← GET /admin/licenses, POST /admin/create-license, /block, /unblock, /create-version
│
└── services/
    ├── auth_service.py         ← bcrypt + JWT (python-jose)
    ├── license_service.py      ← Ativação, validação, limite de devices
    └── update_service.py       ← Checagem de versão com controle de updates_until
```

---

## O que está FUNCIONAL de verdade

### license-server ✅ Testado e validado
| Endpoint | Status |
|---|---|
| `GET /health` | ✅ OK |
| `POST /auth/register` | ✅ OK |
| `POST /auth/login` | ✅ OK — JWT retornado |
| `POST /license/activate` | ✅ OK — dispositivo ativado e persistido no DB |
| `POST /license/validate` | ✅ OK — valida machine_id + licença |
| `GET /license/me` | ✅ OK — retorna licenças e devices ativos |
| `GET /updates/check` | ✅ OK — retorna has_update, latest_version |
| `POST /admin/create-license` | ✅ OK |
| `POST /admin/block-license` | ✅ OK |

### app-desktop ✅ Importação e lógica testadas
| Componente | Status |
|---|---|
| `config/settings.py` | ✅ — BASE_DIR, portas, paths |
| `utils/machine_id.py` | ✅ — hash SHA-256 estável gerado |
| `auth_client/client.py` | ✅ — login integrado com servidor real |
| `license_client/client.py` | ✅ — ativação + validação + persistência local criptografada |
| `local_render/job_queue.py` | ✅ — LocalJobManager importado sem erros |
| `app_desktop.py` | ✅ — Flask importado, rotas registradas |
| `run.py` | ✅ — Launcher importado sem erros |

---

## O que ainda é base/preparação (não testado end-to-end)

| Item | Motivo |
|---|---|
| `local_render/pipeline.py` | Depende de `opencv`, `av`, `edge-tts` — não instalados no venv ainda |
| `local_render/processor.py` | Depende do pipeline acima |
| Geração de vídeo completa | Requer ffmpeg instalado na máquina |
| Templates do dashboard | Funcionais como HTML, mas sem teste de render completo |
| PyInstaller build | `.spec` criado, mas build não foi executado |
| Modo offline grace period | Lógica implementada, não testada sem internet |

---

## Fluxo de autenticação implementado

```
1. Usuário abre app → run.py sobe Flask + abre localhost:7860 no navegador
2. Redireciona para /login
3. Usuário insere e-mail + senha → POST /auth/login no license-server
4. Se sucesso + já tem licença local válida → entra direto no dashboard
5. Se primeiro acesso → pede chave de licença (WBM-XXXX-XXXX-XXXX)
6. POST /license/activate → license-server valida + registra machine_id
7. Token salvo localmente em AppData/WhiteboardMaker/.license (Fernet criptografado)
8. A cada abertura: tenta validar online → se offline, aceita por até 7 dias
```

---

## Como executar (desenvolvimento)

### License Server
```powershell
cd whiteboardmaker-license-server
venv\Scripts\activate
python seed.py          # cria usuário/licença de teste
python app.py           # ou: uvicorn app:app --reload
# Acesse: http://localhost:8000/docs
```

**Usuário de teste:** `teste@whiteboardmaker.com` / `senha123`  
**Licença de teste:** gerada pelo seed (veja saída do `python seed.py`)

### App Desktop
```powershell
cd whiteboardmaker-desktop
venv\Scripts\activate
pip install -r requirements.txt   # instala opencv, av, etc.
python run.py                      # sobe app + abre navegador
```

---

## Dependências que precisam estar no sistema (não-Python)

| Dependência | Uso | Como instalar |
|---|---|---|
| `ffmpeg` | Muxar áudio+vídeo, merge, trilha de fundo | https://ffmpeg.org/download.html — adicionar ao PATH |

---

## Próximos passos sugeridos

1. **Instalar dependências pesadas do desktop** (`opencv`, `av`, `moviepy`) e testar geração de vídeo end-to-end
2. **Testar dashboard completo** — upload de imagem → job → polling → download
3. **Testar modo offline** — desligar o license-server e verificar grace period
4. **Build PyInstaller** — executar o `.spec` e testar o executável gerado
5. **Deploy do license-server** — Railway, Render ou VPS leve
6. **Ajustar `HAND_OPTIONS`** no `app_desktop.py` para expor as variantes de mão disponíveis

---

## Decisões técnicas tomadas

| Decisão | Justificativa |
|---|---|
| Flask (não FastAPI) no desktop | Mantém familiaridade com o projeto original; mais simples para empacotamento |
| FastAPI no license-server | Docs automáticos, validação Pydantic, mais moderno para API |
| SQLite no license-server | Zero configuração para começar; migra para PostgreSQL com uma linha |
| `queue.Queue` + threading | Elimina Redis/Celery completamente — sem infraestrutura extra |
| Fernet para token local | Criptografia simétrica com chave derivada do machine_id — simples e funcional |
| `waitress` como WSGI | Windows-friendly, sem dependência de gunicorn (Linux-only) |
| PyInstaller onefolder | Mais fácil de depurar que onefile; atualizações parciais possíveis |

---

## Arquivos do projeto original NÃO alterados

- `whiteboardpro-desktop/app.py`
- `whiteboardpro-desktop/worker.py`
- `whiteboardpro-desktop/app_licensed.py`
- `whiteboardpro-desktop/engine/` (todos)
- Qualquer outro arquivo do projeto original

---

## Passo 2 — Resultados da Validação End-to-End (07/04/2026)

### Bug encontrado e corrigido

| Bug | Causa raiz | Correção aplicada |
|---|---|---|
| `ModuleNotFoundError: audioop` | `pydub` usa `audioop` removido do stdlib no Python 3.13+ | Substituído por `av` (PyAV) em `engine/audio.py` para leitura de duração |
| `_normalize_audio` dependia de `pydub` | Mesmo problema acima | Substituído por `subprocess + ffmpeg` direto em `app_desktop.py` |

**Arquivos alterados:**
- `engine/audio.py` — `get_audio_duration()` reescrita com `av.open()`
- `app_desktop.py` — `_normalize_audio()` reescrita com `ffmpeg` via `subprocess`
- `requirements.txt` — `pydub` removido com nota explicativa

---

### Testes de pipeline isolado (test_pipeline.py)

| Teste | Resultado | Detalhe |
|---|---|---|
| Render único sem TTS | ✅ PASSOU | 191 KB, 1.4s |
| Render único com TTS | ✅ PASSOU | 262 KB, 4.3s |
| Batch 3 jobs em sequência | ✅ PASSOU | 3/3 concluídos, ~2s cada |
| Merge local (3 vídeos) | ✅ PASSOU | 441 KB, 0.6s via ffmpeg |
| Erro controlado (imagem inválida) | ✅ PASSOU | Job marcado como `failed`, erro capturado |
| Modo offline (grace period) | ✅ PASSOU | Validação local usada dentro dos 7 dias |

---

### Testes HTTP end-to-end (test_http_flow.py)

| Endpoint | Resultado | Detalhe |
|---|---|---|
| `GET /` → `/login` | ✅ | Redirecionamento correto |
| `POST /login` (com licença local) | ✅ | Vai direto para dashboard |
| `POST /login` (primeiro acesso + licença) | ✅ | Ativa dispositivo e persiste sessão |
| `GET /dashboard` | ✅ | HTML renderizado corretamente |
| `GET /check_license` | ✅ | `authorized=True` |
| `GET /check_update` | ✅ | `has_update=False`, versão retornada |
| `POST /upload` (sem TTS) | ✅ | Job criado, concluído em 2s, 191 KB |
| `GET /status/<job_id>` polling | ✅ | Progressão 25% → 100% |
| `GET /download/<job_id>` | ✅ | 191 KB MP4 servido corretamente |
| `GET /queue_stats` | ✅ | Stats corretas retornadas |
| `POST /upload` (com TTS) | ✅ | Concluído em 4s com áudio |
| `POST /upload_batch` (2 imagens) | ✅ | 2/2 jobs concluídos em ~6s |
| `POST /merge_batch` | ✅ | Merge disparado com sucesso |
| `POST /download_zip` | ✅ | ZIP com 680 KB retornado |

**Total: 13/13 endpoints funcionando corretamente.**

---

### Tempos de processamento observados (máquina de teste)

| Operação | Tempo |
|---|---|
| Render sem TTS (4s sketch) | ~1.4s |
| Render com TTS (5s sketch) | ~4.3s |
| Merge de 3 vídeos | ~0.6s |
| Batch de 3 jobs (sequencial) | ~12s total |
| Batch de 2 jobs via HTTP | ~6s total |

---

### Estado atual do produto

**Funciona de ponta a ponta:**
- Login com e-mail/senha via license-server
- Ativação e validação de licença por máquina
- Token criptografado persistido em AppData
- Modo offline com grace period de 7 dias
- Upload de imagem → render → TTS → vídeo local
- Batch de múltiplas imagens com textos independentes
- Merge local de vídeos com ffmpeg
- Download individual e ZIP
- Polling de status em tempo real
- Tratamento correto de erros (job falhado isolado, outros continuam)

**Ainda pendente (após Passo 2):**
- Teste visual completo no browser (dashboard interativo)
- Upload de áudio customizado (rota ok, não testada com arquivo real)
- Trilha de fundo (assets copiados, não testado no ciclo HTTP)
- Empacotamento PyInstaller
- Deploy do license-server em produção

---

## Passo 3 — Validação Visual Real (07/04/2026)

### Bugs encontrados e corrigidos

| Bug | Causa raiz | Arquivo | Correção |
|---|---|---|---|
| `asyncio.run()` travava dentro de thread do job worker | `asyncio.run()` não é thread-safe quando já existe um loop no contexto | `local_render/pipeline.py` | `asyncio.new_event_loop()` + `loop.run_until_complete()` + `loop.close()` |
| `asyncio.run()` no `preview_audio` | Mesmo problema — waitress usa threads | `app_desktop.py` | Mesmo padrão: loop explícito |
| `merge_batch` acessava `job_manager._jobs` diretamente | Acesso interno frágil; job era reprocessado pelo worker via `enqueue("__merge__", ...)` | `app_desktop.py` | Novo método `register_completed()` no `LocalJobManager` |
| Vídeo merged retornava 404 no download | Worker reprocessava o job fake de merge (tentava vetorizar `"__merge__"`), sobrescrevendo status para `failed` | `app_desktop.py` + `local_render/job_queue.py` | `register_completed()` insere direto em `_jobs` sem passar pela fila |
| Placeholder "Nenhum vídeo" nunca era removido | `renderJobCard()` buscava `.placeholder` (classe) mas o elemento não tinha essa classe | `templates/dashboard_desktop.html` | Placeholder recebeu `id="jobs-placeholder"`, remoção por `getElementById` |
| `mergeBatch()` JS enviava jobs ainda em processamento | Usava `activeJobIds` sem filtrar por status | `templates/dashboard_desktop.html` | Adicionado `jobStatusCache`; merge filtra apenas `status === 'completed'` |
| Trilha de fundo falhava silenciosamente em vídeos sem áudio | `amix` no ffmpeg exige 2 streams de áudio; vídeo sem TTS não tem stream | `local_render/pipeline.py` | `_video_has_audio()` detecta presença de áudio; comanda ffmpeg diferente para cada caso |

---

### Testes do fluxo visual completo (test_visual_flow.py) — 46/46 ✅

| Bloco | Testes | Resultado |
|---|---|---|
| 1 — Login e Licença | Login → licença ativa → dashboard | ✅ |
| 2 — Dashboard e endpoints | `/dashboard`, `/check_license`, `/check_update`, `/queue_stats` | ✅ 4/4 |
| 3 — Upload único sem narração | Upload → poll → download (191 KB, 2s) | ✅ |
| 4 — Upload com TTS | Upload + TTS → poll → download (245 KB, 4s) | ✅ |
| 5 — Trilha de fundo sem narração | Upload + `corporate.mp3` → vídeo com trilha (334 KB) | ✅ |
| 6 — TTS + trilha simultâneos | Upload + TTS + `inspiring.mp3` → mixagem correta (184 KB) | ✅ |
| 7 — Áudio customizado | Upload + MP3 externo como narração → vídeo com áudio (3 MB, 20s) | ✅ |
| 8 — Preview áudio TTS | `/preview_audio` → URL de MP3 acessível (14 KB) | ✅ |
| 9 — Batch (3 imagens) | 3 jobs em paralelo → 3/3 completed em ~6s | ✅ |
| 10 — Merge dos batch | Merge 3 vídeos → download do merged (246 KB) | ✅ |
| 11 — Download ZIP | 5 vídeos → ZIP de 742 KB | ✅ |
| 12 — Tratamento de erros | `.exe` → 400, job inexistente → 404, status inexistente → 404 | ✅ 3/3 |
| 13 — Meus Vídeos | Página `/meus_videos` carregada com lista | ✅ |

---

### Melhorias visuais aplicadas no dashboard

- **Botões de fonte de áudio** (TTS / Upload / Sem áudio) agora têm estado visual ativo destacado
- **Botão "Ouvir Prévia"** integrado diretamente na seção de narração com player de áudio inline
- **Área de upload de áudio customizado** com label descritivo e accept correto
- **Placeholder "Nenhum vídeo"** agora é removido corretamente ao receber o primeiro job
- **`mergeBatch()`** filtra apenas vídeos completed — não envia jobs em processamento

---

### Arquivos alterados no Passo 3

| Arquivo | Mudança |
|---|---|
| `local_render/pipeline.py` | `asyncio.new_event_loop()` no TTS; `_video_has_audio()` + lógica de mix sem áudio |
| `local_render/job_queue.py` | Novo método `register_completed()` para merge sem acessar internals |
| `app_desktop.py` | `merge_batch` usa `register_completed()`; `preview_audio` com loop explícito |
| `templates/dashboard_desktop.html` | Placeholder com ID; `jobStatusCache`; merge filtra completed; preview áudio inline; botões fonte com estado visual |
| `test_visual_flow.py` | *(novo)* Teste de validação visual completo — 13 blocos, 46 assertions |

---

### Estado atual após Passo 3

**Funciona de ponta a ponta, validado manualmente:**
- Login → dashboard (com sessão persistente e sem sessão)
- Ativação de licença em primeiro acesso
- Upload simples → polling → download
- TTS funcional (edge-tts, loop thread-safe)
- Trilha de fundo funcional (com e sem narração)
- Áudio customizado (MP3 externo como narração)
- Preview de áudio TTS inline no dashboard
- Batch de múltiplas imagens
- Merge de vídeos → download imediato
- Download ZIP de múltiplos vídeos
- Tratamento correto de todos os erros testados
- Modo offline com grace period de 7 dias

**Pontos restantes antes do empacotamento:**
- Validar `hand_style` com variante `caneta` (assets copiados, não testado)
- Validar filtros de arte `bw` e `sepia` visualmente
- Testar drag-and-drop de imagem no browser real (não testável via HTTP)
- Testar `camera_effect` (implementado no pipeline, não exposto no form do dashboard)
- Build PyInstaller
- Deploy do license-server em produção

---

## Passo 4 — Qualidade Visual do Vídeo (07/04/2026)

### Diagnóstico: diferença desktop vs web

| Aspecto | Versão Web (`app_licensed.py`) | Versão Desktop (antes) |
|---|---|---|
| Método de detecção | `adaptiveThreshold` blockSize=15, C=10 + grid stamp | `adaptiveThreshold` blockSize=**11**, C=**2** + `findContours` |
| Tipo de renderização | Transferência direta de pixels por grid (blocos) | `findContours` → paths vetoriais |
| Contornos internos | Não aplicável (grid) | `RETR_CCOMP` capturava **buracos internos** como contornos |
| Simplificação | Não se aplica (blocos fixos) | `epsilon = 0.001 * arcLength` → **quase zero**, sem simplificação |
| Filtragem | Grade vazia descartada automaticamente | `min_path_len = 10` → filtrava muito pouco |
| Resultado | Traço limpo, blocado, whiteboard real | **Traço rabiscado**, topológico, centenas de microcontornos |

### Causa raiz

O `adaptiveThreshold` com `blockSize=11, C=2` binariza **toda a textura da imagem** — sombras, gradientes, compressão JPEG, pele, roupa — gerando centenas de microcontornos. O `RETR_CCOMP` agravava ao capturar buracos internos. O `epsilon=0.001` não simplificava nada. Resultado: 64+ contornos com 1.960 pontos em imagem simples.

### Solução implementada

**Novo pipeline em `engine/vectorize.py`:**

1. **Bilateral filter** (`d=11, sc=90, ss=90`) — suaviza textura preservando bordas reais
2. **Gaussian blur** (`k=5`) — reduz frequências altas antes do Canny
3. **Canny** (`lo=40, hi=130`) — detecta **apenas bordas estruturais**, ignora textura
4. **MORPH_CLOSE** (`k=4`) — fecha lacunas nos contornos
5. **MORPH_DILATE** (`k=2`) — engrossa traço, reduz fragmentação
6. **`RETR_EXTERNAL`** — ignora buracos internos (remove ruído topológico)
7. **Filtragem por área mínima** (`MIN_AREA=200`) — remove microcontornos de textura
8. **`epsilon = 1.8% do perímetro`** — simplificação agressiva, traço fluido
9. **MAX_PATHS=400** — limita complexidade em imagens com multidão
10. **Ordenação por área decrescente** — desenha formas principais primeiro

**Resultado numérico (mesma imagem de teste):**
- Antigo: **64 contornos / 1.960 pontos**
- Novo: **8 contornos / 56 pontos** → **87.5% menos contornos, 97.1% menos pontos**

### Presets de quality_mode

| Modo | Uso | CANNY | MIN_AREA | EPSILON | MAX_PATHS |
|---|---|---|---|---|---|
| `photo` (padrão/auto) | Fotos, pessoas, multidão, paisagens | 40–130 | 200 | 1.8% | 400 |
| `drawing` | Diagramas, slides, screenshots, desenhos | 25–80 | 60 | 1.0% | 700 |

### Melhorias em render.py

- `step_size` reduzido de `2.0` → `1.5` px (traço mais suave e contínuo)
- `last_draw_pos` agora **resetado corretamente** ao entrar em travel (evitava conectar paths separados)
- `prev_was_drawing` flag explícita (mais robusto que checar `all_movements[idx-1]`)
- Círculo de início de stroke com `cv2.LINE_AA`

### Arquivos alterados no Passo 4

| Arquivo | Mudança |
|---|---|
| `engine/vectorize.py` | Pipeline completamente reescrito: bilateral+canny+morph+RETR_EXTERNAL+filtragem+epsilon alto+presets |
| `engine/render.py` | step_size 1.5px, reset correto de last_draw_pos, flag prev_was_drawing |
| `local_render/pipeline.py` | Parâmetro `quality_mode` adicionado à assinatura de `generate_sketch_video` |
| `local_render/processor.py` | `quality_mode` passado do params para `generate_sketch_video` |
| `app_desktop.py` | `quality_mode` adicionado ao `_build_params` |
| `templates/dashboard_desktop.html` | Seletor "Tipo de Imagem" (photo/drawing/auto) adicionado às configurações |

### Estado após Passo 4

**Qualidade visual**: traço limpo, fluido, sem microdetalhes ruidosos. Formas principais desenhadas primeiro. Resultado próximo do padrão visual da versão web.

**Pendente antes do empacotamento:**
- Teste com imagem fotográfica real de usuário (pessoas/multidão)
- Build PyInstaller
- Deploy license-server em produção

---

## Passo 5 — Qualidade visual + Lote completo (07/04/2026)

### Pipeline grid-stamp restaurado

O pipeline de renderização foi reescrito do zero em `local_render/pipeline.py` para usar o **algoritmo grid-stamp exato** do `app_licensed.py` original (portado integralmente):

- `adaptiveThreshold(blockSize=15, C=10)` — parâmetros idênticos ao app web
- Grade de 10×10 px (`split_len=10`)
- Greedy nearest-neighbor por grid (mesmo loop exato)
- `preprocess_hand_image` / `draw_hand_on_img` portados diretamente
- Frame final = imagem original em cor
- Conversão H.264 via FFmpeg pós-render

Resultado: qualidade visual idêntica ao app web original.

### Tab de Lote — Funcionalidades completas

Portadas do `dashboard.html` original para `dashboard_desktop.html`:

| Funcionalidade | Detalhe |
|---|---|
| Upload múltiplo | Até 15 imagens, drag-and-drop |
| Cards por cena | Thumbnail + nome + número da cena |
| Texto por cena | Textarea 1000 chars com contador em tempo real |
| Fonte de áudio por cena | TTS / Upload de áudio / Sem áudio |
| Upload de áudio por cena | Aceita MP3, WAV, M4A, AAC, OGG |
| Voz neural global | Select com 7 vozes (PT-BR, PT-PT, EN-US) |
| Preview TTS por cena | Botão ▶ Ouvir por card |
| Drag-to-reorder | Arrastar cards para mudar ordem das cenas |
| Remover cena | Botão ✕ por card |
| Configurações globais | Duração, FPS, Filtro de Arte |
| Trilha de Fundo | Seletor com 4 opções |
| Modo da Trilha | Individual (em cada vídeo) ou Mesclado (só no vídeo final) |
| Botão Mesclar | Aparece após enviar lote, usa os jobs concluídos do lote atual |

### Resultado dos testes

```
✅ 3 jobs enfileirados e processados em ~12s cada
✅ ZIP com 3 vídeos: 1.6MB
✅ Merge dos 3 em 1 vídeo final: 1.3MB
✅ Modo de música: 'individual' e 'merged' funcionando
```

### Arquivos alterados no Passo 5

| Arquivo | Mudança |
|---|---|
| `local_render/pipeline.py` | Pipeline completamente reescrito com algoritmo grid-stamp do app_licensed.py |
| `templates/dashboard_desktop.html` | Tab de lote reescrito completo com cards, voz, áudio por cena, modo de música |

### Pendente antes do empacotamento
- Build PyInstaller
- Deploy license-server em produção

---

## Passo 6 - Motor Classico: Ordem por Objeto e Colorizacao por Objeto (14/05/2026)

### Ponto de retorno

Antes de qualquer alteracao foi criado um ponto de retorno no Git:

| Branch | Uso |
|---|---|
| `codex/return-stable-before-classic-object-order-20260514` | Estado estavel anterior a esta melhoria |
| `codex/classic-object-order` | Branch de trabalho desta melhoria |

O Auto SVG Draw continua removido/desativado. A UI publica segue mostrando apenas o fluxo classico.

### Objetivo

Melhorar o motor GRID-STAMP classico sem trocar o motor publico do app:

- detectar objetos visuais antes de desenhar;
- ordenar objetos em ordem de leitura, de cima para baixo e esquerda para direita;
- terminar um objeto antes de iniciar o proximo;
- no filtro `colored_pencil`, pintar cada objeto logo apos concluir seu contorno.

### Nova logica interna

Foram adicionados dois modos internos fixos em `local_render/pipeline.py`:

| Configuracao interna | Valor |
|---|---|
| `DRAW_ORDER_MODE` | `object_reading_order` |
| `COLORIZATION_MODE` | `per_object_fill` |

O pipeline agora cria objetos visuais a partir da mascara de primeiro plano/linhas:

1. cria mascara base com `paint_mask` ou mascara de linhas;
2. aplica fechamento/dilatacao leve para juntar partes proximas do mesmo objeto;
3. usa `connectedComponentsWithStats` para obter objetos;
4. guarda bounding box, centro, area, mascara, contornos externos e internos;
5. associa cada celula GRID-STAMP ao objeto correspondente;
6. ordena objetos por linhas visuais, usando tolerancia no eixo Y;
7. dentro de cada objeto, usa nearest-neighbor apenas nas celulas daquele objeto.

### Colorizacao por objeto

No filtro `colored_pencil`, o comportamento deixou de ser:

1. desenhar todos os contornos da cena;
2. pintar tudo no final.

Agora o comportamento e:

1. desenhar o objeto atual;
2. gerar mascara de cor daquele objeto;
3. pintar/revelar as cores desse objeto com pincelada curta;
4. reforcar as linhas pretas do objeto;
5. passar para o proximo objeto.

### Arquivos alterados

| Arquivo | Mudanca |
|---|---|
| `local_render/pipeline.py` | Agrupamento por objeto, ordem de leitura e colorizacao por objeto |
| `PROGRESS_DESKTOP.md` | Documentacao da melhoria e checklist |

### Limitacoes conhecidas

- Objetos muito proximos podem ser agrupados como um unico objeto visual.
- Elementos muito fragmentados, como letras pequenas separadas, podem virar muitos objetos pequenos.
- A ordem interna ainda usa celulas GRID-STAMP, nao paths vetoriais.
- A pintura por objeto e propositalmente simples: revela cor por mascara/pincelada, sem simular preenchimento artistico complexo.

### Checklist de testes

- [x] Criado ponto de retorno antes das alteracoes.
- [x] Compilacao Python de `local_render/pipeline.py`, `local_render/processor.py` e `app_desktop.py`.
- [x] Render curto com `art_filter=original`.
- [x] Render curto com `art_filter=colored_pencil`.
- [ ] Teste visual manual pelo dashboard com imagem real de usuario.
- [ ] Comparar resultado antes/depois em imagem com varios objetos separados.
- [ ] Validar lote apos teste visual simples.

---

## Passo 6.1 - Correcao da Colorizacao por Objeto (15/05/2026)

### Problema observado

Nos testes visuais do modo `colored_pencil`, alguns objetos recebiam contorno mas ficavam sem cor ou com cor parcial. O caso mais evidente acontecia em objetos pequenos ou objetos no final da timeline, porque a primeira versao distribuia os frames de pintura apenas por peso da mascara. Quando o objeto tinha poucos pixels coloridos, ele podia receber `0` frames de preenchimento.

### Correcao da timeline por objeto

A renderizacao colorida agora usa uma agenda explicita por objeto:

| Campo | Funcao |
|---|---|
| `draw_frames` | tempo reservado para desenhar todas as celulas GRID-STAMP do objeto |
| `fill_frames` | tempo reservado para revelar a cor daquele objeto |
| `transition_frames` | reservado para evolucao futura; atualmente fica em `0` |

No modo colorizacao, o total de frames de desenho + pintura e recalculado como fase unica por objeto. Assim, a pintura nao depende de sobrar tempo no final da cena. Cada objeto colorivel recebe pelo menos um preenchimento reservado sempre que a duracao permite.

### Correcao da mascara de preenchimento

A colorizacao deixou de depender apenas da mascara heuristica de saturacao/cinza. Agora o preenchimento por objeto usa:

1. mascara completa do objeto visual;
2. mascara de primeiro plano original (`paint_mask` quando existe);
3. recorte colorido original da imagem;
4. reaplicacao do contorno preto do objeto por cima da cor.

Isso evita perder detalhes internos, ilhas pequenas e partes desconectadas que pertencem ao mesmo grupo visual.

### Agrupamento mais robusto

Objetos pequenos proximos/intersectantes agora podem ser incorporados ao objeto maior mais proximo antes da renderizacao. A regra ajuda casos como detalhes internos, pequenos icones, letras, bolinhas, setas e ilhas coloridas dentro ou perto da bounding box de um elemento principal.

### Garantia para o ultimo objeto

O ultimo objeto tambem passa pela mesma agenda:

1. desenha todas as celulas do objeto;
2. executa sua fase de preenchimento;
3. escreve pelo menos um frame com a cor final completa do objeto;
4. so depois entra no hold/final da cena.

### Checklist adicional

- [x] Compilacao Python apos a correcao.
- [x] Render curto `original` com imagem sintetica de varios objetos.
- [x] Render curto `colored_pencil` com imagem sintetica de varios objetos.
- [x] Timeline interna verificada: nenhum objeto colorivel com `fill_frames=0`.
- [x] Ultimo objeto da imagem sintetica recebeu frames de desenho e preenchimento.
- [ ] Testar visualmente no dashboard com os mesmos arquivos usados pelo usuario.
- [ ] Validar se pequenos detalhes no final da cena aparecem coloridos de forma consistente.

---

## Release Candidate 1.2.0 RC1 - Checklist Final (15/05/2026)

### Escopo aprovado

- Motor publico: somente modo classico GRID-STAMP.
- Auto SVG Draw: mantido fora da UI publica e fora do fluxo de producao.
- Centerline/Vetorizado: nao expostos na UI publica.
- Dependencias experimentais de vetorizacao, como `vtracer`, nao estao em `requirements.txt` nem no `build_desktop.spec`.
- Nova logica classica ativa:
  - ordem logica por objeto visual;
  - desenho completo do objeto antes do proximo;
  - colorizacao por objeto no filtro `colored_pencil`;
  - agenda explicita por objeto com `draw_frames` e `fill_frames`;
  - garantia de preenchimento para o ultimo objeto colorivel.

### Versao

| Arquivo | Valor |
|---|---|
| `config/settings.py` | `APP_VERSION = "1.2.0"` |
| `inno_setup.iss` | `AppVersion=1.2.0` |
| `inno_setup.iss` | `OutputBaseFilename=WhiteboardMaker_Setup_v1.2.0_RC1` |

### Checklist de testes RC

- [x] PNG 16:9
- [x] PNG 9:16
- [x] JPG
- [x] Lote com multiplas imagens
- [x] PDF extraido para imagem
- [x] Kokoro TTS
- [x] Edge TTS
- [x] Audio enviado pelo usuario
- [x] Merge de videos
- [x] Verificacao final: Auto SVG ausente da UI/codigo publico
- [x] Build PyInstaller
- [x] Build Inno Setup `WhiteboardMaker_Setup_v1.2.0_RC1.exe`

---

## Release Candidate 1.2.0 RC2 - Correção de Filtro de Arte (16/05/2026)

### Correção

- Corrigido envio do filtro de arte ao gerar um novo vídeo na mesma tela depois de trocar entre `Colorização`, `Original` e `P&B`.
- A geração única e o lote agora leem o radio marcado no momento do clique em gerar, sincronizam o select interno e só então enviam `art_filter` para o backend.
- Backend passou a normalizar `art_filter`, aceitando apenas `original`, `bw` e `colored_pencil`; qualquer valor inválido volta para `original`.
- Cliente de update passou a ignorar respostas do servidor quando `latest_version` nao for maior que a versao local, evitando banner falso como `Nova versao disponivel: v1.1.1` em builds `1.2.0`.

### Checklist

- [x] Trocar de `Colorização` para `Original` antes de gerar reutiliza o valor novo.
- [x] Mesmo ajuste aplicado no lote.
- [x] Sintaxe Python validada em `app_desktop.py`.
- [x] Banner de update so aparece para versao realmente maior que a local.
- [x] Build PyInstaller
- [x] Build Inno Setup `WhiteboardMaker_Setup_v1.2.0_RC2.exe`

---

## Release 1.2.1 - Limite de Narracao (17/05/2026)

### Melhoria

- Aumentado o limite de texto da narracao de `1000` para `2000` caracteres nas cenas do lote.
- A cena unica tambem passou a ter limite visual de `2000` caracteres e contador na interface.
- O contador de caracteres agora usa alerta visual a partir de `1900` caracteres.

### Versao

| Arquivo | Valor |
|---|---|
| `config/settings.py` | `APP_VERSION = "1.2.1"` |
| `inno_setup.iss` | `AppVersion=1.2.1` |
| `inno_setup.iss` | `OutputBaseFilename=WhiteboardMaker_Setup_v1.2.1` |

### Checklist

- [x] Campo de narracao da cena unica limitado a 2000 caracteres.
- [x] Campos de roteiro do lote limitados a 2000 caracteres.
- [x] Contadores atualizados para `/2000`.
- [x] Build PyInstaller
- [x] Build Inno Setup `WhiteboardMaker_Setup_v1.2.1.exe`

---

## PDF Batch - Limpeza opcional de rodape NotebookLM (11/07/2026)

### Contexto

- A trilha experimental de IA foi arquivada via stash e o trabalho voltou ao ponto `backup/pre-smart-hand-ai-v1`.
- Nova branch local: `codex/clean-pdf-margins`.
- Backup das mudancas experimentais salvo em `C:\tmp\whiteboardmaker_ai_backup_20260711_113008.patch`.

### Melhoria

- Adicionado checkbox `Clean PDF margins` na area de upload em lote.
- Quando ativado, o frontend envia `clean_pdf_margins=1` para `/api/extract_pdf`.
- O backend renderiza cada pagina do PDF normalmente e cobre com branco uma pequena faixa no canto inferior direito.
- Objetivo: remover pequenos artefatos/rodapes, como marca d'agua do NotebookLM, nas paginas extraidas.

### Arquivos alterados

- `app_desktop.py`
- `templates/dashboard_desktop.html`

### Checklist

- [x] `PyMuPDF` ja estava em `requirements.txt`.
- [x] `Pillow` ja estava em `requirements.txt`.
- [x] Sintaxe Python validada com `python -m py_compile app_desktop.py`.
- [x] Template validado via Jinja.
- [x] Endpoint testado com PDF sintetico e sessao Flask local.
- [ ] Testar manualmente com PDF real exportado pelo NotebookLM.

### Release 1.2.2

- `config/settings.py`: `APP_VERSION = "1.2.2"`.
- `inno_setup.iss`: instalador `WhiteboardMaker_Setup_v1.2.2.exe`.
- Publicacao destinada ao dashboard e ao fluxo de atualizacao do app desktop.
- [x] Build PyInstaller concluido e executavel validado em `127.0.0.1:7862`.
- [x] Build Inno Setup concluido: `WhiteboardMaker_Setup_v1.2.2.exe`.
- [x] Kokoro Alex validado no ambiente de build.

---

## FASE 2 - Motor de Vídeos a partir de Slides MP4 (24/07/2026)

### Objetivo

Implementar e revisar o motor de cenas de vídeo do `AnimatedSlidesMaker`, permitindo importar clipes MP4, mesclá-los com narração (TTS ou áudio importado), trilha de fundo, transições, e gerar um vídeo final local.

### Funcionalidades entregues

| Funcionalidade | Arquivo principal | Status |
|---|---|---|
| Importação de múltiplos vídeos MP4 como cenas | `app_desktop.py` (POST `/api/slide-video/import`) | ✅ |
| Importação de áudio por cena (narração customizada) | `app_desktop.py` (POST `/api/slide-video/import-audio`) | ✅ |
| Renderização de cenas com ajuste de duração | `slide_render/scene_renderer.py` | ✅ |
| Normalização de vídeo (1080p30, codecs padrão) | `slide_render/video_normalizer.py` | ✅ |
| Concatenação de cenas em projeto final | `slide_render/project_renderer.py` | ✅ |
| Geração de silêncio AAC para cenas sem áudio | `slide_render/scene_renderer.py` | ✅ |
| Mixagem de música de fundo com e sem narração | `slide_render/project_renderer.py` | ✅ |
| Cancelamento real de jobs em processamento | `local_render/slide_processor.py` + `slide_render/ffmpeg_runner.py` | ✅ |
| Limpeza de diretórios temporários | `local_render/slide_processor.py` (`_cleanup_job_dir`) | ✅ |
| Segurança de caminhos e validação de settings | `utils/path_security.py` + `app_desktop.py` (`_validate_slide_settings`) | ✅ |
| Ordenação natural de arquivos importados | `utils/path_security.py` (`natural_sort_key`) | ✅ |
| Interface web para criação de vídeos de slides | `templates/videos_de_slides.html` | ✅ |

### Correções principais

| Problema | Causa raiz | Correção |
|---|---|---|
| `RuntimeError: No ffmpeg exe could be found` nos testes | `imageio_ffmpeg.get_ffmpeg_exe()` falhava intermitentemente no Windows/Python 3.14 | `utils/ffmpeg_resolver.py` reescrito com fallback por variável de ambiente, PyInstaller, binário `imageio_ffmpeg`, Conda e PATH |
| Deadlock de subprocessos FFmpeg no Windows | `proc.wait()` podia bloquear pipes cheios | `slide_render/ffmpeg_runner.py` passou a usar `proc.communicate(timeout=...)` com polling |
| `OSError: [WinError 6/50]` ao iniciar subprocessos no pytest | Handles de `stdin/stdout/stderr` inválidos quando herdados do processo de teste | Todas as chamadas `subprocess.run/Popen` passaram a usar `stdin=subprocess.DEVNULL` |
| `bg_music_volume` causava `TypeError` no dataclass | Validador incluía o campo no dict `settings` enviado ao job | `app_desktop.py` remove `bg_music_volume` do dict settings após validação |
| Warnings de `datetime.utcnow()` deprecated | Uso de API removida no Python 3.14+ | `local_render/job_queue.py` usa `datetime.now(timezone.utc)` |

### Testes automatizados

```
✅ 33 testes em tests/test_slide_render.py e tests/test_slide_video_endpoints.py
✅ 24 testes do motor de cenas (probe, normalização, renderização, projeto, cleanup, cancelamento, segurança, áudio importado, silêncio, música sem vídeo)
✅ 9 testes de endpoints Flask (import, render, status, download, áudio, validação de settings/caminhos)
```

### Validação manual

- Import de vídeo MP4 via `/api/slide-video/import`: HTTP 200
- Import de áudio WAV via `/api/slide-video/import-audio`: HTTP 200
- Render com áudio importado: job completado, vídeo gerado e baixado (HTTP 200)

### Arquivos alterados/criados

- `app_desktop.py`
- `engine/audio.py`
- `local_render/job_queue.py`
- `local_render/slide_processor.py`
- `slide_render/ffmpeg_runner.py` (novo)
- `slide_render/media_probe.py`
- `slide_render/project_renderer.py`
- `slide_render/scene_renderer.py`
- `slide_render/video_normalizer.py`
- `templates/videos_de_slides.html`
- `tests/test_slide_render.py`
- `tests/test_slide_video_endpoints.py`
- `utils/ffmpeg_resolver.py`
- `utils/path_security.py` (novo)
