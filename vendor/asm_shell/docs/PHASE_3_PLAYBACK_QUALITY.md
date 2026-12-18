# PHASE 3 — Playback Quality

**Data:** 04/08/2026  
**Branch:** `feature/phase3-playback-quality`  
**Commit:** `4579482639aa5ee07b9817a0397f6ca26f7d42fb`  
**Tag de retorno:** `pre-phase3-playback-quality` (aponta para `e7e60590c52546fb32f25906aaabb17f9efc05bb`)

---

## 1. Branch e Tag

| Item | Valor |
|------|-------|
| Branch de origem | `feature/phase2-video-scenes` |
| Commit de origem | `e7e60590c52546fb32f25906aaabb17f9efc05bb` |
| Branch criada | `feature/phase3-playback-quality` |
| Tag de retorno | `pre-phase3-playback-quality` |
| Commit da fase | `4579482639aa5ee07b9817a0397f6ca26f7d42fb` |

## 2. Arquivos modificados

| Arquivo | Tipo | Descrição |
|---------|------|-----------|
| `slide_render/models.py` | Modificado | Adicionado `playback_mode` em `VideoScene`; `normalize_narration`, `trim_trailing_silence`, `trailing_silence_keep_sec`, `trailing_silence_threshold_db` em `SlideVideoRenderSettings` |
| `slide_render/scene_renderer.py` | Modificado | 3 modos de reprodução (loop/freeze_last/trim), normalização loudnorm 2 passagens, remoção de silêncio final via areverse+silenceremove, medição FFprobe, conversão de faixa de cor nos filtros |
| `slide_render/video_normalizer.py` | Modificado | Conversão de faixa de cor: `in_range=auto:out_range=tv`, `format=yuv420p`, `-color_range tv`, `-colorspace bt709`, `-color_primaries bt709`, `-color_trc bt709`, `-x264-params`, `-vsync cfr` |
| `slide_render/project_renderer.py` | Modificado | Re-encode no merge final com padrão completo H.264/yuv420p/30fps/bt709/faststart |
| `app_desktop.py` | Modificado | Validação de `playback_mode` (400 em valor inválido); aceita `normalize_narration` e `trim_trailing_silence` nas settings |
| `templates/videos_de_slides.html` | Modificado | Seletor "Comportamento do vídeo" por cena com textos de ajuda; checkboxes globais para normalização e silêncio |
| `tests/test_phase3_playback.py` | Criado | 30 testes automatizados |

## 3. Arquitetura

### Fluxo de processamento de áudio

```
áudio original
  → normalização loudnorm (2 passagens, se ativada)
  → redução de silêncio final (areverse + silenceremove, se ativada)
  → medição definitiva com FFprobe
  → adição de silence_before e silence_after
  → renderização da cena
```

### Fluxo de processamento de vídeo

```
vídeo original
  → normalize_video (scale + pad + format=yuv420p + color range tv + bt709)
  → aplicar playback_mode:
      loop: stream_loop + trim
      freeze_last: tpad=stop_mode=clone (se vídeo < áudio) ou trim (se vídeo ≥ áudio)
      trim: trim simples (se vídeo ≥ áudio) ou fallback freeze_last (se vídeo < áudio)
  → mesclar com áudio final
  → saída H.264/yuv420p/30fps/AAC 48kHz/faststart
```

### Fluxo de merge final

```
cenas renderizadas
  → concat demuxer
  → re-encode com padrão uniforme (H.264/yuv420p/30fps/bt709/faststart)
  → aplicar música de fundo (se configurada)
  → vídeo final
```

## 4. Modelo de dados

### VideoScene — novo campo

```python
playback_mode: str = "loop"  # loop | freeze_last | trim
```

### SlideVideoRenderSettings — novos campos

```python
normalize_narration: bool = True
trim_trailing_silence: bool = True
trailing_silence_keep_sec: float = 0.35
trailing_silence_threshold_db: float = -45.0
```

### Validação

- `playback_mode` validado contra `{"loop", "freeze_last", "trim"}`
- Valor inválido na API → erro 400
- Projetos antigos sem `playback_mode` → default `"loop"`

## 5. Comandos FFmpeg implementados

### Normalização loudnorm — Passada 1 (medição)

```
ffmpeg -y -i input -af loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json -f null -
```

Campos extraídos do JSON: `input_i`, `input_tp`, `input_lra`, `input_thresh`, `target_offset`

### Normalização loudnorm — Passada 2 (aplicação)

