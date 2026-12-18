# Sprint 03C — alinhamento de fala e karaoke local

Este relatório descreve a implementação proposta na branch
`codex/sprint-03c-word-alignment-karaoke`, baseada no commit
`d63430ed77f2e5f56b2e67fe810362ce09813913`. O PR permanece sujeito a revisão
independente. O PR #6 e a integração SIDRA não foram incorporados.

## Escopo entregue

- `faster-whisper` local com o modelo multilingual small e timestamps por palavra
  obtidos do áudio. Português é o idioma esperado, mas a chamada usa detecção
  automática (`language=None`); não há chamada a ASR remoto.
- O relatório separa `language_configured` do `language_detected`, registra
  `language_detection_independent: true` somente para a detecção automática e
  valida `language_probability` como número finito em `[0, 1]`. A probabilidade
  vem do detector interno do mesmo modelo, não de um classificador externo.
- Execução em CPU solicitada com quantização INT8. A sessão CTranslate2 real
  reporta `int8_float32` (pesos INT8 com ativações FP32); os relatórios guardam
  tanto o tipo solicitado quanto o efetivo.
- Alinhamento monotônico conservador da transcrição observada à narração já
  aprovada pelo gate factual. O texto ASR nunca é escrito no storyboard ou no
  SRT; cada fragmento de legenda é recortado literalmente de `naracao`.
- Verificação separada de texto, entidades, números, unidades, negação, idioma,
  confiança e tempos. A vírgula decimal, o `%` e outros componentes podem ser
  retornados pelo ASR em tokens separados; eles só são agrupados em um fragmento
  quando compartilham seus spans medidos. O fragmento usa o início e o fim
  observados do conjunto, sem interpolação ou redistribuição de timestamps.
- Destaque temporizado por fragmento via ASS sobre a legenda original. O SRT
  permanece integral e por beat; não se fabricam timestamps para SRT por palavra.
- Pipeline explícito Kokoro → WAV por beat → FFprobe → faster-whisper → gate de
  alinhamento → storyboard derivado → MP4 9:16 e 16:9. Os modos silencioso,
  áudio fornecido e narração Kokoro sem karaoke continuam disponíveis.
- Hashes SHA-256 do WAV, texto, tempos e relatório; o renderer rejeita áudio,
  texto, tempos ou relatórios alterados após o alinhamento.
- Preparação explícita, revisão imutável do modelo, checagem de tamanho/hash e
  inferência local sem download implícito. CI prepara modelos antes de aplicar
  seccomp; pesos não são enviados ao artifact.

## Contrato e política de rejeição

O schema mantém `naracao` como texto editorial de origem. No modo `karaoke`,
`palavras[]` contém `{t, s, e}`; `t` é um fragmento literal e ordenado da
narração, e `s`/`e` vêm do timestamp do faster-whisper. Números por extenso e em
algarismos só correspondem quando o parser numérico do projeto prova a mesma
quantidade e unidade. O ano temporal também precisa manter o mesmo papel.

O gate rejeita fala ausente, idioma não confirmado, confiança abaixo de 0,20,
probabilidade de português abaixo de 0,55, duração inválida, spans fora de
ordem, quantidade/unidade diferente, inserção, omissão, troca de entidade ou
texto que não possa ser reconstruído do original. Uma transcrição plausível
não é prova suficiente de equivalência. Não há tolerância editorial nem modo
figurativo neste contrato.

### Política de unidade e normalização lexical

No alinhador, `%` e as formas suportadas de “por cento” têm unidade `percent`;
ausência de unidade é representada como `none` e não equivale a percentual.
Marcadores explícitos prevalecem sobre inferência contextual. A unidade
permilagem (`‰`/“por mil”) é identificada, mas rejeitada como não suportada;
unidades desconhecidas, sinais numéricos explícitos e sufixos como `°C`, `°F`,
`kg` ou moeda também falham fechados. O parser factual compartilhado não foi
alterado para implementar essa política.

