# Kinetostory — Auditoria técnica inicial

**Data:** 22/11/2026  
**Objeto:** `kinetostory-PARA-DEVIN.zip`  
**SHA-256 do ZIP original:** `e19a8ab1caef575c0398b5fec3ec402b38a2a2a6ecb84ad4e893afffe4c767d8`  
**Método:** inspeção estática, extração com verificação de caminhos, checagem de sintaxe e JSON, revisão dos contratos e documentação, execução isolada de testes, testes negativos do validador, conferência de arquivos rastreados com o HEAD do Git bundle, análise básica de padrões de segredo. Não houve publicação no GitHub, alteração de produção ou renderização MP4.

## 1. Veredito executivo

**APROVAR a continuidade do projeto como base de engenharia; NÃO APROVAR a liberação como MVP, produto comercial ou fonte de dados inteiramente validada neste estado.**

O pacote contém documentação, dois contratos JSON Schema, prompts, quatro módulos JS em `data-sources/`, templates visuais de referência, dados de 27 UFs e dois arquivos de testes. Ele **não contém** `src/cli.js`, `src/server/`, os agentes LLM/TTS, um renderizador orquestrado, empacotamento Windows ou um produto funcional de ponta a ponta. O `README.md` reconhece expressamente esse estado.

O motor visual de um vídeo anterior de 36 segundos é descrito como comprovado na documentação, mas **o MP4 e o ambiente original não estão neste ZIP**. O sucesso anterior não foi reproduzido na presente auditoria.

## 2. Inventário e rastreabilidade

- Pacote externo: 40 entradas ZIP (incluindo pastas); 28 arquivos extraídos.
- `git-history.bundle`: HEAD `87c1784b3a4c67918a8fa7adaed0707909a1747c`, branch `master`, com 11 commits; 27 arquivos rastreados no HEAD. Todos os 27 coincidem byte a byte com o ZIP extraído.
- Existe um segundo ZIP em `entrega/kinetostory-PARA-DEVIN.zip`, que contém um terceiro ZIP com o nome histórico `canal-dark-PARA-DEVIN.zip` e outro bundle Git; são artefatos de transporte redundantes e **não devem entrar na raiz do novo repositório**.
- Dados visuais de referência: 27 features GeoJSON com 27 siglas distintas, polígonos e multipolígonos, valores `pct` de 11,2 a 31,8; percentuais conferidos matematicamente com `domic/total` dentro do arredondamento. Isso **não substitui** conferir as fontes oficiais originais.
- Não há arquivo `LICENSE` com termos jurídicos do projeto, nem CI (`.github/workflows/`).

## 3. Testes efetivamente executados

| Verificação | Resultado | Alcance/limite |
|---|---|---|
| `node --test tests/validator.test.js` | **8/8 PASS** | Exercita os casos previstos, não todas as entradas adversariais |
| `npm test` | **FAIL no ambiente** | 8 testes passam; arquivo de 5 testes geométricos não carrega `d3-geo` (dependências ausentes) |
| `npm ci --offline --ignore-scripts` | **FAIL** | Pacote npm não estava disponível no cache local |
| `npm ci --ignore-scripts --omit=optional` | **FAIL** | npm apresentou `Exit handler never called!`; a instalação não pôde ser certificada neste ambiente |
| `node --check` em 7 arquivos JS | **7/7 PASS** | Somente sintaxe, não integração |
| Parse JSON: schemas, package, lock, config e tópicos | **7/7 PASS** | Somente JSON sintaticamente válido, não JSON Schema completo |
| Integridade ZIP vs bundle HEAD | **27/27 MATCH** | Correspondência de bytes com HEAD do bundle |
| Checagem estática de padrões de credenciais | **0 ocorrências** | Padrões comuns; não equivale a auditoria abrangente de segredos |
| Render completo com áudio, legendas e MP4 | **NÃO EXECUTÁVEL** | Pipeline ainda não foi implementado |

**Nota importante:** a frase `13/13 passando` na documentação é uma afirmação histórica; **não foi verificada nesta auditoria**. O diagnóstico `npm test` não é uma reprovação lógica dos cinco testes de geometria: eles simplesmente não conseguiram carregar sua dependência.

## 4. Achados priorizados