```
ffmpeg -y -i input -af loudnorm=I=-16:TP=-1.5:LRA=11:measured_I=...:measured_TP=...:measured_LRA=...:measured_thresh=...:offset=...:linear=true:print_format=summary -ar 48000 -ac 2 output
```

### Remoção de silêncio final

```
ffmpeg -y -i input -af areverse,silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB:start_silence=0.35:start_mode=all:detection=rms:window=0.02,areverse -ar 48000 -ac 2 output
```

### Normalização de vídeo

```
ffmpeg -y -i input -vf fps=30,scale=1920:1080:force_original_aspect_ratio=decrease:in_range=auto:out_range=tv,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black,format=yuv420p -r 30 -c:v libx264 -pix_fmt yuv420p -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 -x264-params colorprim=bt709:transfer=bt709:colormatrix=bt709 -vsync cfr -preset fast -crf 22 -c:a aac -ar 48000 -ac 2 -movflags +faststart output
```

### Modo LOOP

```
ffmpeg -y -stream_loop N -i video -i audio -map 0:v -map 1:a -vf "scale=...,pad=...,format=yuv420p,trim=0:target,setpts=PTS-STARTPTS" -c:v libx264 -pix_fmt yuv420p -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 -x264-params colorprim=bt709:transfer=bt709:colormatrix=bt709 -r 30 -vsync cfr -c:a aac -ar 48000 -ac 2 -movflags +faststart -t target output
```

### Modo FREEZE_LAST (vídeo < áudio)

```
ffmpeg -y -i video -i audio -map 0:v -map 1:a -vf "scale=...,pad=...,format=yuv420p,tpad=stop_mode=clone:stop_duration=freeze_dur,trim=0:target,setpts=PTS-STARTPTS" -c:v libx264 ... -t target output
```

### Modo TRIM

```
ffmpeg -y -i video -i audio -map 0:v -map 1:a -vf "scale=...,pad=...,format=yuv420p,trim=0:target,setpts=PTS-STARTPTS" -c:v libx264 ... -t target output
```

### Merge final

```
ffmpeg -y -f concat -safe 0 -i concat.txt -c:v libx264 -pix_fmt yuv420p -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 -x264-params colorprim=bt709:transfer=bt709:colormatrix=bt709 -r 30 -vsync cfr -c:a aac -ar 48000 -ac 2 -movflags +faststart output
```

## 6. Comportamento dos três modos

### LOOP

- Repete o vídeo usando `-stream_loop N` até atingir a duração do áudio
- Corta exatamente em `target_duration`
- Não cria flash entre repetições (stream_loop é nativo do FFmpeg)
- Mantém áudio contínuo
- Diferença máxima: 1 frame em 30fps

### FREEZE_LAST

- Reproduz o vídeo uma única vez (sem loop)
- Se vídeo < áudio: congela o último frame com `tpad=stop_mode=clone:stop_duration=X`
- Se vídeo ≥ áudio: corta na duração do áudio
- Não reinicia animações (typewriter, contadores, revelações)
- Frame congelado permanece até o fim da narração

### TRIM

- Principalmente para vídeos maiores que o áudio
- Se vídeo ≥ áudio: corta simples com `trim`
- Se vídeo < áudio: **fallback para freeze_last** com aviso no log
- Nunca termina antes do áudio
- Comparte implementação com freeze_last (função `_build_freeze_last_cmd`)

## 7. Normalização de áudio

### loudnorm em 2 passagens

- **Passada 1:** medição com `print_format=json`
- **Campos validados:** `input_i`, `input_tp`, `input_lra`, `input_thresh`, `target_offset`
- **Passada 2:** aplicação com `linear=true`
- Se o FFmpeg aplicar normalização dinâmica (condições para linear não atendidas), isso **não é tratado como falha**
- Se a medição ou aplicação falhar: preserva áudio original, registra aviso, continua renderização
- **Arquivo original nunca é modificado**

### Tipo de normalização

O FFmpeg decide entre linear e dinâmico com base nos valores medidos. Ambos são aceitos. O tipo é registrado no log.

## 8. Tratamento do silêncio final

### Técnica: areverse + silenceremove + areverse

Esta técnica garante que **apenas o silêncio final** seja removido:

1. Inverte o áudio (`areverse`)
2. Aplica `silenceremove` com `start_periods=1` (remove silêncio do "início" do áudio invertido, que é o final original)
3. Inverte novamente (`areverse`)

### Parâmetros