A normalização lexical remove diferenças de caixa e pontuação de borda, mas
preserva diacríticos; assim, “pode” e “pôde”, “avó” e “avo”, e nomes com/sem
acento não se tornam equivalentes. A normalização numérica continua separada e
reconhece o subconjunto português aprovado, como “três” ↔ `3`.

## Reprodução da auditoria independente

Antes da correção, as funções puras do HEAD `7c4184ab9c58c9e4e465c81f668df8e4b1bc0416`
aceitaram indevidamente as cinco combinações de `%`/`‰`, ausência de unidade,
`°C`/`°F` e ausência de temperatura descritas na revisão 6051895305. Também
aceitaram “A pessoa pode sair.” versus “A pessoa pôde sair.” e aceitavam uma
chamada ao alinhador sem qualquer evidência de idioma, preenchendo
`language='pt'` e probabilidade `1` por default.

Após a correção, as combinações de permilagem e temperatura retornam
`UNSUPPORTED_NUMERIC_UNIT`; sinal explícito retorna
`UNSUPPORTED_NUMERIC_SYMBOL`; ausência de unidade e percentual produzem chaves
distintas; diferenças lexicais semanticamente relevantes retornam
`TRANSCRIPT_MISMATCH`. O idioma é detectado automaticamente pelo faster-whisper
com `language=None`; o idioma configurado continua registrado separadamente.

As tolerâncias de 40 ms no limite do áudio e de centésimo de segundo no formato
ASS servem somente para conversão de precisão/container. O renderer arredonda o
início para dentro do intervalo e o fim para dentro; intervalos que não caibam
na precisão do ASS são rejeitados.

## Instalação e uso

Requer Node.js 20 ou 22, Python 3.12, FFmpeg/FFprobe, as dependências locais de
Kokoro e faster-whisper, e os dois modelos previamente preparados. Exemplo em
Linux x86_64:

```bash
python3 -m venv .venv-kokoro
python3 -m venv .venv-asr
. .venv-kokoro/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r requirements-kokoro.lock
deactivate
. .venv-asr/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r requirements-asr.lock
deactivate
npm ci --ignore-scripts
npm run prepare:kokoro -- --models-dir .local/kokoro
npm run prepare:asr -- --models-dir .local/faster-whisper-small
npm run narrate -- \
  --facts caminho/facts.json \
  --storyboard caminho/storyboard.json \
  --models-dir .local/kokoro \
  --output-dir .artifacts/narracao-karaoke \
  --voice pm_santa \
  --karaoke \
  --asr-models-dir .local/faster-whisper-small \
  --python .venv-kokoro/bin/python \
  --asr-python .venv-asr/bin/python
```

A preparação usa rede para baixar os arquivos fixados e validar seus hashes. A
síntese, transcrição e renderização não dependem de rede. Para comprovar isso em
Linux, o smoke exige o runner seccomp e valida uma tentativa de socket negada:

```bash
python scripts/run-offline.py npm run smoke:karaoke -- \
  --kokoro-models-dir .local/kokoro \
  --asr-models-dir .local/faster-whisper-small \
  --kokoro-python .venv-kokoro/bin/python \
  --asr-python .venv-asr/bin/python
```

`run-offline.py` bloqueia abertura/conexão de sockets nos processos filhos. A
execução só é chamada offline quando o filtro é instalado e a sonda recebe
`EPERM`. O smoke produz dados sintéticos claramente identificados; não são
estatísticas oficiais nem uma avaliação perceptual de voz.

### Windows

Este PR não valida nem declara suporte Windows. O lock ASR atual contém hashes
somente das wheels de Python 3.12 para Linux x86_64, e a prova de isolamento de
rede usa seccomp, disponível apenas em Linux. Portanto, não instale o ASR no
Windows a partir desse lock nem interprete `run-offline.py` como proteção
Windows. Para habilitá-lo será necessário gerar e revisar um lock de wheels
Windows com hashes, confirmar execução CTranslate2 em CPU e caminhos de modelo,
adicionar um bloqueio de rede específico do Windows e executar o smoke real no
Windows. Até essa validação, o fluxo desta branch é suportado apenas no ambiente
Linux x86_64 descrito acima.

## Modelo, dependências e licenças

