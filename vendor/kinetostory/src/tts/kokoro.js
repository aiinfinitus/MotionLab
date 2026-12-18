import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { createReadStream } from 'node:fs';
import { lstat, mkdir, mkdtemp, readFile, rename, rm, stat, writeFile } from 'node:fs/promises';
import { dirname, isAbsolute, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { validarStoryboard } from '../../data-sources/validator.js';
import { RenderError, renderStoryboard } from '../render/renderer.js';
import { alignAudioBeats, AlignmentError } from '../alignment.js';

const MAX_BEATS = 30;
const MAX_TEXT_CHARS = 2_000;
const MAX_AUDIO_BYTES = 100 * 1024 * 1024;
const DEFAULT_TIMEOUT_MS = 10 * 60 * 1000;
const MAX_TIMEOUT_MS = 15 * 60 * 1000;
const MAX_CHILD_OUTPUT = 512_000;
const VOICES = new Set(['pf_dora', 'pm_alex', 'pm_santa']);
const MODEL_FILES = Object.freeze({
  model: {
    file: 'kokoro-v1.0.onnx',
    bytes: 325_505_369,
    sha256: 'beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a',
  },
  voices: {
    file: 'voices-v1.0.bin',
    bytes: 28_214_398,
    sha256: 'bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d',
  },
});

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const BRIDGE_PATH = fileURLToPath(new URL('../../scripts/kokoro_bridge.py', import.meta.url));
const OFFLINE_RUNNER_PATH = fileURLToPath(new URL('../../scripts/run-offline.py', import.meta.url));

export class TtsError extends Error {
  constructor(code, message, details = {}) {
    super(message);
    this.name = 'TtsError';
    this.code = code;
    this.details = details;
  }
}

function fail(code, message) {
  throw new TtsError(code, message);
}

function defaultPythonPath() {
  if (process.env.KINETOSTORY_KOKORO_PYTHON) return process.env.KINETOSTORY_KOKORO_PYTHON;
  return process.platform === 'win32'
    ? join(ROOT, '.venv-kokoro', 'Scripts', 'python.exe')
    : join(ROOT, '.venv-kokoro', 'bin', 'python');
}

async function hashFile(path) {
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(path)) hash.update(chunk);
  return hash.digest('hex');
}

async function verifyAsset(directory, specification) {
  const path = join(directory, specification.file);
  let metadata;
  try {
    metadata = await lstat(path);
  } catch {
    fail('KOKORO_MODELS_MISSING', `Arquivo local ausente: ${specification.file}. Execute npm run prepare:kokoro explicitamente antes da síntese.`);
  }
  if (!metadata.isFile() || metadata.isSymbolicLink() || metadata.size !== specification.bytes) {
    fail('KOKORO_MODELS_INVALID', `Arquivo local ${specification.file} tem tipo ou tamanho inesperado; remova-o e execute a preparação explícita novamente.`);
  }
  if (await hashFile(path) !== specification.sha256) {
    fail('KOKORO_MODELS_INVALID', `SHA-256 divergente em ${specification.file}; remova-o e execute a preparação explícita novamente.`);
  }
  return path;
}

