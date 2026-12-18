# Sprint 03B — Kokoro TTS local e offline

## Resultado e escopo

O Sprint 03B acrescenta uma CLI local para sintetizar a narração aprovada em
um WAV por beat com Kokoro ONNX em CPU e renderizar o mesmo storyboard em MP4
9:16 e 16:9, com AAC e SRT. O gate factual é executado antes da verificação dos
modelos e antes de criar saídas publicadas. O texto `naracao` é passado sem
reescrita; o storyboard derivado mantém esse texto e os hashes permitem
auditoria de cada áudio.

O tempo da cena vem da duração real de cada WAV medida pelo FFprobe. As
legendas mantêm um cue com o texto original por beat. Não são fabricados tempos
por palavra; ASR, alinhamento de fala e karaoke permanecem fora deste sprint.
O modo silencioso e o modo de áudio fornecido pelo usuário continuam usando o
renderer do Sprint 03A.

Este incremento não inclui agentes, coleta automatizada, painel, mapas de
produção, publicação nem geração completa do produto. Não incorporou o PR #6.

## Preparação local

Requisitos: Node.js 20 ou 22, Python 3.12, `ffmpeg` e `ffprobe`. O runtime TTS
é separado do `package-lock.json`; `npm ci`, `npm test` e a importação de módulos
não baixam dependências nem modelos.

Linux (a preparação Python usa o lock com hashes):

```bash
python3.12 -m venv .venv-kokoro
. .venv-kokoro/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r requirements-kokoro.lock
npm run prepare:kokoro -- --models-dir .local/kokoro
```

PowerShell:

```powershell
py -3.12 -m venv .venv-kokoro
.\.venv-kokoro\Scripts\Activate.ps1
python -m pip install --only-binary=:all: --require-hashes -r requirements-kokoro.lock
npm run prepare:kokoro -- --models-dir .local/kokoro
```

O comando de preparação baixa somente os dois arquivos fixados abaixo, confere
tamanho e SHA-256 e publica cada arquivo localmente após a verificação. Ele não
é executado por npm install/teste. A síntese não tenta buscar modelos nem usar
API. Para gerar saídas, a pasta `--output-dir` deve ser nova; as entradas e
arquivos anteriores não são substituídos.

```bash
npm run narrate -- \
  --facts caminho/facts.json \
  --storyboard caminho/storyboard.json \
  --models-dir .local/kokoro \
  --output-dir .artifacts/minha-narracao \
  --voice pf_dora
```

`--voice` aceita `pf_dora`, `pm_alex` e `pm_santa`; a velocidade aceita de 0,8 a
1,2. O comando gera `audio/beat-NNN.wav`, `storyboard.kokoro.json`, um MP4
H.264/AAC e um SRT para cada formato, relatórios FFprobe, `metadata.json` e as
métricas de loudness medidas. Os diretórios de modelo e artifacts são locais e
ignorados pelo Git.

O lock foi compilado para Python 3.12 e exige wheels (`--only-binary`). A prova
real e offline foi executada em Linux; a instalação e execução em Windows não
foram testadas neste sprint. A sintaxe PowerShell acima documenta o caminho de
preparação esperado, não uma certificação de compatibilidade Windows.

## Modelo, vozes e proveniência

| Arquivo | Release fixado | Bytes | SHA-256 |
|---|---|---:|---|
| `kokoro-v1.0.onnx` | [kokoro-onnx model-files-v1.1](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1) | 325 505 369 | `beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a` |
| `voices-v1.0.bin` | [kokoro-onnx model-files-v1.1](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1) | 28 214 398 | `bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d` |

O código segue o exemplo oficial de Português do wrapper: Misaki `EspeakG2P`
com idioma `pt-br`, seguido de Kokoro ONNX em `CPUExecutionProvider`. O pacote
oficial de vozes é verificado como um todo; as vozes integradas e efetivamente
exercitadas no smoke são `pf_dora`, `pm_alex` e `pm_santa`. A execução com as
três vozes comprova que o caminho técnico e a fonemização PT-BR funcionam. Não
foi feita avaliação auditiva humana, portanto não há afirmação de pronúncia,
naturalidade ou equivalência de qualidade entre elas.

## Licenças e distribuição

Fontes primárias consultadas:

- [Exemplo oficial de Português do Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx/blob/main/examples/portuguese.py)
- [Repositório e licença do wrapper Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx) (MIT)
- [Modelo Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache-2.0 no card do upstream)
- [Vozes disponíveis e referência do pacote](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md)
- [Misaki](https://github.com/hexgrad/misaki) / `misaki-fork` (Apache-2.0 nos metadados da versão instalada)
- [Phonemizer](https://github.com/bootphon/phonemizer) e [eSpeak NG](https://github.com/espeak-ng/espeak-ng) (GPL-3.0-or-later)
- [ONNX Runtime](https://github.com/microsoft/onnxruntime) (MIT); NumPy (BSD-3-Clause)

O runtime Python está listado com versões e hashes em
[`requirements-kokoro.lock`](../requirements-kokoro.lock). O inventário dos 17
pacotes instalados foi conferido nos metadados da versão travada e nas fontes
primárias:

| Pacote(s) | Licença registrada |
|---|---|
| `kokoro-onnx` | MIT no upstream; metadado do wheel sem licença |
| `misaki-fork` | Apache-2.0 |
| `onnxruntime` | MIT |
| `numpy` | BSD-3-Clause, 0BSD, MIT, Zlib e CC0-1.0 (conforme o wheel) |
| `phonemizer` | GPL-3.0-or-later |
| eSpeak NG | GPL-3.0-or-later |
| `espeakng-loader` | metadado de licença ausente |
| `addict`, `attrs`, `dlinfo`, `pip` | MIT |
| `cloudpickle`, `joblib` | BSD-3-Clause |
| `flatbuffers` | Apache-2.0 |
| `packaging` | Apache-2.0 OR BSD-2-Clause |
| `protobuf` | BSD-3-Clause |
| `regex` | Apache-2.0 AND CNRI-Python |
| `typing-extensions` | PSF-2.0 |

O modelo é declarado Apache-2.0 no upstream. O arquivo de vozes não tem uma
licença individual por voz claramente atestada pela prova realizada. As
licenças do wrapper e do modelo não resolvem as obrigações do fonemizador, do
loader, do voice pack ou de todos os avisos inclusos nos wheels. Nenhum modelo,
voice pack, pacote Python, executável eSpeak, cache ou venv é distribuído no
repositório ou nos artifacts. **Não liberar bundle comercial nem redistribuir
voz/modelo antes de revisão jurídica e inventário de licenças completo.**

## Contrato e proteções

- `narrate` carrega `facts.json` e `storyboard.json`, roda
  `validarStoryboard()` e recusa o TTS se houver erro factual, áudio já
  fornecido ou `palavras[]`. O gate acontece antes de iniciar Python ou criar o
  diretório de saída. Não há opção de contornar a validação na CLI.
- A bridge recebe JSON por stdin, inicia por `spawn()` com `shell: false`,
  allowlist fixa de vozes e limites explícitos para roteiro, beats, velocidade,
  tamanho da requisição e duração do processo. Não executa conteúdo de
  narração, instrução shell, código ou caminhos recebidos da IA.
- Cada WAV é gravado como PCM 16-bit mono a 24 kHz em nome fixo e publicado
  atomicamente dentro da pasta temporária. Node valida SHA-256 do modelo/voz,
  correspondência do texto original, hash e bytes do WAV, FFprobe, decode por
  FFmpeg e métricas para detectar silêncio e sinal tonal simples.
- O renderer mede cada duração por FFprobe, gera timeline e SRT por beat e muxa
  AAC 48 kHz estéreo. O validador de `palavras[]` permanece estrito no fluxo de
  áudio fornecido; o modo `legenda_modo: "beat"` é explícito e não aceita
  timings de palavra como fallback.
- A pasta completa é montada em staging e publicada com rename; erros descartam
  o staging e recusam sobrescrever um output que já exista.

## Evidência e testes

`npm test` cobre o contrato CLI/provedor com mocks determinísticos e regressões
do renderer; esses mocks não são prova de fala. A CI tem um job separado que
instala dependências hash-locked, baixa modelos somente em etapa explícita,
verifica hashes e executa `scripts/smoke-kokoro.js` sob Linux seccomp. O filtro
nega criação/conexão de sockets de rede e a verificação usa um processo filho
local; esse teste comprova offline após preparação naquele runner Linux.

O smoke real usa a fixture sintética do repositório, marcada como demonstração,
com três beats PT-BR; gera os três WAVs de `pf_dora`, dois MP4s reais (9:16 e
16:9), os SRTs e relatórios FFprobe, além de WAVs para `pm_alex` e `pm_santa`.
`metadata.json`, `evidence.json`, `EVIDENCIA.md` e a transcrição esperada
acompanham os arquivos. FFprobe deve confirmar H.264, AAC, resolução, 25 fps,
duração e streams. O gate compara os cues com a narração literal, e FFmpeg mede
loudness/true peak. O artifact do GitHub Actions contém WAV, MP4, SRT e JSON de
prova por 14 dias, sem incluir os pesos do modelo.

### Execução real no checkout

Ambiente observado: Linux, Node `v24.22.3`, npm `11.19.1`, Python `3.12.14`,
ONNX Runtime `1.32.0`, FFmpeg/FFprobe `7.1.5`. Não é a matriz alvo Node 20/22;
essa compatibilidade será demonstrada pelo GitHub Actions no PR.

Comando que gerou os artifacts locais após preparar os dois arquivos verificados:

```bash
npm run prepare:kokoro -- --models-dir .local/kokoro
npm run smoke:kokoro -- --models-dir .local/kokoro \
  --python /tmp/kinetostory-kokoro-venv/bin/python
```

O segundo comando foi executado sob `scripts/run-offline.py`. O runner instalou
seccomp antes de iniciar Node e a bridge Python; chamadas de criação/conexão de
sockets de rede foram negadas, enquanto um subprocesso local continuou
funcionando. Não houve acesso à rede durante síntese/render.

Resultado real: nove WAVs PCM s16le/mono/24 kHz, três para cada voz; síntese
`pf_dora` em cerca de 14,97 s; pico de RSS da bridge de 561 569 792 bytes
(aprox. 536 MiB). Os três WAVs `pf_dora` somam 13,698666 s medidos. Os vídeos
gerados são H.264/yuv420p a 25 fps, AAC estéreo/48 kHz: 720×1280 (9:16) e
1280×720 (16:9). A duração do container é 13,72 s, cobrindo o áudio medido com
aproximadamente 21 ms de margem (menos de um frame); AAC mediu 13,700 s. Os SRTs
preservam as três narrações literais e o último cue termina em 13,699 s. A
correção de arredondamento garante cues consecutivos sem sobreposição e impede
que o último frame corte o cue final.

Na primeira versão auditada, o filtro usava um passe e a checagem permitia uma
faixa mais ampla que a especificação. A correção final usa dois passes de
`loudnorm`: o primeiro mede o conjunto de WAVs concatenado; o segundo aplica
ganho com alvo de −14,5 LUFS e limite pré-AAC de −2,5 dBTP. A margem de 0,75 dB
protege contra picos reconstruídos na codificação AAC. O MP4 final é medido
novamente depois do mux e só é aceito em −15,5…−13,5 LUFS e true peak máximo de
−1,75 dBTP. O smoke verifica explicitamente os relatórios pós-AAC dos dois
formatos. Essas medidas técnicas não afirmam qualidade perceptual.

Os arquivos locais estão em `.artifacts/sprint03b/`: MP4s, nove WAVs, dois
SRTs, três manifests, transcrição esperada, JSON de evidências e relatórios
FFprobe para todos os WAVs e ambos os vídeos. Eles são gerados, não versionados;
a CI publica um artifact por 14 dias.

O GitHub Actions valida a matriz Node 20/22 e o job real Kokoro Node 22. O
estado válido é o da execução associada ao HEAD atual do PR; o link do run e os
resultados dos jobs ficam registrados na descrição do PR #13. Uma execução sem
jobs não comprova a CI.

Validação final do código: a primeira
tentativa `npm ci --ignore-scripts` falhou com `EPERM` porque o executor não
permitia conexão ao registry. A repetição com rede permitida encontrou o cache
padrão `/home/agent/.npm` indisponível. A instalação só passou ao usar o cache
temporário gravável, mantendo os scripts de lifecycle desabilitados e a
verificação de integrity do lockfile:

```bash
npm ci --ignore-scripts --cache /tmp/kinetostory-npm-cache
```

Resultado observado: `added 146 packages in 4s`; `package-lock.json` permaneceu
inalterado. Os resultados de `npm test`, sintaxe, JSON e `git diff --check`
estão na tabela a seguir.

Resultados locais concluídos:

| Comando | Resultado |
|---|---|
| `npm ci --ignore-scripts --cache /tmp/kinetostory-npm-cache` | Passou; 146 pacotes, scripts desabilitados, lockfile sem alterações. A tentativa sem cache temporário falhou por rede/cache indisponível, conforme acima. |
| `npm test` | 106 testes: 104 aprovados, 0 falhos, 2 TODOs KIN-005 preservados para o PR #6/Sprint 01B. |
| `npm run smoke:kokoro -- --models-dir .local/kokoro --python /tmp/kinetostory-kokoro-venv/bin/python` | Passou sob seccomp; gerou nove WAVs Kokoro, dois MP4s H.264/AAC, dois SRTs, relatórios FFprobe e quatro capturas dos beats 1 e 2. Os MP4s pós-AAC mediram −15,00 LUFS e −2,49 dBTP cada. |
| `node --check` em `.js` e `.mjs` | Passou em todos os arquivos JavaScript e no preparador ESM. |
| `python -m py_compile scripts/kokoro_bridge.py scripts/run-offline.py` | Passou. |
| Parsing de `*.json` | Passou em schemas, fixtures e relatórios JSON no repositório (artifacts/modelos/cache excluídos da varredura). |
| `git diff --check` e `git diff --check --cached` | Passaram sem whitespace inválido; `package-lock.json` não mudou. |

O teste de frame que inicialmente falhou com `99 !== 100` foi atualizado após
a correção de arredondamento, e a suíte final acima foi executada depois da
alteração. Os dois TODOs conhecidos do SIDRA permanecem pendentes e não fazem
parte deste sprint.

## Limitações e riscos residuais

- Os valores da fixture são sintéticos. Este resultado não prova dados reais,
  fonte SIDRA ou a compatibilidade do PR #6.
- O smoke garante geração e validação técnica do sinal, não inteligibilidade
  ou qualidade editorial; nenhuma escuta humana foi feita nesta execução.
- O detector de silêncio/tom é uma heurística, não um reconhecedor de fala.
- O bloqueio de rede foi testado com seccomp em Linux; Windows não foi testado.
- A latência e RAM dependem de CPU, SO e runtime; a medição da CI representa
  somente o runner usado.
- A revisão de licença/comercial permanece bloqueadora para distribuição de
  binaries/modelos/vozes em um produto comercial.

## Rollback

Reverter o commit do Sprint 03B remove a bridge/provedor, a CLI `narrate`, o
contrato explícito de legenda por beat, o job de smoke real, o roadmap e a
documentação correspondente. As alterações ficam isoladas em um único PR e não
mudam o adaptador SIDRA, sistemas de produção nem arquivos de modelos. Artefatos
locais podem ser removidos separadamente; os arquivos de entrada não são
alterados. O renderer continua contendo o modo de áudio por beat necessário a
este fluxo, portanto retirar TTS não exige apagar a funcionalidade aprovada do
Sprint 03A.

## Correções finais do PR #13

### KIN-03B-01 — sintaxe da CI

A mensagem oficial da execução #43 confirmou que GitHub Actions rejeitou
`.github/workflows/ci.yml` na linha 106: o escalar sem aspas continha
`--only-binary=:all:` e não era YAML válido. O passo foi convertido para
`run: |`, mantendo os argumentos de `python -m pip install` integralmente.
O workflow completo foi validado com `actionlint` antes da publicação. A
execução #43 não iniciou jobs nem publicou artifacts; ela não é evidência de
falha de Node ou do Kokoro.

### KIN-03B-02 — normalização

O renderer agora mede os WAVs no primeiro passe e usa as medições no segundo.
O limite pré-AAC é −2,5 dBTP para deixar margem de codificação. A aceitação
continuou estrita no MP4 final pós-AAC: −14,5 LUFS alvo, intervalo
−15,5…−13,5 LUFS e máximo de −1,75 dBTP. `metadata.json` guarda as medições
efetivas, e o smoke falha se qualquer dos formatos ficar fora desses limites.
Na regeneração local desta revisão, ambos os MP4s mediram −15,00 LUFS e
−2,49 dBTP após AAC.

### KIN-03B-03 — proveniência

O manifesto genérico só recebe `synthetic_data_fixture: true` quando
`facts.json` declara explicitamente `classificacao_dados: "fixture_sintetica"`.
Fontes sem classificação mantêm o campo ausente. A fixture de teste declara a
classificação e o teste cobre também o caso genérico sem classificação.

### KIN-03B-04 — execução em CPU

A bridge cria `onnxruntime.InferenceSession` com somente
`CPUExecutionProvider`, consulta `session.get_providers()` e interrompe a
síntese se a sessão efetiva não confirmar exclusivamente esse provider. O
relatório registra a versão instalada via metadados da distribuição
`kokoro-onnx`; no runtime local verificado, essa versão é `0.6.1`. O wrapper é
criado com `Kokoro.from_session()` para usar a sessão que foi verificada, sem
abrir uma segunda sessão com providers implícitos.

### Evidência atualizada

Os artifacts locais desta revisão foram regenerados após as correções. Os
valores de loudness pós-AAC, o provider, versão instalada, bloqueio de rede,
capturas dos beats 1 e 2 e o inventário SHA-256 estão em
`.artifacts/sprint03b/evidence.json`, `EVIDENCIA.md` e nos relatórios de cada
MP4. O PR #13 aponta para o artifact Kokoro publicado no Actions, junto aos
artifacts de evidência Node 20 e Node 22. Ao revisar, confirme que o SHA do run
e dos artifacts corresponde ao HEAD atual do PR.