| Componente | Fixação desta branch | Observação de licença/proveniência |
|---|---|---|
| faster-whisper | 1.2.1 | MIT no repositório upstream |
| CTranslate2 | 4.9.1 | MIT |
| Systran/faster-whisper-small | revisão imutável `536b0662742c02347bc0e980a01041f333bce120` | model card do repositório declara MIT; arquivos e hashes estão no script de preparação/manifesto |
| PyAV | 16.1.0 | BSD-3-Clause nos metadados do wheel |
| ONNX Runtime | 1.32.0 | MIT; usado também pelo Kokoro existente |
| tokenizers | 0.23.3 | o wheel identifica o classificador Apache License; conferir o notice completo na distribuição |
| Kokoro, modelo e vozes | conforme Sprint 03B | permanecem com as dependências e licenças descritas em `SPRINT-03B-KOKORO-TTS.md` |

O lock `requirements-asr.lock` contém hashes para wheels de Python 3.12 em
Linux x86_64. Não afirma suporte de instalação a outras plataformas. A revisão
do modelo reconhece português multilingual. Este PR não concede licença de
redistribuição comercial dos pesos, vozes, wheels ou executáveis FFmpeg; uma
distribuição comercial exige revisão das licenças/notices de todo o conjunto e
dos componentes FFmpeg empacotados pelo wheel PyAV. Pesos não são versionados
nem incluídos nos artifacts.

## Desempenho observado

Execução local real em Linux x86_64, Python 3.12, CPU, Kokoro `pm_santa`, três
beats sintéticos com WAVs reais gerados pelo modelo:

| Medição | Valor observado |
|---|---:|
| Arquivos do modelo ASR | 486.212.372 bytes (~464 MiB) |
| Pasta de modelos Kokoro | 353.719.767 bytes (~337 MiB) |
| Ambiente Python ASR instalado | 412.509.930 bytes (~393 MiB) |
| Ambiente Python Kokoro instalado | 180.743.644 bytes (~172 MiB) |
| Total local de modelos e dois ambientes Python | 1.433.186.421 bytes (~1,34 GiB) |
| Kokoro: síntese dos 3 WAVs | 10,19 s |
| faster-whisper: carregamento do modelo | 1,45 s |
| faster-whisper: transcrição dos 3 beats, antes da correção 03C | 8,01 s |
| faster-whisper: pico RSS do processo, antes da correção 03C | 871.223.296 bytes (~831 MiB) |
| Kokoro: pico RSS do processo, antes da correção 03C | 570.335.232 bytes (~544 MiB) |
| RAM de pico pode somar ambos? | Os subprocessos são sequenciais; o maior pico isolado medido foi o ASR (~831 MiB), além de Node, FFmpeg e sistema. |

Esses tempos e RSS descrevem este host e esta fixture. Não são SLA nem previsão
de desempenho em hardware de usuários; a CI publicará as medidas do runner em
seu próprio `evidence.json`.

Na execução CI #48, no runner Linux x86_64, o smoke ASR reportou 7,44 s para o
fluxo real de três beats e pico RSS de 909.885.440 bytes (~868 MiB). Esse valor
é do processo ASR medido pelo smoke, não inclui o consumo total simultâneo do
job, FFmpeg ou sistema operacional.

Na execução local posterior às correções da auditoria 6051895305, o smoke
`smoke:karaoke` real/offline foi concluído em Linux x86_64 com Kokoro 0.6.1,
faster-whisper 1.2.1 e CTranslate2 4.9.1. Os três WAVs foram gerados novamente;
o faster-whisper carregou o modelo em 1,18 s, transcreveu os três beats em
13,82 s e mediu pico RSS de 870.346.752 bytes (~830 MiB). Kokoro mediu
9,67 s de síntese e pico RSS de 565.190.656 bytes (~539 MiB). O runtime ASR
confirmou CPU `int8_float32` com `int8` solicitado. O faster-whisper foi
chamado com detecção automática (`language=None`) e retornou idioma detectado
e probabilidade finita; o valor é saída do detector de idioma integrado ao
mesmo modelo, não confirmação por classificador externo. O seccomp bloqueou a
sonda de socket com `EPERM`. Esses resultados são medições desta execução
local e não substituem as métricas do runner CI no HEAD final.

