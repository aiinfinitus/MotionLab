# Fase 5 — Legendas e Sincronização

Legendas queimadas no vídeo final de cada cena usando **ASS + libass**
(filtro `subtitles=` do FFmpeg). Desligadas por padrão; automáticas a
partir da narração ou personalizadas por cena; sincronizadas com a
**duração real do áudio tratado** (pós-loudnorm e pós-trim de silêncio).

## Arquitetura

```
render_scene()
  1. probe_media(vídeo)
  2. _resolve_narration_audio()      → importado | TTS | nenhum
  3. _process_narration_audio()      → loudnorm → trim trailing silence
  4. get_audio_duration()            → narration_duration_sec (REAL)
  5. _build_final_audio()            → [silêncio | voz | silêncio]
  6. _prepare_subtitles()            → cues + scene_{id}.ass (temporário)
  7. _build_scene_video()            → -vf <fit>,<timing>,subtitles='<ass>'
```

`slide_render/subtitles.py` concentra toda a lógica: `SubtitleCue`,
`build_cues`, `split_text_blocks`, `wrap_cue_text`, `escape_ass_text`,
`escape_ffmpeg_filter_path`, `build_ass`, `write_ass`,
`choose_ass_path`, `cleanup_ass_path`. Nenhuma lógica de legenda vive em
`app_desktop.py` (apenas validação de campos).

## Modelo de dados

### Settings globais (`SlideVideoRenderSettings` / `settings` do projeto)

| Campo | Tipo | Default | Valores |
|---|---|---|---|
| `subtitles_enabled` | bool | `false` | — |
| `subtitle_position` | enum | `bottom` | `bottom` |
| `subtitle_size` | enum | `medium` | `small` \| `medium` \| `large` |
| `subtitle_background` | bool | `true` | — |

### Por cena (`VideoScene` / `ProjectScene`)

| Campo | Tipo | Default | Valores |
|---|---|---|---|
| `subtitle_mode` | enum | `inherit` | `inherit` \| `auto` \| `custom` \| `none` |
| `subtitle_text` | str\|null | `null` | máx. 10.000 chars |

### Resolução do modo efetivo (`_prepare_subtitles`)

- `none` → sem legenda
- `auto` → `narration_text`; sem texto → zero cues
- `custom` → `subtitle_text`
- `inherit` → `auto` se `subtitles_enabled`, senão `none`
- `custom` explícito renderiza mesmo com `subtitles_enabled=false`

## Timing

A janela de narração é medida **depois** de loudnorm + remoção de
silêncio final — nunca estimada por caracteres/segundo:

```
window_start = silence_before_sec
window_end   = window_start + narration_duration_sec   (≤ target_duration)
```

Custom sem narração → janela `[0, target_duration]`. Os silêncios
inicial/final da cena nunca recebem cues.

## Algoritmo de cues (`build_cues`)

1. **Segmentação**: split por pontuação de fim de frase
   (`[.!?;:]` + espaço) e quebras de linha; blocos > 84 chars
   (2 linhas × 42) são subdivididos em espaços naturais (corte duro só
   em palavra patológica sem espaços).
2. **Caber na janela**: enquanto `n_cues × MIN_CUE_SEC (0.8) > janela`,
   mescla o par adjacente de menor peso combinado.
3. **Duração mínima**: distribuição proporcional ao peso (caracteres
   não-espaço); enquanto algum cue ficar < 0.8s e houver mais de um,
   mescla o menor com o vizinho mais curto e redistribui.
4. **Timestamps**: cumulativos — primeiro cue começa em `window_start`,
   último termina em `window_end`, zero overlap, zero gap.

Invariantes garantidas: `start ≥ window_start`, `end ≤ window_end`,
`start < end`, ordem crescente, sem overlap.

Os cues **não são persistidos** — são dados derivados de
(texto, duração real do áudio) regenerados deterministicamente a cada
render.

## Formato ASS

Arquivo `.ass` temporário por cena (UTF-8 com BOM — detecção segura no
Windows), gravado no diretório da cena dentro do job dir:

- `PlayResX/PlayResY` = resolução do render;
- `Alignment=2` (bottom-center), `MarginV` = 5% da altura (safe area),
  `MarginL/R` = 3% da largura;
- `Fontsize`: base 1080p `small=44 / medium=58 / large=74`, escalado por
  `height/1080`, mínimo 14;
- `subtitle_background=true` → `BorderStyle=3` (caixa) com
  `BackColour=&H96000000` (caixa semitransparente ~59%);
- `background=false` → `BorderStyle=1`, `Outline=2`, `Shadow=1`;
- quebras de linha via `\N` (wrapping a 42 chars, máx. 2 linhas);
- timestamps `H:MM:SS.CC` (centésimos).

## Segurança — escaping

### Conteúdo (`escape_ass_text`) — verificado empiricamente no libass 0.17.3