- `start_duration=0.05` — janela mínima de detecção
- `start_threshold=-45dB` — limite conservador
- `start_silence=0.35` — preserva 0.35s de silêncio natural
- `detection=rms` — detecção por RMS (mais robusta que peak)
- `window=0.02` — janela de análise

### Proteção

- Se resultado < 30% da duração original: considera suspeito, descarta, usa áudio anterior
- Não remove silêncio inicial
- Não remove pausas internas
- Não corta palavras ou respirações

## 9. Conversão de faixa de cor

### Filtro de vídeo

```
scale=W:H:force_original_aspect_ratio=decrease:in_range=auto:out_range=tv,
pad=W:H:(ow-iw)/2:(oh-ih)/2:black,
format=yuv420p
```

### Parâmetros de saída

```
-pix_fmt yuv420p
-color_range tv
-colorspace bt709
-color_primaries bt709
-color_trc bt709
-x264-params colorprim=bt709:transfer=bt709:colormatrix=bt709
-r 30
-vsync cfr
```

### Conversão de yuvj420p

Entradas `yuvj420p` (full range) são convertidas para `yuv420p` (limited range) via `in_range=auto:out_range=tv` no filtro `scale` e `format=yuv420p`.

## 10. Validação de faststart

### Parser MP4 implementado nos testes

O parser `_parse_mp4_boxes` nos testes:
- Lê top-level boxes do MP4
- Lê tamanho de 32 bits (big-endian)
- Trata extended size quando `size == 1` (64-bit)
- Não carrega o MP4 inteiro em memória (lê apenas headers)
- Falha claramente em arquivo inválido

### Critério de aprovação

```
posição de moov < posição de mdat
```

## 11. Resultados dos testes

### Testes da Fase 3

```
Ran 30 tests in 148.232s
OK
```

**30/30 aprovados.**

| # | Teste | Status |
|---|-------|--------|
| 01 | default_playback_mode_is_loop | ✅ |
| 02 | loop_repeats_short_video | ✅ |
| 03 | loop_endss_at_audio_duration | ✅ |
| 04 | freeze_last_no_restart | ✅ |
| 05 | freeze_last_freezes_last_frame | ✅ |
| 06 | trim_cuts_long_video | ✅ |
| 07 | trim_freezes_short_video | ✅ |
| 08 | normalization_creates_temp | ✅ |
| 09 | original_audio_not_modified | ✅ |
| 10 | internal_silence_preserved | ✅ |
| 11 | trailing_silence_reduced | ✅ |
| 12 | final_duration_matches_audio | ✅ |
| 13 | output_yuv420p | ✅ |
| 14 | output_30fps | ✅ |
| 15 | output_aac_audio | ✅ |
| 16 | faststart_applied | ✅ |
| 17 | cancel_still_works | ✅ |
| 18 | old_projects_load_without_playback_mode | ✅ |
| 19 | internal_pause_1_5s_preserved | ✅ |
| 20 | trailing_5s_reduced_keep_035 | ✅ |
| 21 | protection_discards_suspicious | ✅ |
| 22 | trim_short_video_fallback_warning | ✅ |
| 23 | invalid_playback_mode_returns_400 | ✅ |
| 24 | yuvj420p_converted_to_yuv420p | ✅ |
| 25 | color_range_is_tv | ✅ |
| 26 | color_primaries_bt709 | ✅ |
| 27 | mp4_parser_confirms_moov_before_mdat | ✅ |
| 28 | loudnorm_dynamic_not_failure | ✅ |
| 29 | loudnorm_failure_uses_fallback | ✅ |
| 30 | audiovisual_diff_max_one_frame | ✅ |

### Testes de regressão

```
Ran 33 tests in 203.794s
OK
```

**33/33 aprovados.**

Inclui: importação de MP4, importação de áudio, TTS, ordenação de cenas, renderização, cancelamento, download, limpeza de temporários, rota `/videos_de_slides`, path security, normalizador de vídeo, project renderer, end-to-end.

## 12. Problemas encontrados e resolvidos

1. **Proteção de silêncio muito agressiva (80%)**: Áudios com silêncio final longo (5s em 8s) eram descartados. Ajustado para 30% — permite remoção legítima de silêncio final longo sem descartar resultados válidos.

2. **Comparação de frames congelados via JPEG**: Artefatos de compressão JPEG tornavam hashes diferentes para frames idênticos. Solução: extração de frames em raw RGB24 com comparação pixel a pixel (tolerância de 3 níveis, < 1% de pixels diferentes).