No mesmo smoke final, a análise loudnorm do MP4 final pós-AAC mediu
`input_i = −15,03 LUFS` e `input_tp = −2,48 dBTP`. O relatório do filtro da
segunda passagem também registrou `output_i = −14,69 LUFS` e
`output_tp = −2,02 dBTP`; esses campos são saídas do filtro, não a leitura do
arquivo final. Os valores medidos do MP4 final ficaram dentro dos limites
preservados. Os dois MP4s foram
verificados em FFprobe, e as seis capturas confirmaram pixels de destaque
temporal para beats 1 e 2 nos dois formatos.

## Evidências e validação

O artifact do job `asr-karaoke-real-offline` inclui três WAVs, os dois MP4s,
SRTs, storyboard derivado, relatórios FFprobe, relatórios brutos de alinhamento,
capturas PNG em timestamps diferentes, medição de pixels destacados e
`evidence.json`. O modelo não faz parte do artifact. A CI mantém também os jobs
de regressão em Node 20/22 e de Kokoro offline em CPU.

A execução CI #47 concluiu com sucesso os jobs Kokoro offline e ASR/karaoke
offline, incluindo publicação dos respectivos artifacts. Os jobs Node 20/22
encontraram uma asserção de pixel posicionada 2 ms antes do início de um
fragmento, mas ainda dentro do intervalo medido do fragmento anterior; o
arredondamento de quadros a 25 fps tornava o resultado dependente do runner.
O teste foi corrigido para amostrar o ponto médio do vão sem fala entre os
intervalos observados, mantendo as verificações de destaque durante cada
intervalo e de ausência de destaque entre e após os intervalos. A CI do commit
que contém essa regressão corrigida passou nos quatro jobs em Node 20, Node 22,
Kokoro offline e ASR/karaoke offline. A execução associada ao HEAD mais recente
do PR continua sendo a referência final de CI.

Na execução local em seccomp, os três beats foram transcritos de áudio Kokoro
real em português, aceitos pelo alinhador sem substituir o texto original e
renderizados nos dois formatos. O FFprobe encontrou H.264 720×1280/1280×720,
25 fps e AAC estéreo 48 kHz. A análise loudnorm do MP4 final pós-AAC mediu
`input_i = −15,01 LUFS` e `input_tp = −2,30 dBTP`; o relatório do filtro da
segunda passagem também apresenta `output_i = −14,72 LUFS` e
`output_tp = −1,93 dBTP`, que não são as leituras do arquivo final. Os critérios permanecem −15,5 a −13,5
LUFS e máximo −1,75 dBTP.

O teste real rejeitou alterações deliberadas de número, entidade e unidade
usando as mesmas palavras/timestamps observados do ASR. As seis capturas foram
conferidas com leitura RGB: o texto numérico e o fragmento final aparecem
destacados em 9:16 e 16:9, e os quadros mudam entre os dois spans medidos.
`evidence.json` guarda os caminhos e o número de pixels observados. A fixture
e todos os valores são sintéticos. Não houve escuta humana; a evidência prova
execução e integridade técnica, não qualidade natural da pronúncia.

Na reprodução da revisão, o HEAD auditado aceitou todos os cinco pares de
unidades incorretos (%/‰, unidade ausente/‰, °C/°F e temperatura/unidade
ausente), além de `pode`/`pôde`; a chamada sem evidência também recebia
português e probabilidade 1 por default. Após a correção, os testes de regressão
rejeitam esses casos, preservam equivalências numéricas suportadas e exigem
metadados de detecção automática explícitos. A suíte completa executada
localmente antes da última regressão reportou 128 testes: 126 aprovados, 0
falhos e 2 TODOs KIN-005 preservados. Depois, também foi reproduzido no HEAD
local o alerta sobre texto não numérico incorporado ao token numérico:
`Covid-19` versus `HIV-19` era aceito porque o restante do token era consumido
junto com o número; o caso `R$28` já falhava como unidade incompatível. O
alinhador agora rejeita caracteres alfanuméricos ou símbolos fora da ocorrência
numérica em vez de descartá-los. A suíte completa final reportou 129 testes:
127 aprovados, 0 falhos e os mesmos 2 TODOs KIN-005. As regressões ficam em
`tests/alignment.test.js`; o contrato de idioma e limites de probabilidade estão
em `tests/asr.test.js`.