### KIN-001 — CRÍTICO — Validador aceita dados inventados ou atribuídos à entidade errada

**Arquivo:** `data-sources/validator.js`.

Reprodução executada:
- Com `facts.json` sem 99, a narração `O dado oficial é 99% em casa.` retornou `ok: true`.
- A narração `A taxa foi de 50%.` retornou `ok: true` apesar de 50 não existir nos fatos.
- `São cinquenta por cento.` também foi aceita porque números por extenso não são interpretados.
- Tendo apenas `Amapá = 28,1` e `RS = 18,3`, a frase `Amapá tem 18,3% de mortes em casa.` foi aceita: o código procura o valor em **qualquer fato**, sem verificar a correspondência com a entidade.
- Um storyboard com `numero: 987654321`, `numero_formatado: 987.654.321` e um gráfico de valor `99999` foi aceito quando a narração continha um número permitido. `numero` e `graficos[].value` não passam pelo validador.

**Impacto:** invalida a garantia de rastreabilidade de todo número exibido/falado no vídeo, o principal diferencial do produto. Não permitir release antes de corrigir.

**Correção proposta:** contrato de referências de fatos explícitas por beat (`fact_id`, `metric_id`, `source_ref`, valores derivados declarados), validação semântica do texto e de TODOS os campos visuais, percentuais e valores por extenso, distinção de expressões retóricas, testes de adulteração, entidade e unidade. Rejeitar alegações não rastreáveis, mantendo trilha de evidência. Idealmente exigir revisão humana antes da publicação.

### KIN-002 — ALTO — Validador bloqueia o ano legítimo do tema

**Arquivo:** `data-sources/validator.js`.

**Reprodução:** com `facts.metadados.ano = "2024"`, a narração `Em 2024 os óbitos cresceram.` retornou `ok: false` porque o validador procura `2024` apenas entre valores numéricos dos fatos e estatísticas (min/max/média/total), não entre campos temporais.

**Impacto:** um roteiro legítimo pode falhar no uso normal da própria tabela exemplar. **Correção:** tratar ano, período, data, ranking e unidade com regras semânticas próprias, não como métricas.

### KIN-003 — ALTO — Aplicação e pipeline de render ainda não existem

**Evidência:** o `package.json` aponta para `src/server/index.js` e `src/cli.js`; ambos inexistentes. Não existem `src/agents/`, gerador final de `index.html`, arquivos de áudio por beat, alinhamento com Whisper, nem etapas verificáveis de HyperFrames e ffmpeg. A integração visual não consome ainda `storyboard.json` e `facts.json` automaticamente.

**Correção:** implementar incrementalmente os módulos previstos no briefing, demonstrando cada etapa com fixture real e contratos testáveis. Começar com um render vertical que usa dados fixos e só depois acoplar IA, evitando desenvolver todo o pipeline sem uma prova de integração.

### KIN-004 — ALTO — Promessa de modo offline contradita por dependências online

**Evidências:** `README.md`, `keys.example.json`, `docs/BRIEF-DEVIN.md` e os templates HTML. `edge-tts` é um cliente de serviço **online** da Microsoft (sem chave não significa offline). Os templates carregam GSAP/D3 por `https://cdn.jsdelivr.net`, contrariando o requisito de render determinístico sem rede. Os arquivos de fontes locais exigidos na C16 não estão incluídos. Kokoro local é citado, mas não está integrado.

**Correção:** para **offline de verdade**, adotar Kokoro ONNX (ou TTS local equivalente), empacotar fontes e bibliotecas em versões controladas e pré-baixar/cachear dados de entrada. Nomear o modo Edge TTS como `online_sem_chave`, sujeito a conectividade e termos de uso. Provar um build offline com rede bloqueada.