function runProcess(command, args, {
  cwd,
  stdin,
  timeoutMs = 30_000,
  captureStdout = false,
  captureStderr = false,
  maxOutputBytes = MAX_CHILD_OUTPUT,
} = {}) {
  return new Promise((resolvePromise, rejectPromise) => {
    let child;
    try {
      child = spawn(command, args, {
        cwd,
        shell: false,
        windowsHide: true,
        stdio: [stdin === undefined ? 'ignore' : 'pipe', captureStdout ? 'pipe' : 'ignore', captureStderr ? 'pipe' : 'ignore'],
        env: {
          ...process.env,
          HF_HUB_OFFLINE: '1',
          TRANSFORMERS_OFFLINE: '1',
          HF_HUB_DISABLE_TELEMETRY: '1',
          OMP_NUM_THREADS: '1',
        },
      });
    } catch {
      rejectPromise(new TtsError('KOKORO_RUNTIME_UNAVAILABLE', 'Não foi possível iniciar o runtime local do Kokoro.'));
      return;
    }

    let stdout = '';
    let stderr = '';
    let timedOut = false;
    let outputTooLarge = false;
    let settled = false;
    const terminate = () => {
      if (!child.killed) child.kill('SIGTERM');
      const forceTimer = setTimeout(() => child.kill('SIGKILL'), 1_000);
      forceTimer.unref();
    };
    const timer = setTimeout(() => {
      timedOut = true;
      terminate();
    }, timeoutMs);
    timer.unref();

    const collect = (destination, chunk, target) => {
      const nextLength = Buffer.byteLength(destination, 'utf8') + chunk.length;
      if (nextLength > maxOutputBytes) {
        outputTooLarge = true;
        terminate();
        return destination;
      }
      return destination + chunk.toString('utf8');
    };
    if (captureStdout) child.stdout.on('data', (chunk) => { stdout = collect(stdout, chunk, 'stdout'); });
    if (captureStderr) child.stderr.on('data', (chunk) => { stderr = collect(stderr, chunk, 'stderr'); });
    if (stdin !== undefined) {
      child.stdin.on('error', () => {});
      child.stdin.end(stdin);
    }
    child.once('error', () => {
      clearTimeout(timer);
      if (settled) return;
      settled = true;
      rejectPromise(new TtsError('KOKORO_RUNTIME_UNAVAILABLE', 'Python ou o processo local exigido não está instalado ou não pôde ser iniciado.'));
    });
    child.once('close', (code) => {
      clearTimeout(timer);
      if (settled) return;
      settled = true;
      if (timedOut) {
        rejectPromise(new TtsError('KOKORO_TIMEOUT', `A síntese local excedeu o limite de ${Math.round(timeoutMs / 1000)} segundos; os arquivos temporários serão descartados.`));
      } else if (outputTooLarge) {
        rejectPromise(new TtsError('KOKORO_OUTPUT_TOO_LARGE', 'A resposta do processo local excedeu o limite permitido.'));
      } else if (code !== 0) {
        if (captureStdout) {
          try {
            const response = JSON.parse(stdout);
            if (response?.ok === false && typeof response?.error?.code === 'string') {
              rejectPromise(new TtsError('KOKORO_SYNTHESIS_FAILED', `A síntese local falhou (${response.error.code}); verifique os arquivos e a instalação local.`));
              return;
            }
          } catch {}
        }
        rejectPromise(new TtsError('KOKORO_PROCESS_FAILED', 'O processo local falhou; detalhes internos foram omitidos para evitar exposição de caminhos.'));
      } else {
        resolvePromise({ stdout, stderr });
      }
    });
  });
}

export class KokoroOnnxProvider {
  constructor({ pythonPath = defaultPythonPath(), timeoutMs = DEFAULT_TIMEOUT_MS } = {}) {
    this.name = 'kokoro-onnx';
    this.pythonPath = !isAbsolute(pythonPath) && (pythonPath.includes('/') || pythonPath.includes('\\'))
      ? resolve(pythonPath)
      : pythonPath;
    this.timeoutMs = timeoutMs;
  }

  async verifyModels(modelsDirectory) {
    if (!modelsDirectory) fail('KOKORO_MODELS_MISSING', 'Informe --models-dir com os modelos Kokoro preparados localmente.');
    let directory;
    try {
      directory = await resolve(modelsDirectory);
    } catch {
      fail('KOKORO_MODELS_MISSING', 'A pasta local de modelos não está disponível.');
    }
    const modelPath = await verifyAsset(directory, MODEL_FILES.model);
    const voicesPath = await verifyAsset(directory, MODEL_FILES.voices);
    return {
      directory,
      modelPath,
      voicesPath,
      model: 'kokoro-v1.0',
      modelSha256: MODEL_FILES.model.sha256,
      voicesSha256: MODEL_FILES.voices.sha256,
    };
  }