Uma incompatibilidade reproduzida foi PyAV 19.0.2 removendo o parâmetro
`metadata_errors` que faster-whisper 1.2.1 fornece a `av.open`. Com PyAV 19 a
transcrição falhava antes de ler o WAV. O lock agora fixa PyAV 16.1.0, validado
com transcrição real. Sob seccomp, uma biblioteca nativa também escreveu uma
mensagem UCX na saída padrão, quebrando o protocolo JSON da bridge. A bridge
isola diagnósticos nativos em stderr; o JSON retorna limpo e o teste offline
confirma os três beats.

## Limitações e riscos residuais

- O modelo é ASR, não um alinhador forçado. Alinhamento estrito pode rejeitar
  narração legítima por pronúncia, segmentação, sotaque, homófonos ou ruído. No
  teste, `Amapá tem` foi reconhecido como “A mapata”; essa versão da fixture foi
  deliberadamente rejeitada. A fixture aprovada usa texto que o ASR local
  efetivamente reconheceu. O gate não tenta corrigir ortografia ou nomes de
  entidades.
- Números por extenso complexos e formatos desconhecidos falham fechados; a
  interpretação reutiliza o subconjunto numérico e o locale `pt-BR` do projeto.
- Os tempos são spans de palavras do faster-whisper. Quando números compostos
  são divididos em subwords, o fragmento agrega o primeiro início e o último
  fim observados; a precisão é de frase/fragmento, não fonema ou karaoke
  fonético. Não há ASR de alinhamento forçado, VAD editorial, ASR alternativo,
  revisão humana ou intervenção manual.
- A detecção de idioma e sua probabilidade são produzidas pelo próprio
  faster-whisper em modo automático, sem idioma forçado. A independência
  registrada significa que a identificação não foi condicionada pelo idioma
  esperado; não significa uma segunda medição por outro modelo/classificador.
  A confiança mínima é política
  conservadora, não garantia estatística de correção semântica. O tamanho e os
  testes deste PR não provam cobertura integral de línguas, vozes, arquivos e
  combinações numéricas.
- A revisão de wheels e model card é preliminar. Redistribuição, licenças
  combinadas do FFmpeg/PyAV e uso comercial precisam de aprovação jurídica.
- Foram validados Linux x86_64, Python 3.12 e CPU. Windows, macOS, ARM, outros
  formatos de áudio e aceleração GPU não foram aprovados por esta evidência.
- Os arquivos brutos do ASR guardam transcrição de diagnóstico; eles podem
  conter conteúdo de voz. A aplicação os mantém no diretório local de saída;
  o artifact da CI contém apenas fala sintética.

## Rollback

Reverter o commit do Sprint 03C remove o provedor ASR, o alinhador, a opção
`--karaoke`, o schema/metadados associados e o job de CI/artifacts do Sprint
03C. Não há migração persistente, serviço ou alteração de produção. Os modos
silencioso, áudio fornecido e narração sem karaoke continuam no commit-base e
podem ser restaurados revertendo a única alteração do PR. Os modelos e artifacts
locais podem ser removidos separadamente pelo operador; não fazem parte do Git.

## Critério de revisão

**GO para nova revisão técnica** quando actionlint, os testes determinísticos,
Node 20/22 e os dois jobs reais offline passarem no mesmo HEAD, e o artifact
preservar MP4/WAV/SRT/FFprobe/capturas/alinhamentos. **NO-GO para merge** se
qualquer execução real falhar, se a sessão não provar CPU/INT8 ou rede bloqueada,
se o texto ASR substituir a fonte, se um caso adversarial for aceito ou se a CI
não publicar as evidências. A aprovação de merge continua com o proprietário
após auditoria independente.

