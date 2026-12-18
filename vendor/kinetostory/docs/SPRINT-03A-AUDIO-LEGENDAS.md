# Sprint 03A — áudio local e legendas

## Escopo e base

Implementação da Issue #10 sobre a base `main` `775146370006249c4db49faec71e98a12440f4e0`, na branch `codex/sprint-03a-audio-captions`. O PR #6 do Sprint 01B/SIDRA não foi incorporado. O render continua local com FFmpeg/FFprobe, e o modo silencioso do Sprint 02 permanece disponível quando nenhum beat declara áudio.

Este sprint aceita gravações locais já existentes. Não implementa TTS, ASR, agente, painel ou pipeline automatizado completo; tons senoidais são exclusivamente fixtures de teste e não representam fala humana.

## Correção visual após revisão do PR #11

A revisão independente inspecionou os quatro PNGs reais do artifact Node 20 da CI #39. No 9:16, um quadrado visível surgia após algumas quebras de linha; nos dois formatos, título e subtítulo ficavam deslocados para a direita. Baixei o artifact `14954140715` e inspecionei os quadros de ambos os beats. O ambiente CI reportou FFmpeg 8.0.1-3ubuntu2; localmente usei FFmpeg 7.1.5. A quebra aparecia na evidência do FFmpeg 8, mas não na execução local 7.1.5.

`wrapText()` produzia uma string com LF e `createTextFile()` gravava todas as linhas no mesmo `textfile` do `drawtext`; a evidência FFmpeg 8 desenhava um glifo de controle junto da quebra. Agora o texto é gravado em um arquivo sem newline por linha e desenhado como camadas individuais. O conteúdo legível continua vindo do mesmo texto do storyboard.

O desalinhamento vinha da interação entre `x=(w-text_w)/2`, `boxw` e `text_align=center`: o ponto de origem já centralizava o texto, e o drawtext o centralizava novamente dentro da caixa. Quando há `boxw`, `x` agora aponta para o início da caixa (`(w-boxw)/2`), deixando o alinhamento central ser aplicado uma única vez. O painel de legenda foi separado em um `drawbox` simétrico; suas linhas são desenhadas individualmente. O bloco de título usa linhas centralizadas e espaçamento vertical calculado; títulos curtos e longos têm limites de linha compatíveis com a largura disponível.

Foi adicionada uma regressão visual que renderiza quadros reais nos dois formatos e mede pixels de títulos longos/curtos, subtítulos, notas, legendas, painel e rodapé. Ela exige centralização em torno do centro do quadro e margens seguras. Outro teste confirma que `wrapText()` devolve linhas sem caracteres de controle. As capturas pós-correção foram geradas e inspecionadas manualmente em `.artifacts/sprint03a/evidencia-{9x16,16x9}-beat-{1,2}.png`.

## Contrato e validação

`storyboard.schema.json` agora permite `beats[].audio.arquivo`, relativo ao diretório de `storyboard.json`, com extensão WAV ou MP3. O storyboard pode ser inteiramente silencioso ou conter um arquivo para cada beat. Áudio parcial é rejeitado; o renderer não inventa silêncio para beat sem arquivo. Caminhos absolutos, URLs, travessia com `..` e links simbólicos que escapem do diretório do storyboard são recusados. Arquivos vazios, não regulares ou acima de 100 MiB também falham.

Em modo com áudio, `palavras[]` precisa reconstruir integralmente `naracao` segundo a política de fidelidade do Sprint 01A. A origem da legenda é sempre o texto do storyboard; timestamps não substituem palavras nem autorizam mudanças. Cada token precisa ter texto imprimível e tempos finitos com `0 ≤ s < e`. As palavras devem estar ordenadas e sem sobreposição, e o fim deve caber na duração FFprobe do beat, com tolerância de 0,04 s para arredondamento temporal. A tolerância é limitada a aproximadamente um quadro a 25 fps; o cue visual/SRT é limitado à duração medida.

Cada arquivo de entrada é medido separadamente por FFprobe. As durações reais reconciliam as estimativas em `duracao` e `duracao_total`; nenhum áudio é cortado para caber nas estimativas do storyboard. Os offsets acumulam os valores medidos, e as bordas de quadros são arredondadas a partir do tempo cumulativo, evitando soma repetida de arredondamentos por beat. Cada segmento de áudio é convertido para estéreo, 48 kHz, alinhado à sua janela FFprobe e concatenado sem silêncio intercalado. O MP4 é publicado somente após FFprobe confirmar H.264, dimensões, 25 fps, contagem de quadros, AAC estéreo a 48 kHz e duração próxima da linha do tempo medida.