Comportamento real observado: `\` antes de caractere comum renderiza
literalmente (`A\B` → `A\B`); `\\` **não** colapsa; `\N`/`\n`/`\h` são
controles; `\{` renderiza `{` literal e **nunca** abre override block.

Ordem das transformações:

1. `\` seguido de `[Nnh{}]` → `\` + ZWSP (`U+200B`) + caractere — impede
   que `\N` vire newline e que `\{` do usuário seja consumido;
2. `{` → `\{`, `}` → `\}` — chaves sempre literais;
3. `\r\n`/`\n`/`\r` reais → `\N` intencional.

Resultado provado em render real: `{\pos(10,10)}`, `{\an8}`, `{\fs200}`
são exibidos como texto literal na posição padrão — nenhum override é
executado (o texto fica visível como `{\pos(10,10)}` na legenda, em vez
de mover/mudar estilo).

### Path do filtro (`escape_ffmpeg_filter_path`)

- separadores → `/`;
- `:` → `\:` (**necessário** mesmo dentro de aspas — o valor do filtro
  `subtitles` é re-parseado e o `:` do drive seria separador de opção;
  verificado empiricamente: sem o escape, `D:` é engolido e o path vira
  `/resto...`, falhando em `original_size`);
- `'` → `\'` (melhor esforço documentado);
- path inteiro entre aspas simples → protege espaços, parênteses,
  colchetes, vírgulas.

**Apóstrofo**: o parser de filtros deste build (imageio-ffmpeg 7.1,
gyan) **não representa `'` de forma confiável** — toda estratégia de
escape tem o caractere engolido. Por isso `choose_ass_path` desvia o
`.ass` para um diretório temporário sanitizado (`tempfile.mkdtemp`)
quando o diretório de saída contém `'`; `cleanup_ass_path` remove o
arquivo e o diretório staged após o render da cena. Job dirs reais
(`TEMP\jobs\<id>`) não contêm `'` — o desvio é salvaguarda para
`%TEMP%` exótico.

**Texto nunca vai para argv** — somente o path do `.ass` é passado ao
FFmpeg; impossível injetar flags via conteúdo de legenda.

## Integração FFmpeg

O filtro `subtitles=` é anexado ao **fim** da cadeia `-vf` de todos os
três builders (`loop`, `freeze_last`, `trim`), depois de
fit/scale/pad/crop e dos filtros de tempo (`trim`/`tpad`/`setpts`) — o
`.ass` opera sobre a timeline e a resolução finais da cena. Sem legenda
→ comando idêntico ao pipeline anterior (nenhum filtro adicionado).

Legenda é queimada por cena, **antes** do `render_project` (concat +
re-encode + faststart).

## Persistência — `.asmproj` v2

`CURRENT_PROJECT_VERSION = 2`. Persistidos: os 4 campos globais +
`subtitle_mode`/`subtitle_text` por cena. Cues **nunca** são gravados
(`start_sec`/`end_sec`/`cues` ausentes do manifesto — testado).

### Migração v1 → v2 (`_migrate_v1_to_v2`)

Fluxo: `validate_project()` (campos novos opcionais, defaults na
normalização) → `migrate_project()` (bump + `setdefault` dos campos) →
revalidação. Um v1 real:

- abre normalmente (validação não exige os campos novos);
- recebe `subtitles_enabled=false`, position `bottom`, size `medium`,
  background `true`, cenas `subtitle_mode=inherit`/`subtitle_text=null`;
- mantém intactos todos os campos antigos;
- ao salvar, é escrito como v2;
- versões > 2 continuam rejeitadas com erro claro.

## UI (`/videos_de_slides`)

Painel global: `[ ] Legendas` + Posição (Inferior) + Tamanho
(Pequeno/Médio/Grande) + `[ ] Caixa de fundo` — auxiliares desabilitados
quando legendas off.

Por cena: select `Herdar do projeto / Automática / Personalizada /
Desativada`; textarea aparece só em `Personalizada`. `subtitle_text` é
aplicado via `.value` (nunca `innerHTML`) — mesma garantia do hardening
da Fase 4D. `collectProjectPayload`/`applyProject` cobrem todos os
campos; Save → reload → open preserva a configuração exata.

Sem editor visual avançado e sem preview separado — a renderização final
é a única fonte de verdade do layout (evita duplicar lógica do libass).

## Limitações

- Posição apenas `bottom` (top/center reservados para fase futura).
- Segmentação por frases — sem karaoke, word-by-word ou alinhamento
  fonético (fora de escopo por design).
- Fonte: Arial via DirectWrite (Windows); fontconfig faz fallback se
  ausente.
- Path com apóstrofo exige staging (ver "Segurança").
- Timing proporcional ao tamanho do bloco — não há detecção de pausas
  internas do TTS.

## Testes

`tests/test_phase5_subtitles.py` — 67 testes:

- cues: vazio, curto, multi-frases, longo, Unicode, janela curta/longa,
  merge até caber, ordenação, zero overlap, fim ≤ janela, offset de
  `silence_before`, determinismo, texto patológico;
- ASS: estrutura válida, UTF-8+BOM, override-tag neutralizada
  (unitário **e** render real conferindo que o topo do frame fica
  uniforme), background on/off, tamanhos e escala 720→2160;
- path: drive `C:`, espaços, apóstrofo (staging), cleanup;
- resolução de modo: disabled/inherit/auto/custom/none, janela de
  narração e fallback [0, target];
- render real: loop/freeze_last/trim com e sem filtro, pixels de legenda
  na faixa inferior, texto hostil com RC=0, `.ass` removido, múltiplas
  cenas;
- projeto: v1 migra com defaults, v2 roundtrip, save/reopen em disco,
  textos inválidos rejeitados, sem cues persistidos, HTML malicioso
  permanece texto;
- settings do endpoint: defaults, tamanho/posição inválidos rejeitados.

## Rollback

Remover os 4 campos de settings e os 2 campos de cena; `.asmproj` v2
continua abrindo (campos novos são ignorados pela validação — mas o
arquivo marcado `version: 2` exige build ≥ Fase 5). Para voltar o
formato a v1 é preciso uma build que fixe `CURRENT_PROJECT_VERSION = 1`
e aceite/ignore os campos extras — **não** é trivialmente reversível
após salvar como v2. Ponto de rollback de código: commit anterior a esta
fase na branch `main`.