3. **`color_primaries` reportado como "unknown"**: FFmpeg não propagava `color_primaries` através do filter chain. Solução: adicionar `-x264-params colorprim=bt709:transfer=bt709:colormatrix=bt709` para forçar a marcação no bitstream H.264.

## 13. Limitações

- `loudnorm` em 2 passagens pode falhar em áudios muito curtos (< 3s). Fallback preserva o áudio original.
- `tpad=stop_mode=clone` gera frames duplicados que aumentam o tamanho do arquivo proporcionalmente ao tempo congelado. Aceitável para uso local.
- O parser MP4 nos testes lê apenas top-level boxes (não navega em boxes aninhados). Suficiente para validar faststart.
- A proteção de 30% pode não detectar casos onde o filtro remove exatamente 70% do conteúdo útil. O limite é conservador e prioriza não interromper a renderização.

## 14. Rollback

```bash
# Voltar para o estado anterior à Fase 3
git checkout feature/phase2-video-scenes
git tag -d pre-phase3-playback-quality  # opcional: remover tag local

# Ou usar a tag de retorno diretamente
git checkout pre-phase3-playback-quality
```

## 15. Confirmação de que o MiraLab não foi modificado

**Confirmado.** Nenhum arquivo do repositório `AnimatedSlidesMaker-MiraLab` foi modificado durante esta fase. Todas as alterações foram feitas exclusivamente em `D:\Projetos-Github\AnimatedSlidesMaker\animatedslidesmaker-desktop`.

## 16. Comandos propostos para os testes manuais

### CENA A — Loop

```powershell
# Vídeo curto (2s) + áudio longo (5s) → confirmar repetição sem flash
.\venv\Scripts\python.exe -c "
import subprocess, os, sys
sys.path.insert(0, '.')
from tests.test_phase3_playback import _gen_video, _gen_audio
import tempfile
tmp = tempfile.mkdtemp()
video = _gen_video(os.path.join(tmp, 'loop.mp4'), 2.0)
audio = _gen_audio(os.path.join(tmp, 'loop_audio.wav'), 5.0)
print(f'Vídeo: {video}')
print(f'Áudio: {audio}')
"
```

### CENA B — Freeze Last

```powershell
# Animação finita (3s) + áudio longo (6s) → confirmar congelamento
.\venv\Scripts\python.exe -c "
import subprocess, os, sys
sys.path.insert(0, '.')
from tests.test_phase3_playback import _gen_video, _gen_audio
import tempfile
tmp = tempfile.mkdtemp()
video = _gen_video(os.path.join(tmp, 'freeze.mp4'), 3.0)
audio = _gen_audio(os.path.join(tmp, 'freeze_audio.wav'), 6.0)
print(f'Vídeo: {video}')
print(f'Áudio: {audio}')
"
```

### CENA C — Trim

```powershell
# Vídeo longo (10s) + áudio curto (4s) → confirmar corte
.\venv\Scripts\python.exe -c "
import subprocess, os, sys
sys.path.insert(0, '.')
from tests.test_phase3_playback import _gen_video, _gen_audio
import tempfile
tmp = tempfile.mkdtemp()
video = _gen_video(os.path.join(tmp, 'trim.mp4'), 10.0)
audio = _gen_audio(os.path.join(tmp, 'trim_audio.wav'), 4.0)
print(f'Vídeo: {video}')
print(f'Áudio: {audio}')
"
```

### CENA D — Áudio com silêncio e pausa

```powershell
# Narração baixa com silêncio final (5s) e pausa interna (1.5s)
.\venv\Scripts\python.exe -c "
import os, sys
sys.path.insert(0, '.')
from tests.test_phase3_playback import _gen_audio
import tempfile
tmp = tempfile.mkdtemp()
audio = _gen_audio(os.path.join(tmp, 'narration.wav'), 8.0, with_trailing_silence=5.0, with_internal_pause=1.5)
print(f'Áudio: {audio}')
"
```

### CENA E — Cor yuvj420p

```powershell
# Entrada yuvj420p com gradiente e pretos
.\venv\Scripts\python.exe -c "
import os, sys
sys.path.insert(0, '.')
from tests.test_phase3_playback import _gen_yuvj_video
import tempfile
tmp = tempfile.mkdtemp()
video = _gen_yuvj_video(os.path.join(tmp, 'yuvj.mp4'), 3.0)
print(f'Vídeo: {video}')
"
"
```

Os testes manuais não foram executados. Aguardando autorização.
