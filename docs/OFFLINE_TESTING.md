# Homologacao offline e guards de rede

Este documento descreve o que o harness offline do MotionLab cobre e, principalmente, o que ele **nao** cobre. O objetivo e impedir afirmacao falsa: monkeypatch de Python/Node nao e isolamento completo de sistema operacional.

## Modelo de controle

Os guards sao **processuais** e orientados a egresso:

- Python: `src/motionlab/testing/network_guard.py`;
- propagacao Python para subprocessos: `src/motionlab/testing/subprocess.py` e `tools/offline_python/sitecustomize.py`;
- Node: `tools/node_network_guard.mjs`;
- propagacao Node para subprocessos: `offline_node_env()`, via `NODE_OPTIONS=--import <guarda>`.

Loopback explicito (`localhost`, `127.0.0.0/8`, `::1`) permanece permitido para servidores locais de teste. Nomes arbitrarios nao sao resolvidos para decidir se sao loopback; host desconhecido e tratado como externo e bloqueado antes da resolucao.

## Cobertura Python implementada

| Caminho | Protecao |
|---|---|
| `socket.socket.connect()` TCP/UDP | monkeypatch + audit hook |
| `socket.socket.connect_ex()` TCP/UDP | monkeypatch + audit hook |
| `socket.create_connection()` | monkeypatch + audit hook residual |
| `socket.getaddrinfo()` | monkeypatch + audit hook residual |
| `socket.gethostbyname()` | monkeypatch + audit hook residual |
| `socket.gethostbyname_ex()` | monkeypatch; audit hook residual pelas chamadas internas de resolucao |
| `socket.gethostbyaddr()` | monkeypatch + audit hook residual |
| `socket.getnameinfo()` | monkeypatch + audit hook residual |
| UDP `sendto()` | monkeypatch + audit hook residual |
| UDP `sendmsg()` | monkeypatch quando a API existir na plataforma; audit hook residual quando emitido pelo CPython |
| HTTP/HTTPS/WebSocket em bibliotecas Python padrao | bloqueados no boundary de socket/DNS |
| sockets criados antes da ativacao | `connect`, resolucao DNS e `sendto` posteriores sao cobertos pelo audit hook |
| processos Python filhos | cobertos quando iniciados com `offline_python_env()` |

O audit hook do CPython nao pode ser removido depois de instalado. Ele permanece inerte quando nao ha guarda ativa e serve como cobertura residual para referencias ou sockets criados antes do monkeypatch.

## Cobertura Node implementada

| Caminho | Protecao |
|---|---|
| `net.connect()` / `net.createConnection()` | patch dos factories |
| `new net.Socket().connect()` | patch do prototype |
| `tls.connect()` | patch do factory TLS |
| UDP `dgram.Socket.send()` com destino explicito | patch do prototype |
| UDP `dgram.Socket.connect()` | patch do prototype |
| `dns.lookup()` / `dns.lookupService()` e APIs callback `resolve*`/`reverse` | patch dos metodos publicos |
| `dns.promises.*`, incluindo `lookupService` | patch dos metodos publicos |
| `dns.Resolver` / `dns.promises.Resolver` | patch dos prototypes para as APIs expostas por eles |
| `http.request()` / `http.get()` | patch dos metodos publicos |
| `https.request()` / `https.get()` | patch dos metodos publicos |
| `http2.connect()` | patch do factory publico |
| `fetch()` global | patch da funcao global |
| `WebSocket` global | wrapper da classe global |
| exportacoes nomeadas ESM dos modulos nativos instrumentados | sincronizadas com as exportacoes CommonJS/default por `syncBuiltinESMExports()` apos os patches |
| processos Node filhos | cobertos quando iniciados com `offline_node_env()` ou `--import` equivalente |

A sincronizacao de builtins cobre importacoes nomeadas ESM resolvidas depois do carregamento do guarda. Ela nao reescreve referencias ja capturadas antes desse carregamento.

## Limitacoes explicitas

Nenhuma das protecoes acima deve ser apresentada como isolamento completo do sistema operacional. Permanecem fora de controle processual, entre outros:

- binarios nativos iniciados como subprocesso, incluindo Chromium, FFmpeg e ferramentas externas;
- processos filhos que nao herdam o ambiente instrumentado ou que removem `PYTHONPATH`/`NODE_OPTIONS`;
- addons nativos, codigo `ctypes`, `ctypes.util`, C extensions ou bibliotecas que facam syscalls sem passar pelas APIs publicas instrumentadas;
- sockets ja conectados a destino externo antes da instalacao do guarda; o audit hook cobre operacoes posteriores de conexao/resolucao/`sendto`, mas nao pode reconstituir nem bloquear de forma confiavel um canal externo ja estabelecido;
- referencias de funcoes Node capturadas antes da importacao do guarda;
- sockets preexistentes passados explicitamente para TLS ou outros wrappers Node;
- factories `createConnection` customizados/agents que encapsulem sockets preexistentes ou codigo nativo; o destino declarado e bloqueado, mas o interior de um factory arbitrario nao e reinterpretado;
- servidores DNS customizados e configuracoes de resolver fora das APIs monitoradas;
- resolucao de `localhost`, reverse DNS de loopback e nomes locais, que dependem do resolver/hosts do sistema operacional; em configuracao anomala, somente isolamento operacional prova ausencia de egresso;
- worker threads ou processos Node iniciados sem herdar o carregamento do guarda;
- trafego de entrada/inbound; os guards foram projetados para impedir egresso externo durante testes offline;
- privilegios de sistema, firewall, adaptador de rede, container, VM ou politica corporativa.

A garantia offline completa para processos nativos exige isolamento operacional separado e verificavel. Na ausencia desse controle, o resultado correto e `NOT VERIFIED`, nao `PASS`.

## Testes negativos

`tests/test_network_guard.py` contem testes negativos por protecao, incluindo subprocessos Python/Node. Os probes intencionais ficam em:

- `tools/network_child_probe.py`;
- `tools/network_child_probe.mjs`;
- `tools/node_esm_reference_probe.mjs` para sincronizacao de exportacoes nomeadas ESM sem trafego de rede.

Os testes tambem preservam loopback HTTP em Python e Node. O relatorio de release deve separar `blocked` de `success`: uma excecao generica, timeout ou erro de DNS nao constitui prova de bloqueio.

Para evitar falso positivo causado pelo bloqueio de DNS, os probes de conexao TCP/UDP/HTTP/HTTPS/HTTP2/fetch/WebSocket usam o IP reservado `192.0.2.1` (RFC 5737 TEST-NET-1), sem depender de resolucao de nome e sem alcancar um servico real mesmo em caso de regressao. Os probes especificos de DNS continuam usando nome externo controlado porque o objeto sob teste e a propria resolucao.

## Chromium e processos nativos

O gate de isolamento para Chromium esta descrito em `src/motionlab/testing/chromium_isolation.py`. Ele separa:

1. disponibilidade do navegador;
2. disponibilidade de isolamento operacional;
3. execucao real do probe;
4. bloqueio externo;
5. preservacao de loopback.

Enquanto nao houver isolamento operacional autorizado e verificavel, o navegador nao deve ser executado como prova offline e o gate permanece `NOT VERIFIED`.