  async synthesizeBeats({ model, outputDirectory, beats, voice, speed }) {
    const timeoutMs = Math.min(Math.max(this.timeoutMs, 1_000), MAX_TIMEOUT_MS);
    const request = JSON.stringify({
      model_path: model.modelPath,
      voices_path: model.voicesPath,
      output_dir: outputDirectory,
      beats: beats.map(({ id, naracao }) => ({ id, text: naracao })),
      voice,
      speed,
    });
    if (Buffer.byteLength(request, 'utf8') > MAX_CHILD_OUTPUT) {
      fail('TTS_REQUEST_TOO_LARGE', 'O roteiro excede o limite de texto da síntese local.');
    }
    const args = process.platform === 'linux'
      ? [OFFLINE_RUNNER_PATH, this.pythonPath, BRIDGE_PATH]
      : [BRIDGE_PATH];
    const { stdout } = await runProcess(this.pythonPath, args, {
      cwd: outputDirectory,
      stdin: request,
      timeoutMs,
      captureStdout: true,
      maxOutputBytes: MAX_CHILD_OUTPUT,
    });
    let result;
    try {
      result = JSON.parse(stdout);
    } catch {
      fail('KOKORO_INVALID_RESPONSE', 'O runtime local não retornou um relatório de síntese válido.');
    }
    if (!result?.ok) {
      const code = result?.error?.code;
      fail('KOKORO_SYNTHESIS_FAILED', `A síntese local falhou (${typeof code === 'string' ? code : 'sem código'}); verifique a preparação local e a voz selecionada.`);
    }
    const runtimeProviders = result.runtime?.providers;
    if (result.provider !== this.name || result.model !== model.model
      || result.model_sha256 !== model.modelSha256 || result.voices_sha256 !== model.voicesSha256
      || result.voice !== voice || result.language !== 'pt-BR' || result.speed !== speed
      || result.runtime?.device !== 'CPUExecutionProvider'
      || !Array.isArray(runtimeProviders) || runtimeProviders.length !== 1
      || runtimeProviders[0] !== 'CPUExecutionProvider'
      || typeof result.provider_version !== 'string' || !result.provider_version.trim()
      || result.runtime?.kokoro_onnx !== result.provider_version) {
      fail('KOKORO_INVALID_RESPONSE', 'O relatório do runtime diverge do provedor, modelo, voz ou idioma solicitados.');
    }
    return result;
  }
}

function validateOptions(options, storyboard, facts) {
  const factual = validarStoryboard(storyboard, facts);
  if (!factual.ok) {
    const details = factual.problemas.slice(0, 12).join(' ');
    fail('FACTUAL_GATE_REJECTED', `O gate factual rejeitou o storyboard antes da síntese: ${details}`);
  }
  if (!Array.isArray(storyboard.beats) || storyboard.beats.length < 3 || storyboard.beats.length > MAX_BEATS) {
    fail('INVALID_STORYBOARD', `O storyboard precisa conter de 3 a ${MAX_BEATS} beats para a síntese local.`);
  }
  if (storyboard.beats.some((beat) => typeof beat?.naracao !== 'string' || !beat.naracao.trim()
    || beat.naracao.length > MAX_TEXT_CHARS || /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/u.test(beat.naracao))) {
    fail('INVALID_NARRATION', `Cada naracao precisa conter até ${MAX_TEXT_CHARS} caracteres imprimíveis; o texto original não é reescrito.`);
  }
  if (storyboard.beats.some((beat) => Object.hasOwn(beat, 'palavras'))) {
    fail('WORD_TIMINGS_PRESENT', 'O TTS gera áudio novo sem alinhamento por palavra; remova palavras[] explicitamente ou use o fluxo de áudio fornecido com tempos fiéis.');
  }
  if (storyboard.beats.some((beat) => Object.hasOwn(beat, 'audio'))) {
    fail('AUDIO_ALREADY_PROVIDED', 'O storyboard já declara áudio fornecido; use npm run render para preservar esse modo ou remova audio de forma explícita para gerar voz Kokoro.');
  }
  if (!VOICES.has(options.voice ?? 'pf_dora')) {
    fail('UNSUPPORTED_VOICE', 'Voz PT-BR inválida. Opções verificadas: pf_dora, pm_alex, pm_santa.');
  }
  const speed = options.speed ?? 1;
  if (typeof speed !== 'number' || !Number.isFinite(speed) || speed < 0.8 || speed > 1.2) {
    fail('INVALID_SPEED', 'A velocidade de fala precisa ficar entre 0,8 e 1,2.');
  }
  if (options.karaoke && typeof options.asrModelsDirectory !== 'string') {
    fail('ASR_MODEL_NOT_CONFIGURED', 'O modo karaoke exige --asr-models-dir com o faster-whisper local preparado.');
  }
}

