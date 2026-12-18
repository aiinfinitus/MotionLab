# Diretor — regras, modelo local, nuvem

O Diretor responde a uma unica pergunta: **o que cada cena mostra**. Ele nunca
desenha e nunca escreve codigo.

## Contrato de saida

Todos os niveis devolvem `VisualBrief v1` (`schemas/visual_brief_v1.json`).
Nivel nao pode devolver outro formato; nivel que devolve coisa invalida e
ignorado.

## Niveis

| Nivel | Onde roda | Custo | Requisitos |
|---|---|---|---|
| `rules` | sempre local | zero | nenhum |
| `local` | maquina do usuario | zero | modelo GGUF (ex.: Qwen2.5-3B/7B-Instruct, Apache-2.0) + servidor OpenAI-compatible em localhost |
| `cloud` | remoto | BYOK, 1 chamada/video | chave do usuario + consentimento |

## Politica de roteamento

Modo `hibrido` (padrao):

```
local -> cloud -> rules
```

Regras de escalonamento:

- sobe de nivel quando a saida **falha na validacao** do contrato;
- sobe de nivel quando o **score de qualidade** fica abaixo do piso (70);
- `rules` e terminal e nunca falha;
- se o usuario marcar "preferir regras" (determinismo, zero custo), comeca la;
- modo `offline` so usa `rules`; modo `nuvem` vai `cloud -> rules`.

Implementacao: `src/motionlab/director/router.py`.

## Prompt

`src/motionlab/director/prompts.py` — prompt unico, sem HTML/CSS/SVG, com o
schema embutido e o vocabulario fechado listado. Ele diz ao modelo:

1. responda **somente** com JSON no schema;
2. use apenas layouts/objetos/temas permitidos;
3. uma ideia por cena; `narration` e o que sera falado;
4. `reveals` ligam elemento ↔ palavra que sera falada;
5. **nenhum numero que nao esteja no texto**;
6. idioma igual ao da entrada.

## Configuracao

| Variavel | Padrao | Uso |
|---|---|---|
| `MOTIONLAB_LOCAL_BASE_URL` | `http://127.0.0.1:8080` | endpoint do llama.cpp |
| `MOTIONLAB_LOCAL_MODEL` | `local` | nome do modelo no servidor |
| `MOTIONLAB_LOCAL_TIMEOUT` | `180` | segundos |
| `MOTIONLAB_CLOUD_BASE_URL` | `https://api.openai.com/v1` | endpoint |
| `MOTIONLAB_CLOUD_KEY` | — | BYOK (na producao: DPAPI) |
| `MOTIONLAB_CLOUD_MODEL` | `gpt-4o-mini` | modelo |
| `MOTIONLAB_CLOUD_TIMEOUT` | `120` | segundos |

## Privacidade

- Sobe **apenas o texto do roteiro**. Nunca audio, imagens, caminhos, hashes.
- A chave fica em cofre/DPAPI no produto; nos testes, variavel de ambiente.
- Log local por job: nivel usado, motivo da escalada, numero de palavras
  enviadas. Sem telemetria.

## Score de qualidade

`src/motionlab/director/quality.py` — 0 a 100, heuristico e deterministico:

- headline presente (15), conteudo visual presente (20), objetos (10);
- reveals cuja palavra aparece no narration (ate 25);
- narration com pelo menos 8 (20) e 20 palavras (10);
- variacao de layout entre cenas (+3).

Score baixo nao e erro: e sinal de que o nivel subiu cedo demais.

## Como testar sem gastar

- `rules` e o caminho padrao dos testes (`--mode offline`).
- `local`: suba um `llama-server` com um GGUF 3B e aponte
  `MOTIONLAB_LOCAL_BASE_URL` para ele.
- `cloud`: use um endpoint compativel; o custo e de uma chamada por video.
- Nunca grave a chave em arquivo: variavel de ambiente e cofre.

## Evolucao permitida

- Novo nivel (ex.: "embeddings + regras") entra como adapter novo, sem mexer
  no roteador alem de registrar a ordem.
- Novo campo no brief exige schema novo (`visual_brief_v2`), migracao e
  atualizacao de `docs/CONTRACTS.md`.