**Verificação externa:** [README original de edge-tts](https://github.com/rany2/edge-tts/blob/master/README.md); [documentação do HyperFrames](https://hyperframes.app/docs/3-guides/4-rendering).

### KIN-005 — ALTO — Adaptador SIDRA generalizado incorretamente

**Arquivo:** `data-sources/ibge-sidra.js`.

O construtor aceita tabela, variável, nível e classificações variados, mas `fetchFacts()` sempre rotula a unidade como `pessoas` e a variável como `Numero de obitos ocorridos no ano`; soma linhas por entidade mesmo que o indicador seja percentual ou taxa, não identifica valores indisponíveis fora dos poucos códigos previstos, nem verifica `Number(valor)` como finito. Isso pode gerar somas sem sentido, `NaN` e gráficos com unidade falsa. A geometria e as unidades não são vinculadas por contrato. O template de referência espera `properties.pct`, enquanto o adaptador devolve contagens brutas, sem a transformação necessária.

**Correção:** metadados oficiais por tabela/variável, política explícita de agregação por indicador, entrada validada e sanitizada, correspondência territorial por código, tratamento de ausentes e proveniência de cada número e derivação. Criar fixtures da resposta real da API, mocks de indisponibilidade e testes de fonte x geometria.

### KIN-006 — MÉDIO/ALTO — Repositório precisa de higienização antes da migração

**Evidência:** dois ZIPs aninhados, bundles de histórico Git e menções ao nome anterior `Canal Dark`, com documentação em parte desatualizada (por exemplo, `main`/4 commits na seção de continuidade, mas bundle atual é `master`/11 commits). Isso aumenta bloat e risco de republicar arquivos não auditados.

**Correção:** criar novo repositório **privado** a partir de uma cópia limpa dos 26 arquivos de código/documentação rastreados; guardar ZIP e bundles originais em backup externo; adicionar `.gitignore`, `AGENTS.md` e este relatório. Importar histórico antigo apenas mediante decisão explícita e varredura mais completa de segredos.

**Segredos:** a busca por padrões comuns não encontrou chaves no snapshot de texto nem no histórico Git inspecionado; o resultado **não garante** ausência total de credenciais, especialmente dentro de arquivos binários arquivados.

### KIN-007 — MÉDIO — Cliente HTTP sem controles suficientes de confiabilidade

**Arquivo:** `data-sources/http.js`.

`fetchJson()` faz retentativas de praticamente todo erro HTTP sem distinguir 4xx não transitórios. `downloadBinary()` não tem timeout, limite de bytes, streaming, verificação de conteúdo ou política clara de redirecionamento; baixa tudo para RAM. A documentação menciona cache, mas o código não implementa gravação/reutilização de cache nesse adaptador.

**Correção:** timeouts e limites de payload, tratamento de 429/5xx com backoff e `Retry-After`, cache versionado, checksum, logs de proveniência, rejeição de entradas malformadas e testes de falha de rede.

### KIN-008 — MÉDIO — Segurança do futuro painel local e do sistema BYOK

**Estado:** risco de implementação futuro, **não vulnerabilidade explorada atualmente**, pois o painel ainda não existe.

**Critérios de projeto:** bind apenas em `127.0.0.1` por padrão; proteção contra DNS rebinding/CSRF; validação de caminhos e uploads; nenhuma execução de comandos montados com parâmetros do usuário; lista de endpoints externos permitidos quando apropriado; credenciais fora do repositório, logs e diretórios de render; permissões restritas e isolamento entre projetos. O caminho BYOK não deve passar segredos pelo frontend em URLs ou logs.

### KIN-009 — MÉDIO — Empacotamento/licenciamento comercial sem prova

**Evidência:** nenhum instalador Windows, mecanismo de atualização/licença, política de diagnósticos, testes reais em Windows limpo nem revisão das licenças e avisos de terceiros. `hyperframes` é uma dependência **opcional** no `package.json`, embora o render dependa dela. O README não constitui uma licença jurídica.

**Correção:** fixar versões e validar o empacotamento distributivo; revisar Apache-2.0 do HyperFrames, licença do GSAP, fontes, ffmpeg e demais componentes; definir modelo jurídico de licença proprietária e avisos obrigatórios. Separar produto desktop de backend hospedado.

## 5. Requisitos de qualidade para liberar a v1

1. **Exatidão factual:** nenhum valor em narração, cartela, título, legenda ou gráfico pode passar sem origem identificada e unidade/entidade corretas; testes adversariais e validação humana.
2. **Pipeline determinístico:** uma entrada fixa e seed definida produzem storyboard e visuais reprodutíveis; falhas recuperáveis geram erro legível e artefatos de diagnóstico.
3. **Render completo:** MP4 vertical e horizontal com áudio, vídeo, duração, legendas por palavra, loudness e fonte demonstrados via ffprobe e teste visual.
4. **Modo offline real:** Kokoro local + bibliotecas/fontes empacotadas e fixture de dados local, sem chamadas de rede durante a renderização; modo online opcional para IBGE/LLM/TTS.
5. **Instalação:** `npm ci`, `npm test`, painel local, CLI, empacotamento e execução Windows com roteiro de QA reproduzível.
6. **Segurança:** repositório limpo, nenhuma chave em Git/artefatos, BYOK seguro, caminhos isolados, HTTP controlado, relatório de licenças de terceiros.

## 6. Plano recomendado para GitHub + Codex Cloud

### Sprint 00 — Baseline limpa e CI (primeiro PR)

- Criar repositório privado `aiinfinitus/kinetostory` com branch `main` e histórico novo, **sem ZIPs aninhados nem bundles**.
- Adicionar `AGENTS.md`, este relatório, workflow CI com Node 20 e 22, `npm ci` e testes.
- Corrigir instruções que chamam Edge TTS de offline.
- Adicionar testes de regressão **que inicialmente falhem** para 99%, 50%, estado trocado, número visual inventado e ano 2024; documentar os bugs antes de corrigi-los.
- Abrir PR sem merge automático. Se alguma dependência não instalar, registrar evidência e manter `NO-GO`.

### Sprint 01 — Integridade dos dados + validação numérica

- Revisar o contrato preservando compatibilidade e vincular cada número a um fato/métrica, período e entidade.
- Robustecer o adaptador IBGE e o tratamento de unidades, falta de dados, classificação e cache.
- Completar validação de todos os campos visuais e falados, indicadores derivados, anos e números por extenso; cobertura de testes extensiva.
- Testes sem rede obrigatórios com respostas-fixadas/fixtures de API.

### Sprint 02 — Prova de render vertical sem IA

- Transformar os templates de referência em composição 9:16 parametrizada.
- Usar dados de fixture, áudio de teste e legenda por palavra para produzir MP4 local.
- Guardar `ffprobe`, duração, sample frames e comparação com o storyboard como evidência.
- Só depois acrescentar variante 16:9 a partir do mesmo JSON.

### Sprint 03 — IA, narração e painel

- Conectar LLM de pauta/roteiro com BYOK, validar a saída por JSON Schema e evidência factual.
- Implementar TTS local offline e alternativas online, separação de áudio por beat, alinhamento temporal e pós-processamento.
- Servir UI local segura, controles de canal/estilo e biblioteca de builds.

### Sprint 04 — Produto Windows comercial

- Instalação/atualização e dependências locais, licenças e avisos de terceiros, testes em Windows limpo, empacotamento e QA comercial.

**Política de PR:** uma mudança por PR, testes e registros obrigatórios, sem push direto para `main`, sem merge, release, publicação ou deploy automático sem aprovação do proprietário.

## 7. Orientações de conexão ao Codex Cloud

O Codex Cloud pode trabalhar com repositórios do GitHub conectados, inclusive privados quando o app estiver autorizado no proprietário/organização. Verificar a permissão ao **repositório específico**; conexão ao GitHub não garante acesso a todos os repositórios. Configurar ambiente Node e eventual dependência de Chrome/ffmpeg de acordo com o estágio. Não fornecer tokens de produção nem segredos das VPS de outros projetos.

Referência: [OpenAI — Como usar Codex Cloud](https://help.openai.com/pt-br/articles/20001545-using-codex-cloud); [GitHub conectado ao ChatGPT](https://help.openai.com/en/articles/11145903-connecting-github-to-chatgpt).

## 8. Status das ações

- **Auditoria:** concluída no escopo descrito.
- **Código original:** preservado; sem alteração no ZIP fonte.
- **Repositório GitHub:** ainda **não criado**, **não houve push**.
- **Codex Cloud:** ainda **não acionado**.
- **Produção/VPS:** não acessadas e não alteradas.
- **Liberação comercial:** **NO-GO** até os critérios acima estarem comprovados.

---

**Observação metodológica:** as descobertas derivadas do código foram reproduzidas em leitura/execução local limitada. A inspeção não substitui auditoria externa de segurança, testes de ponta a ponta em Windows, nem verificação comercial de licenciamento.