O áudio final usa AAC a 192 kbit/s e `loudnorm=I=-14.5:TP=-1.75:LRA=11` no mesmo filtergraph da concatenação. `I` é o alvo de loudness integrado; `TP` é teto de true peak, não um valor que precise ser atingido por áudio de baixo nível. Os arquivos MP4 e SRT são temporários durante o render. O SRT é opcional (`--captions`) e deve ficar no mesmo diretório do MP4; quando um SRT anterior existe, ele é restaurado se a publicação do vídeo falhar.

As legendas visuais são uma linha/cue por beat, usando `naracao` original desde a primeira até a última palavra temporizada. O SRT usa os mesmos tempos de palavra e offsets cumulativos medidos. Não há destaque palavra a palavra ou karaoke; esse trabalho permanece para sprint futuro. Sem `audio.arquivo`, o caminho silencioso continua com `-an` e não exige timings.

## CLI e reprodução

Áudio é local e relativo ao storyboard:

```json
{
  "audio": { "arquivo": "audio/beat-01.wav" },
  "palavras": [
    { "t": "Amapá", "s": 0.08, "e": 0.42 },
    { "t": "tem", "s": 0.44, "e": 0.63 },
    { "t": "28,1%.", "s": 0.65, "e": 1.20 }
  ]
}
```

Exemplo de comando:

```bash
npm run render -- \
  --facts caminho/facts.json \
  --storyboard caminho/storyboard.json \
  --format 9:16 \
  --output .artifacts/video-9x16.mp4 \
  --captions .artifacts/video-9x16.srt
```

Requisitos: Node.js 20 ou 22, FFmpeg com `drawtext`, AAC e `loudnorm`, FFprobe e uma fonte local `Sans`. O render não usa rede nem credenciais.

## Fixtures e verificações

`fixtures/sprint03a/storyboard.json` usa apenas os dados demonstrativos sintéticos do Sprint 02. `scripts/smoke-audio.js` gera WAVs senoidais locais, identificados como **sem voz humana**, chama a CLI nos dois formatos, grava SRTs e extrai quadros de dois beats em cada formato. Os textos temporizados informam que os tons não são fala; eles verificam a integração de áudio, timeline, legenda e mux, mas não são amostras de voz e não comprovam inteligibilidade, pronúncia ou alinhamento de fala.

Os testes adicionais cobrem:

1. MP4 real H.264/AAC e SRT nos formatos 9:16 e 16:9.
2. Áudio WAV e MP3 local, com offsets derivados das durações FFprobe em vez de `duracao` declarada.
3. Gate factual antes de sondar áudio ou criar saída/SRT.
4. Arquivo ausente, caminho com travessia, beat sem áudio e caracteres de controle.
5. Tempos negativos, fora da duração, repetidos/sobrepostos e legenda divergente da fonte.
6. Preservação do MP4/SRT anterior e limpeza de temporários após falha de FFmpeg.
7. Loudness integrado e true peak medidos após o mux.
8. Regressão do MP4 silencioso de Sprint 02, sem stream de áudio.
9. Destino `.srt` que já é diretório: rejeição antes do render, preservando diretório e conteúdo.

A revisão automatizada do PR apontou que um destino `.srt` existente como diretório poderia ser movido e apagado ao publicar a legenda. O caso foi reproduzido; `validateCaptionOutput()` agora só admite destino inexistente ou arquivo regular. A regressão confirma que diretório e arquivo sentinela continuam intactos.

Comandos de reprodução e critérios desta execução:

| Verificação | Resultado observado |
|---|---|
| `npm ci --ignore-scripts` | A primeira tentativa sem rede falhou com `EPERM` ao acessar `registry.npmjs.org`; repetida com acesso de rede autorizado e cache em `/tmp`, instalou 146 pacotes sem scripts de lifecycle. Lockfile e dependências não mudaram. |
| `npm test` | 95 testes: 93 aprovados, 0 falhos, 0 ignorados e 2 TODOs KIN-005 preservados. |
| `node tests/render.test.js` | 14 aprovados, 0 falhos e 0 ignorados; cobre MP4/AAC, os dois formatos, MP3 e limites visuais aferidos em pixels. |
| `npm run smoke:audio` | Gera MP4s reais com vídeo, AAC e SRT, valida loudness e extrai quatro quadros PNG em `.artifacts/sprint03a/`; executado novamente após a correção visual. |
| Sintaxe JavaScript | `node --check` passou nos 16 arquivos JavaScript do repositório, excluindo `node_modules` e `.git`. |
| Parsing JSON | Passou nos arquivos JSON encontrados, incluindo schemas, lockfile, fixtures e storyboard sintético gerado. |
| `git diff --check` | Passou sem erros de whitespace. |
| GitHub Actions Node 20/22 | Execução [#40](https://github.com/aiinfinitus/Kinetostory/actions/runs/45467927377), commit `f033c1e`: Node 20 e 22 passaram os 95 testes, o smoke de MP4 real, verificação visual por pixels, sintaxe, JSON e upload dos artifacts. Os dois jobs usaram FFmpeg 8.0.1-3ubuntu2. |

Na execução local observada com FFmpeg 7.1.5, os dois MP4s de teste tiveram 720×1280 e 1280×720, H.264, 25 fps, 175 quadros e 7,00 s. FFprobe encontrou AAC estéreo a 48 kHz com 6,98 s; a soma das durações de entrada foi 7,01 s, diferença de 0,03 s compatível com o enquadramento em quadros e a codificação AAC. O filter de medição encontrou −14,46 LUFS integrados e −13,09 dBTP em ambos. O true peak ficou abaixo do teto −1,75 dBTP; o sinal de teste não precisava atingir esse teto.

As capturas corrigidas em `.artifacts/sprint03a/evidencia-{9x16,16x9}-beat-{1,2}.png` foram inspecionadas visualmente: os textos curtos e longos, notas, legendas e rodapés estão centralizados e dentro das margens; não há quadrados nas quebras. O smoke gera o mesmo conjunto de arquivos, que será publicado pela próxima CI. O diretório é ignorado pelo Git; os binários não são versionados.

## Limitações e riscos

- Não há voz humana no fixture; o fluxo técnico precisa ser validado com uma gravação local legítima antes de produção editorial.
- Legendas são por beat, não karaoke, e dependem de timings `palavras[]` fornecidos pelo storyboard; o renderer não alinha fala nem executa ASR.
- O gate é lexical e conserva as limitações do Sprint 01A. A aprovação não prova que a narração descreve corretamente o significado da fonte.
- O teste MP3 gera um arquivo sintético com `libmp3lame`; em builds locais de FFmpeg sem esse encoder, apenas esse teste é marcado como indisponível. A CI Ubuntu exige e valida o encoder.
- A execução local usa Node 24.22.3. Compatibilidade Node 20 e 22 depende dos jobs do PR.
- Fontes e `drawtext` dependem da instalação local do FFmpeg/fontconfig; Windows ainda precisa de validação prática de paths e fontes. Processos usam `spawn` com `shell: false` e caminhos com espaços/Unicode têm teste local.
- A publicação de MP4 e SRT é atômica por arquivo, não como uma transação multiarquivo para interrupção abrupta do processo entre renames.
- Os dois TODOs KIN-005 do adaptador SIDRA continuam pendentes no Sprint 01B/PR #6 e não foram alterados.

## Dependências, segurança e rollback

Nenhuma dependência foi adicionada ou atualizada. O lockfile, SIDRA, schemas factuais, renderer do Sprint 02 fora desta extensão e produção não receberam chamadas externas; somente o workflow existente ganhou a etapa de artifact. Os executáveis FFmpeg/FFprobe são chamados sem shell, URLs não são aceitas como áudio, caminhos precisam permanecer dentro do projeto do storyboard e saídas parciais permanecem em diretório temporário no mesmo filesystem.

Antes do merge, fechar este PR descarta as alterações. Depois de integrado, reverter o commit do Sprint 03A restaura o modo Sprint 02. Não há migração persistente; os arquivos `.artifacts` podem ser apagados. Nenhum merge, release ou deploy foi realizado.

## Situação de revisão

Branch: `codex/sprint-03a-audio-captions`. PR [#11](https://github.com/aiinfinitus/Kinetostory/pull/11) aberto para `main`, sem merge. A execução [#40](https://github.com/aiinfinitus/Kinetostory/actions/runs/45467927377) passou nos dois Node e usou o FFmpeg 8 que reproduzia os artefatos quadrados. Os quatro PNGs foram baixados e inspecionados após a correção: sem glifos extras, com títulos/subtítulos centralizados e textos dentro das margens.

- [Capturas e MP4s corrigidos — Node 20](https://github.com/aiinfinitus/Kinetostory/actions/runs/45467927377/artifacts/14953534897)
- [Capturas e MP4s corrigidos — Node 22](https://github.com/aiinfinitus/Kinetostory/actions/runs/45467927377/artifacts/14955199148)

Os artifacts expiram em 08/12/2026. A aprovação final fica para a auditoria independente.
