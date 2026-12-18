# Roadmap de produto do Kinetostory

Este documento atualiza a direção estratégica do produto sem transformar
funcionalidades planejadas em promessas já entregues. O estado do código e as
evidências de cada sprint ficam nos relatórios técnicos; este roadmap descreve
sequência, dependências e critérios de produto.

## Direção

O Kinetostory deve gerar vídeos locais a partir de dados rastreáveis e cenas
estruturadas. O caminho principal mantém dados, voz e render no computador do
usuário, com provedores substituíveis e uma opção offline. Alegações devem
passar pelo gate factual antes de narração e publicação. IA poderá propor
conteúdo estruturado e validável, nunca JavaScript arbitrário executável.

O núcleo futuro deve usar contratos de cena e elemento tipados e versionados,
timeline determinística baseada em durações realmente medidas, fontes e assets
locais, camadas e transformações, e um backend de render substituível. Os
adaptadores de dados, TTS, alinhamento, composição e exportação devem ter
fronteiras explícitas. Esse núcleo não está completo e não foi implementado
antecipadamente neste sprint.

## Fases do produto

### V1 — Data Storytelling

Concluir o produto original: coleta e rastreabilidade de dados, mapas e
gráficos, gate factual, narração, legendas, agentes, painel local e
empacotamento Windows. O renderer local, áudio fornecido no Sprint 03A e síntese
Kokoro no Sprint 03B são incrementos técnicos; não equivalem ao pipeline de
produto completo.

A V1 depende de uma fonte de dados oficial e territorialmente consistente. O
adaptador SIDRA e as consultas ao vivo ainda exigem a revisão documentada no PR
#6; essa alteração não faz parte do Sprint 03B. A V1 só poderá ser considerada
pronta após resolver esse bloqueio ou aprovar e verificar uma fonte alternativa,
além de validar o pacote e a experiência em Windows.

### V2 — Animated Explainer

Ampliar a biblioteca vetorial com objetos, personagens, diagramas e
ilustrações, inclusive conteúdo educativo ou anatômico. Conteúdo deve ser
validado, ter referências e licenças identificadas e passar por revisão humana
adequada ao domínio. A geração visual não pode inventar fatos nem sugerir que
uma imagem ilustrativa é dado observado.

### Fase posterior — Presenter Studio

Importar vídeo fornecido pelo usuário e compor elementos animados sincronizados.
Remoção de fundo e alinhamento automático são possibilidades futuras sujeitas a
prova técnica, qualidade e revisão de privacidade; não são promessas da V1.

## Sequência técnica preliminar

| Etapa | Foco | Dependência/critério para avançar |
|---|---|---|
| Sprint 03B | TTS local Kokoro em CPU, narração por beat e timeline baseada em FFprobe | Vozes, modelo, execução offline, licenças e evidência real revisáveis |
| Sprint 03C | Alinhamento local faster-whisper e karaoke por fragmentos medidos | Relatórios, correlação estrita com a narração-fonte, pixels e MP4s reais em ambos os formatos |
| Sprint 04 | Spike opt-in de motor vetorial em Chromium/GSAP/SVG; avaliação real do CLI HyperFrames | MP4 real determinístico, gate factual, isolamento offline, comparação com renderer atual e decisão documentada sobre sandbox/licenças |
| Sprint 05A | Validação geométrica e contrato territorial para UFs | Malha e edição oficiais acessíveis, licença e hash verificados, códigos territoriais reconciliados |
| Sprint 05B | Mapas animados baseados no contrato geográfico | Somente após homologação da malha, evidência de cobertura, integridade e proveniência no 05A |
| Sprint 06 | Agentes de pauta e roteiro | Saídas estruturadas, fontes citadas e gate factual obrigatório |
| Sprint 07 | Painel local | Fluxo executável sem serviço hospedado e credenciais protegidas |
| Sprint 08 | QA, empacotamento Windows e fechamento da V1 | Testes instalados em Windows, rollback, fontes de dados e pacote licenciável |
| Depois da V1 | Animated Explainer; posteriormente Presenter Studio | Escopo, pesquisa, revisão humana, licenças e aceitação próprios |

Os números das etapas são uma sequência de planejamento, não uma obrigação de
implementação automática. Cada PR deve cumprir seus próprios critérios e
registrar limitações reais antes de avançar.

## Decisões transversais

- Manter BYOK para integrações externas futuras e não enviar chaves a serviços
  intermediários. O caminho local deve continuar útil sem uma chave de API.
- Renderizar no computador do usuário. Preparação explícita de dependências e
  modelos pode usar rede; geração local não deve baixar código, modelo, fonte ou
  áudio implicitamente.
- Não incorporar arquivos de modelo, caches, segredos nem pacotes cuja licença
  de redistribuição não tenha sido verificada.
- Preservar contratos e modos existentes de silêncio e áudio fornecido enquanto
  provedores e composição evoluem.
- Tratar texto de narração original, dados estruturados, metadados e artefatos
  de render como entradas auditáveis. Timestamps devem vir de medição real; o
  texto reconhecido por ASR é diagnóstico e jamais substitui a narração-fonte.

## Estado da implementação

No Sprint 03B, o provedor Kokoro ONNX local pode produzir WAVs PT-BR por beat
para storyboards aprovados pelo gate factual e renderizar MP4s H.264/AAC em
9:16 e 16:9, com SRTs por beat. A prova e as limitações estão em
[`SPRINT-03B-KOKORO-TTS.md`](SPRINT-03B-KOKORO-TTS.md). O Sprint 03C integra
faster-whisper small em CPU/INT8, alinhamento monotônico conservador contra a
narração original e karaoke com fragmentos temporizados medidos. As evidências,
medidas de desempenho e limitações estão em
[`SPRINT-03C-ALINHAMENTO-KARAOKE.md`](SPRINT-03C-ALINHAMENTO-KARAOKE.md). Esse
incremento não inclui coleta integrada de dados, agentes, painel, mapas de
produção, Presenter Studio nem liberação de distribuição comercial.

O PR #6 continua independente e não foi incorporado a este roadmap como
integração verificada. Sua consulta SIDRA bloqueada deve ser reavaliada antes de
qualquer afirmação de suporte a dados oficiais no produto.

O Sprint 04 é um backend experimental explícito, sem troca do renderer padrão.
Seu status de HyperFrames e a decisão de adoção dependem da execução real
registrada em docs/SPRINT-04-MOTOR-VETORIAL.md e nos artifacts do job vetorial.
A configuração de cenas é limitada a bindings aprovados, SVG declarativo e
GSAP local; JavaScript, HTML, SVG e assets arbitrários gerados por IA não são
entradas executáveis.

O Sprint 05A adiciona validação conservadora de Polygon/MultiPolygon, associação
por código IBGE de UF e um contrato auditável. A homologação da malha oficial
permanece pendente: a consulta de leitura ao endpoint do IBGE foi bloqueada pelo
proxy de rede do ambiente antes de receber resposta HTTP. As demonstrações D3
do relatório são grades sintéticas, não limites estaduais nem estatísticas. O
mapa animado do Sprint 05B não foi iniciado. O roadmap EVO 1.0 não estava
disponível no repositório nem no ambiente; nenhuma iniciativa EVO foi incluída.