async function readInput(path, label) {
  if (!path) fail('INVALID_ARGUMENTS', `Informe ${label}.`);
  try {
    const metadata = await stat(path);
    if (!metadata.isFile() || metadata.size > 10_000_000) fail('INVALID_INPUT', `O arquivo ${label} não é regular ou excede 10 MiB.`);
    return JSON.parse(await readFile(path, 'utf8'));
  } catch (error) {
    if (error instanceof TtsError) throw error;
    fail('INVALID_INPUT', `Não foi possível ler JSON válido em ${label}.`);
  }
}

async function ensureNewOutputDirectory(path) {
  const target = resolve(path);
  try {
    await lstat(target);
  } catch (error) {
    if (error?.code === 'ENOENT') return target;
    fail('OUTPUT_UNAVAILABLE', 'Não foi possível verificar a pasta de saída informada.');
  }
  fail('OUTPUT_EXISTS', 'A pasta de saída já existe; escolha uma pasta nova para não substituir arquivos anteriores.');
}

function writeJson(path, value) {
  return writeFile(path, `${JSON.stringify(value, null, 2)}\n`, { encoding: 'utf8', mode: 0o600, flag: 'wx' });
}

async function validateGeneratedAudio({ stageDirectory, beat, index, report, sourceText, ffprobePath, ffmpegPath }) {
  const filename = `beat-${String(index + 1).padStart(3, '0')}.wav`;
  const expectedRelative = `audio/${filename}`;
  if (report?.id !== beat.id || report?.file !== expectedRelative
    || report?.text_sha256 !== createHash('sha256').update(sourceText, 'utf8').digest('hex')
    || !Number.isFinite(report?.duration) || report.duration <= 0
    || !Number.isFinite(report?.signal?.peak) || report.signal.peak < 0.01
    || !Number.isFinite(report?.signal?.rms) || report.signal.rms < 0.003
    || !Number.isFinite(report?.signal?.active_ratio) || report.signal.active_ratio < 0.35
    || !Number.isFinite(report?.signal?.spectral_entropy) || report.signal.spectral_entropy < 0.12) {
    fail('KOKORO_INVALID_AUDIO', `A verificação do WAV do beat ${index + 1} falhou; a fonte ou o sinal não corresponde ao contrato.`);
  }
  const path = join(stageDirectory, 'audio', filename);
  let metadata;
  try {
    metadata = await lstat(path);
  } catch {
    fail('KOKORO_INVALID_AUDIO', `O WAV do beat ${index + 1} não foi produzido.`);
  }
  if (!metadata.isFile() || metadata.isSymbolicLink() || metadata.size <= 44 || metadata.size > MAX_AUDIO_BYTES
    || metadata.size !== report.bytes) {
    fail('KOKORO_INVALID_AUDIO', `O WAV do beat ${index + 1} está vazio, incompleto ou excede o limite.`);
  }
  const digest = await hashFile(path);
  if (digest !== report.sha256) fail('KOKORO_INVALID_AUDIO', `O hash do WAV do beat ${index + 1} diverge do relatório de síntese.`);

  const { stdout } = await runProcess(ffprobePath, [
    '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path,
  ], { captureStdout: true, timeoutMs: 30_000 });
  let probe;
  try {
    probe = JSON.parse(stdout);
  } catch {
    fail('KOKORO_INVALID_AUDIO', `FFprobe não conseguiu ler o WAV do beat ${index + 1}.`);
  }
  const audio = probe?.streams?.find((stream) => stream.codec_type === 'audio');
  const measured = Number(probe?.format?.duration);
  if (audio?.codec_name !== 'pcm_s16le' || Number(audio.sample_rate) !== 24_000 || Number(audio.channels) !== 1
    || !Number.isFinite(measured) || measured <= 0 || Math.abs(measured - report.duration) > 1 / 10_000) {
    fail('KOKORO_INVALID_AUDIO', `FFprobe encontrou WAV incompatível no beat ${index + 1}.`);
  }
  probe.format.filename = expectedRelative;
  await runProcess(ffmpegPath, ['-hide_banner', '-v', 'error', '-i', path, '-f', 'null', '-'], { timeoutMs: 30_000 });
  return { ...report, duration: measured, bytes: metadata.size, sha256: digest, ffprobe: probe };
}