## Fechamento semântico — revisão 6057819932 (25/11/2026)

### Reprodução no HEAD auditado

Antes da correção, executei as funções puras do alinhador no HEAD
`5f868cf37cfa9772db584bb5b6985954fc7290fd` com spans sintéticos válidos e
confiança ASR de 0,98. O resultado foi `ACCEPTED` para os seis exemplos da
revisão: sinal `-`, sinal `+`, `~`, operador `<`, operador `≤` e `%` duplicado.
O par `9007199254740992`/`9007199254740993` também foi aceito nas duas direções,
porque ambos eram convertidos à mesma chave `Number`.
Durante a mesma inspeção, também reproduzi uma colisão entre as razões
`999999999 em cada 1000000000` e `999999998 em cada 999999999`: as divisões
retornavam o mesmo `Number`, e o alinhador aceitava a troca.

### Política de símbolos

`cleanSpeechToken()` agora remove somente a pontuação editorial explicitamente
permitida: ponto, vírgula, ponto e vírgula, dois-pontos, exclamação, interrogação,
reticências, aspas e delimitadores editoriais. A remoção não é aplicada a sinais,
operadores, marcadores de unidade ou símbolos arbitrários. Travessões separados
podem atuar como pontuação editorial quando não ligam dois valores; um hífen
ASCII isolado e travessões ligados diretamente a um número falham fechados.
Pontuação desconhecida preserva sua diferença lexical ou gera
`UNSUPPORTED_NUMERIC_SYMBOL`; unidades desconhecidas continuam rejeitadas.

Os limites de cada ocorrência numérica também são examinados. Assim, caracteres
como `-`, `+`, `~`, `<`, `≤`, `≈`, `±`, `×`, `÷`, sinais Unicode e símbolos
duplicados não podem desaparecer ao redor de um número. O símbolo de percentual
fullwidth `％` é uma forma Unicode de compatibilidade normalizada para `%` e só
é aceito quando consumido como a mesma unidade percentual suportada; `‰` e
duplicações continuam rejeitados. A pontuação editorial legítima e as
equivalências numéricas já aprovadas permanecem cobertas por testes positivos.

As regressões parametrizadas exercitam os símbolos em ambos os sentidos da
comparação, inclusive o texto integral `O valor foi 8.` versus as versões com
sinal/operação, `A taxa foi 8%` versus `A taxa foi 8% %`, operadores prefixados e
sufixados, variantes Unicode e tokens ASR separados ou agrupados.

### Política de precisão numérica

Inteiros são comparados com o texto de dígitos convertido a `BigInt`; a chave
`Number` só é criada quando a conversão é exata e está dentro do intervalo seguro
de JavaScript. Decimais com mais de 15 algarismos significativos são rejeitados
conservadoramente antes de formar uma chave. Componentes inteiros em algarismos
de razões também são validados. Razões suportadas usam uma fração reduzida com
inteiros `BigInt` na chave semântica, evitando a divisão em ponto flutuante; as
representações em algarismos e por extenso mantêm a equivalência quando os
operandos são comprovados. O erro `UNSAFE_NUMERIC_PRECISION` explica a rejeição.
Inteiros seguros e decimais com precisão suportada continuam alinháveis. Essa
política é local a `src/alignment.js`; `data-sources/numeric.js` e o parser
factual compartilhado não foram alterados. Ela não reivindica precisão
arbitrária; valores fora do limite falham em vez de serem arredondados.

### Regressões e validação desta correção

- `tests/alignment.test.js`: quatro testes novos cobrem rejeição de símbolos e
  segmentações, pontuação editorial/unidades legítimas, colisões inteiras e
  decimais, colisões de razões, e valores dentro do intervalo seguro.
- `npm test`: 133 testes, 131 aprovados, 0 falhos e os dois TODOs KIN-005
  preservados. As exceções reportadas no fim da saída são apenas os dois TODOs
  SIDRA intencionais.
- `actionlint`, `node --check` em todos os JavaScript, `py_compile`, parsing dos
  JSONs e `git diff --check`: aprovados localmente.
