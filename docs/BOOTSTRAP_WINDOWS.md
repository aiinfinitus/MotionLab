# Bootstrap Windows — ambiente reproduzivel F0.2

Este bootstrap cria somente ambiente local de desenvolvimento. Ele nao altera
instalacoes globais, nao baixa modelos GGUF/Kokoro/faster-whisper e nao baixa
o Chromium headless.

## Versões selecionadas

O inventário machine-readable está em `environment.lock.json`. Seleção atual:

- Python **3.14.2** para testes próprios (piso suportado: Python 3.11);
- Node **22.22.2** e npm **10.9.7** para a suite do Scene Engine vendorizado;
- FFmpeg/ffprobe **7.1.1** já presente no host, somente para suites vendorizadas;
- Chromium headless shell **153.0.8010.12** é referência pinada, mas não é
  provisionado nesta fase;
- Playwright **1.63.0** vem do lockfile vendorizado; browsers não são baixados.

## Provisionamento (pode usar rede)

```powershell
cd D:\Projetos-Github\MotionLab
powershell -ExecutionPolicy Bypass -File tools\bootstrap_windows.ps1
```

Para provisionar também as dependências Node do Scene Engine vendorizado:

```powershell
powershell -ExecutionPolicy Bypass -File tools\bootstrap_windows.ps1 -IncludeNode
```

O passo Python cria `.venv` local e instala `requirements-dev.txt` com versões
e hashes SHA-256 fixados. O passo Node executa `npm ci --ignore-scripts` em
`vendor/scene_engine` com `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`, evitando hooks
de lifecycle durante o provisionamento.
`node_modules`, `.venv` e artefatos gerados permanecem fora do Git.

## Testes offline (não podem depender de rede)

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

O harness instala guards processuais Python; `tools/node_network_guard.mjs`
cobre probes Node. Loopback explícito é permitido. Esses guards não são
isolamento completo de sistema operacional; a homologação registra essa
limitação em vez de declarar garantia offline absoluta.

## Diagnóstico

```powershell
.\.venv\Scripts\python.exe tools\diagnose_environment.py --output artifacts\environment_diagnostic.json
```

O diagnóstico reporta Python, Node, npm, FFmpeg, Chromium, Playwright e
pacotes relevantes sem acessar rede.

## Separação de dependências

- **Runtime do núcleo MotionLab:** stdlib apenas.
- **Desenvolvimento Python:** `requirements-dev.txt` (pytest + transitivas).
- **Vendor Python:** `vendor/asm_shell/requirements*.txt`, referência legada;
  não é importado automaticamente.
- **Vendor Node:** `vendor/scene_engine/package-lock.json`; `npm ci` local
  quando a suite Node for executada.
- **Opcionais/modelos:** fora da F0.2.