async function probeMedia(path, { ffprobePath, ffmpegPath, kind }) {
  const { stdout } = await runProcess(ffprobePath, ['-v', 'error', '-show_streams', '-show_format', '-of', 'json', path], {
    captureStdout: true,
    timeoutMs: 30_000,
  });
  let probe;
  try {
    probe = JSON.parse(stdout);
  } catch {
    fail('MEDIA_PROBE_FAILED', `FFprobe não retornou JSON válido para ${kind}.`);
  }
  if (!Array.isArray(probe?.streams) || !Number.isFinite(Number(probe?.format?.duration)) || Number(probe.format.duration) <= 0) {
    fail('MEDIA_PROBE_FAILED', `FFprobe não encontrou streams e duração finita em ${kind}.`);
  }
  if (kind === 'video') {
    const video = probe.streams.find((stream) => stream.codec_type === 'video');
    const audio = probe.streams.find((stream) => stream.codec_type === 'audio');
    if (video?.codec_name !== 'h264' || video.pix_fmt !== 'yuv420p' || video.avg_frame_rate !== '25/1'
      || !audio || audio.codec_name !== 'aac' || Number(audio.sample_rate) !== 48_000 || Number(audio.channels) !== 2) {
      fail('MEDIA_PROBE_FAILED', 'FFprobe não encontrou H.264 25 fps e AAC estéreo a 48 kHz no vídeo gerado.');
    }
    const loudness = await runProcess(ffmpegPath, [
      '-hide_banner', '-nostats', '-i', path, '-vn',
      '-af', 'loudnorm=I=-14.5:TP=-1.75:LRA=11:print_format=json', '-f', 'null', '-',
    ], { captureStderr: true, timeoutMs: 60_000, maxOutputBytes: 64_000 });
    const jsonBlock = loudness.stderr.match(/\{\s*"input_i"[\s\S]*?\}/u)?.[0];
    if (!jsonBlock) fail('LOUDNESS_PROBE_FAILED', 'FFmpeg não retornou métricas de loudness legíveis.');
    let measurements;
    try {
      measurements = JSON.parse(jsonBlock);
    } catch {
      fail('LOUDNESS_PROBE_FAILED', 'FFmpeg retornou métricas de loudness inválidas.');
    }
    const integrated = Number(measurements.input_i);
    const truePeak = Number(measurements.input_tp);
    if (!Number.isFinite(integrated) || integrated < -15.5 || integrated > -13.5
      || !Number.isFinite(truePeak) || truePeak > -1.75) {
      fail('LOUDNESS_OUT_OF_RANGE', `O loudness/true peak do áudio AAC está fora da faixa aceita (${integrated} LUFS; ${truePeak} dBTP).`);
    }
    return { probe, loudness: measurements };
  }
  return { probe };
}