- Smoke real/offline posterior à correção: seccomp bloqueou socket com `EPERM`;
  Kokoro ONNX 0.6.1 usou `CPUExecutionProvider` e gerou 3 WAVs em 10,29 s
  (pico RSS 570.269.696 bytes). faster-whisper 1.2.1 / CTranslate2 4.9.1 usou
  CPU `int8_float32`, carregou o modelo em 1,19 s e transcreveu em 13,82 s
  (pico RSS 869.539.840 bytes). Foram gerados MP4s 720×1280 e 1280×720, SRTs,
  relatórios FFprobe/alinhamento e seis capturas verificadas por pixels. A
  análise loudnorm do MP4 final pós-AAC registrou `input_i = −14,70 LUFS` e
  `input_tp = −1,98 dBTP`, dentro dos limites preservados. O relatório da segunda
  passagem contém campos `output_i/output_tp`, que não substituem essa medição do
  MP4. O smoke também voltou a rejeitar alterações de valor,
  entidade e unidade.

A CI de cada HEAD do PR executa os jobs Node 20, Node 22, Kokoro offline e
ASR/karaoke offline e publica artifacts com WAVs, MP4s, SRTs, FFprobe,
alinhamentos e capturas. O estado e os links dos artifacts do HEAD final ficam
registrados nas verificações do PR #15. A CI anterior foi #51 no SHA
`5f868cf37cfa9772db584bb5b6985954fc7290fd`; seus resultados não são apresentados
como aprovação do SHA desta correção.

### Limitações remanescentes

O gate ainda pode rejeitar pontuação ou símbolos textuais legítimos quando não
há contexto suficiente para distingui-los de um operador; essa decisão
conservadora exige revisão editorial. Valores decimais com mais de 15 dígitos
significativos e inteiros fora do intervalo seguro não são alinhados por este
parser. Não houve mudança ao gate factual, aos modos de áudio/silencioso, ao
modelo, às dependências, ao idioma automático, aos timestamps ou ao renderer.
O PR #6 segue fora deste trabalho. Não houve merge, release ou deploy.

## Fechamento semântico — revisão 6062962913 (25/11/2026)

### Reprodução no HEAD auditado

Antes da correção, as funções do alinhador em `3ed3940b9057088e4bbdd5e7e90fad717c8b1336`
aceitaram nos dois sentidos os quatro grupos apontados: `82` ↔ `8²`, `8` ↔
`<9> 8`, `8` ↔ `– 8` e `8%` ↔ `8` no contexto de “taxa”. Nos três primeiros,
`normalizarTextoNumerico()` aplicava NFKC ou removia conteúdo entre sinais
angulares antes da comparação. No último, a unidade percentual inferida do
contexto fazia a unidade ausente parecer igual à unidade explícita.

### Preflight bruto e normalizações permitidas

O alinhador agora inspeciona a narração original antes de tokenização ou
normalização e inspeciona também a transcrição ASR bruta reconstruída a partir
dos tokens, antes de qualquer divisão ou limpeza. O conteúdo lexical passa por
NFC. A camada numérica só permite equivalências de compatibilidade explicitamente
listadas: dígitos decimais fullwidth, percentual fullwidth e alguns espaços
Unicode documentados; dígitos árabe-índicos permanecem permitidos por terem
mapeamento explícito no parser existente. Outras diferenças NFKC, operadores,
símbolos matemáticos, markup e entidades HTML/XML falham com
`UNSUPPORTED_NUMERIC_SYMBOL` antes que o parser possa apagá-los ou convertê-los.

Essa verificação é local ao alinhador; o parser factual compartilhado em
`data-sources/numeric.js` não foi alterado. As capturas ainda são produzidas
somente a partir do texto original aprovado.

### Unidades explícitas

Cada unidade numérica carrega a origem da informação: associação direta ao texto
ou inferência contextual. A chave semântica inclui essa distinção. Assim, um
percentual explícito não pode desaparecer quando o ASR omite `%` e o contexto
“taxa” sugeriria percentual. `8%` continua equivalente a “oito por cento”, pois
ambas as expressões indicam a unidade diretamente. Alegações sem unidade podem
continuar alinhadas quando ambas as versões a omitem no mesmo contexto.