async function prepareAndRender({
  factsPath,
  storyboardPath,
  modelsDirectory,
  outputDirectory,
  voice = 'pf_dora',
  speed = 1,
  pythonPath,
  karaoke = false,
  asrModelsDirectory,
  asrPythonPath,
  asrProvider,
  ffmpegPath = process.env.FFMPEG_PATH || 'ffmpeg',
  ffprobePath = process.env.FFPROBE_PATH || 'ffprobe',
  provider: suppliedProvider,
  render = false,
} = {}) {
  const [facts, storyboard] = await Promise.all([
    readInput(factsPath, 'facts.json'),
    readInput(storyboardPath, 'storyboard.json'),
  ]);
  const options = { voice, speed, karaoke, asrModelsDirectory };
  validateOptions(options, storyboard, facts);
  if (karaoke && !render) fail('KARAOKE_RENDER_REQUIRED', 'O modo karaoke integrado exige geração de MP4 para validar a legenda temporizada.');
  if (!outputDirectory) fail('INVALID_ARGUMENTS', 'Informe --output-dir com uma nova pasta local.');

  const provider = suppliedProvider ?? new KokoroOnnxProvider({ pythonPath: pythonPath ?? defaultPythonPath() });
  let model;
  try {
    model = await provider.verifyModels(modelsDirectory);
  } catch (error) {
    if (error instanceof TtsError) throw error;
    fail('KOKORO_MODELS_INVALID', 'Os modelos locais não puderam ser verificados.');
  }
  const targetDirectory = await ensureNewOutputDirectory(outputDirectory);
  const parentDirectory = dirname(targetDirectory);
  await mkdir(parentDirectory, { recursive: true });
  const stageDirectory = await mkdtemp(join(parentDirectory, '.kinetostory-tts-'));
  try {
    await mkdir(join(stageDirectory, 'audio'), { mode: 0o700 });
    const generated = await provider.synthesizeBeats({
      model,
      outputDirectory: stageDirectory,
      beats: storyboard.beats,
      voice,
      speed,
    });
    const runtimeProviders = generated?.runtime?.providers;
    if (!generated || generated.provider !== provider.name || generated.model !== model.model
      || typeof generated.provider_version !== 'string' || !generated.provider_version.trim()
      || generated.runtime?.kokoro_onnx !== generated.provider_version
      || generated.runtime?.device !== 'CPUExecutionProvider'
      || !Array.isArray(runtimeProviders) || runtimeProviders.length !== 1
      || runtimeProviders[0] !== 'CPUExecutionProvider'
      || !Array.isArray(generated.beats) || generated.beats.length !== storyboard.beats.length
      || generated.voice !== voice || generated.language !== 'pt-BR' || generated.speed !== speed
      || generated.model_sha256 !== model.modelSha256 || generated.voices_sha256 !== model.voicesSha256) {
      fail('KOKORO_INVALID_RESPONSE', 'A resposta de síntese não corresponde ao pedido e à proveniência verificada.');
    }

    const originalNarrations = storyboard.beats.map((beat) => beat.naracao);
    const audioReports = [];
    for (const [index, beat] of storyboard.beats.entries()) {
      const report = await validateGeneratedAudio({
        stageDirectory,
        beat,
        index,
        report: generated.beats[index],
        sourceText: originalNarrations[index],
        ffprobePath,
        ffmpegPath,
      });
      const original = beat.naracao;
      beat.duracao = report.duration;
      beat.audio = {
        arquivo: report.file,
        legenda_modo: 'beat',
        provedor: generated.provider,
        voz: voice,
        idioma: 'pt-BR',
        velocidade: speed,
        modelo: generated.model,
        modelo_sha256: generated.model_sha256,
        pacote_vozes_sha256: generated.voices_sha256,
        arquivo_sha256: report.sha256,
        duracao_segundos: report.duration,
        sample_rate: report.signal.sample_rate,
      };
      if (beat.naracao !== original || Object.hasOwn(beat, 'palavras')) {
        fail('SOURCE_TEXT_CHANGED', `O texto-fonte do beat ${index + 1} foi alterado durante a síntese.`);
      }
      audioReports.push(report);
    }
    storyboard.duracao_total = audioReports.reduce((sum, report) => sum + report.duration, 0);

    let alignmentReport = null;
    const alignmentBeats = [];
    if (karaoke) {
      alignmentReport = await alignAudioBeats({
        beats: storyboard.beats.map((beat, index) => ({
          id: beat.id,
          sourceText: originalNarrations[index],
          audioPath: join(stageDirectory, 'audio', `beat-${String(index + 1).padStart(3, '0')}.wav`),
          duration: audioReports[index].duration,
        })),
        modelDirectory: asrModelsDirectory,
        pythonPath: asrPythonPath,
        provider: asrProvider,
      });
      await mkdir(join(stageDirectory, 'alignment'), { mode: 0o700 });
      for (const [index, alignedBeat] of alignmentReport.beats.entries()) {
        const reportFile = `alignment/beat-${String(index + 1).padStart(3, '0')}.json`;
        await writeFile(join(stageDirectory, reportFile), alignedBeat.reportText, { encoding: 'utf8', mode: 0o600, flag: 'wx' });
        const beat = storyboard.beats[index];
        beat.palavras = alignedBeat.fragments;
        beat.audio.legenda_modo = 'karaoke';
        beat.audio.alinhamento = {
          audio_sha256: alignedBeat.audioSha256,
          texto_sha256: alignedBeat.textSha256,
          timings_sha256: alignedBeat.timingsSha256,
          relatorio_sha256: alignedBeat.reportSha256,
          relatorio: reportFile,
          modelo: alignmentReport.model,
          modelo_revisao: alignmentReport.revision,
        };
        if (beat.naracao !== originalNarrations[index]) {
          fail('SOURCE_TEXT_CHANGED', `A narração original do beat ${index + 1} mudou durante o alinhamento ASR.`);
        }
        alignmentBeats.push({
          id: beat.id,
          report: reportFile,
          report_sha256: alignedBeat.reportSha256,
          timings_sha256: alignedBeat.timingsSha256,
          metrics: alignedBeat.report.metrics,
        });
      }
      const derivedValidation = validarStoryboard(storyboard, facts);
      if (!derivedValidation.ok) {
        const details = derivedValidation.problemas.slice(0, 12).join(' ');
        fail('DERIVED_STORYBOARD_REJECTED', `O gate factual rejeitou o storyboard derivado após alinhamento: ${details}`);
      }
    }

    const derivedStoryboardPath = join(stageDirectory, karaoke ? 'storyboard.karaoke.json' : 'storyboard.kokoro.json');
    await writeJson(derivedStoryboardPath, storyboard);

    const rendered = [];
    const finalReports = [];
    if (render) {
      for (const format of ['9:16', '16:9']) {
        const suffix = format.replace(':', 'x');
        const videoPath = join(stageDirectory, `video-${suffix}.mp4`);
        const captionsPath = join(stageDirectory, `video-${suffix}.srt`);
        const result = await renderStoryboard({
          factsPath,
          storyboardPath: derivedStoryboardPath,
          format,
          outputPath: videoPath,
          captionsPath,
          ffmpegPath,
          ffprobePath,
        });
        const videoProbe = await probeMedia(videoPath, { ffprobePath, ffmpegPath, kind: 'video' });
        videoProbe.probe.format.filename = `video-${suffix}.mp4`;
        await writeJson(join(stageDirectory, `ffprobe-${suffix}.json`), videoProbe.probe);
        rendered.push({ ...result, path: `video-${suffix}.mp4`, captionsPath: `video-${suffix}.srt` });
        finalReports.push({ format, timeline: result.timeline, loudness: videoProbe.loudness });
      }
    }

    const manifest = {
      provider: generated.provider,
      provider_version: generated.provider_version,
      model: generated.model,
      model_sha256: generated.model_sha256,
      voices_sha256: generated.voices_sha256,
      voice,
      language: generated.language,
      speed,
      runtime: generated.runtime,
      synthesis_seconds: generated.duration_seconds,
      peak_rss_bytes: generated.peak_rss_bytes,
      human_listening_review: 'not performed',
      beats: audioReports.map((report) => ({
        id: report.id,
        file: report.file,
        duration_seconds: report.duration,
        sample_rate: report.signal.sample_rate,
        bytes: report.bytes,
        sha256: report.sha256,
        source_text_sha256: report.text_sha256,
        signal: report.signal,
        ffprobe_report: `ffprobe-${report.file.replaceAll('/', '-')}.json`,
      })),
      outputs: finalReports,
    };
    if (alignmentReport) {
      manifest.asr = {
        provider: alignmentReport.model,
        model_revision: alignmentReport.revision,
        faster_whisper_version: alignmentReport.fasterWhisperVersion,
        ctranslate2_version: alignmentReport.ctranslate2Version,
        runtime: {
          device: alignmentReport.device,
          requested_compute_type: alignmentReport.requestedComputeType,
          compute_type: alignmentReport.computeType,
        },
        timing: alignmentReport.timing,
        beats: alignmentBeats,
        policy: 'textual and temporal validation are separate; raw ASR is diagnostic only; captions use source narration',
      };
    }
    if (facts.classificacao_dados === 'fixture_sintetica') manifest.synthetic_data_fixture = true;
    await writeJson(join(stageDirectory, 'metadata.json'), manifest);
    for (const report of audioReports) {
      await writeJson(join(stageDirectory, `ffprobe-${report.file.replaceAll('/', '-')}.json`), report.ffprobe);
    }

    try {
      await lstat(targetDirectory);
      fail('OUTPUT_EXISTS', 'A pasta de saída apareceu durante a síntese; nenhum arquivo anterior foi substituído.');
    } catch (error) {
      if (error instanceof TtsError) throw error;
      if (error?.code !== 'ENOENT') fail('OUTPUT_PUBLISH_FAILED', 'Não foi possível verificar a pasta final antes da publicação.');
    }
    await rename(stageDirectory, targetDirectory);
    return {
      outputDirectory: targetDirectory,
      storyboardPath: join(targetDirectory, karaoke ? 'storyboard.karaoke.json' : 'storyboard.kokoro.json'),
      provider: generated.provider,
      model: generated.model,
      modelSha256: generated.model_sha256,
      voicesSha256: generated.voices_sha256,
      voice,
      language: generated.language,
      speed,
      synthesisSeconds: generated.duration_seconds,
      peakRssBytes: generated.peak_rss_bytes,
      ...(alignmentReport ? { alignment: { model: alignmentReport.model, revision: alignmentReport.revision, timing: alignmentReport.timing, beats: alignmentBeats } } : {}),
      audio: audioReports.map((report) => ({
        file: report.file,
        duration: report.duration,
        sampleRate: report.signal.sample_rate,
        bytes: report.bytes,
        sha256: report.sha256,
        signal: report.signal,
      })),
      rendered,
    };
  } catch (error) {
    await rm(stageDirectory, { recursive: true, force: true }).catch(() => {});
    if (error instanceof AlignmentError) {
      throw new TtsError(error.code, `O gate de alinhamento ASR rejeitou a narração original: ${error.message}`, error.details);
    }
    if (error instanceof TtsError || error instanceof RenderError) throw error;
    fail('KOKORO_OUTPUT_FAILED', 'A geração local falhou; a pasta final anterior permaneceu intacta.');
  }
}

/** Synthesize verified beats into an atomically published local output folder. */
export async function synthesizeStoryboard(options = {}) {
  return prepareAndRender({ ...options, render: false });
}

/** Synthesize one WAV per beat, then render both aspect ratios from the same derived storyboard. */
export async function generateNarratedVideos(options = {}) {
  return prepareAndRender({ ...options, render: true });
}

export { MODEL_FILES, VOICES };