### Regressões e validação local

- Três testes de regressão novos cobrem, em ambos os sentidos, expoentes,
  sobrescritos/subscritos, caracteres circulados, sinais Unicode, operadores,
  markup HTML/Markdown e entidades codificadas; o caso adversarial também é
  repetido como uma palavra ASR, tokens separados por espaço e tokens divididos
  por caractere.
- Testes positivos preservam NFC, pontuação editorial, dígitos fullwidth e
  percentual fullwidth explicitamente autorizados. A regressão de unidade testa
  `%` omitido em ambos os sentidos, unidades em tokens ASR separados e a
  equivalência legítima entre `8%` e “oito por cento”.
- `npm test`: 136 testes, 134 aprovados, 0 falhos e os dois TODOs KIN-005
  preservados.
- `actionlint` 1.7.7, sintaxe JavaScript, sintaxe Python, parsing de 49 arquivos
  JSON, `git diff --check` e verificação de whitespace dos arquivos alterados:
  aprovados localmente.
- CI #54 no commit `ce5497556320e363d3e573d3cdd6cb1e379b29bf`: quatro jobs
  aprovados (Node 20, Node 22, Kokoro CPU offline e ASR/karaoke offline). Os
  logs Node 20/22 confirmam 136 testes, 134 pass, 0 fail e 2 TODO KIN-005.
  O update documental deste relatório será seguido por nova execução no HEAD
  final; seu resultado e artifacts finais aparecem nos checks e na descrição do
  PR #15.
- O artifact ASR real contém três WAVs Kokoro, três relatórios de alinhamento,
  dois SRTs, MP4s 9:16 e 16:9, FFprobe e seis capturas. A evidência registra
  seccomp bloqueando sockets (`socket_errno=1`), Kokoro `CPUExecutionProvider`,
  faster-whisper `int8_float32`, transcrição em 9,41 s e pico RSS de 703.643.648
  bytes. Os valores do MP4 final após AAC são `input_i = −15,01 LUFS` e
  `input_tp = −2,45 dBTP`; os campos do filtro da segunda passagem são
  `output_i = −14,69 LUFS` e `output_tp = −2,02 dBTP`.
- O artifact Kokoro contém nove WAVs reais (três vozes PT-BR, três beats cada),
  MP4s, SRTs, medições FFprobe, capturas e manifests. Nenhum peso de modelo é
  incluído nos artifacts.

Links do run #54 (os artifacts expiram em 9 de dezembro de 2026):

- [CI #54 — SHA `ce54975`](https://github.com/aiinfinitus/Kinetostory/actions/runs/45682394418)
- [ASR/karaoke offline — WAV, MP4, SRT, FFprobe, alinhamento e capturas](https://github.com/aiinfinitus/Kinetostory/actions/runs/45682394418/artifacts/15054767722)
- [Kokoro offline — três vozes e MP4s](https://github.com/aiinfinitus/Kinetostory/actions/runs/45682394418/artifacts/15055376365)
- [Evidências Node 20](https://github.com/aiinfinitus/Kinetostory/actions/runs/45682394418/artifacts/15055441249)
- [Evidências Node 22](https://github.com/aiinfinitus/Kinetostory/actions/runs/45682394418/artifacts/15054273055)

### Métricas de loudness

Neste relatório, `input_i` e `input_tp` identificam a medição loudnorm do MP4
final após AAC. `output_i` e `output_tp` são campos de saída do filtro/segunda
passagem e não são apresentados como medição direta do arquivo final. Essa
nomenclatura foi corrigida também nos registros de smoke anteriores.

### Escopo preservado e riscos

Não foram alterados TTS, ASR, modelos, dependências, renderizador, geração de
áudio, legendas, loudness, modos de renderização nem o gate factual. A allowlist
é intencionalmente conservadora: textos com símbolos, marcação ou caracteres de
compatibilidade legítimos fora das equivalências declaradas podem ser rejeitados
e exigem revisão editorial. O PR #6 segue fora deste trabalho. Não houve merge,
release ou deploy.
