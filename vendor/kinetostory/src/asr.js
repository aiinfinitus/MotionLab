import { spawn } from 'node:child_process';
import { lstat, realpath, stat } from 'node:fs/promises';
import { dirname, isAbsolute, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const MODEL_ID = 'Systran/faster-whisper-small';
const MODEL_REVISION = '536b0662742c02347bc0e980a01041f333bce120';
const FASTER_WHISPER_VERSION = '1.2.1';
const CTRN_VERSION = '4.9.1';
const MAX_AUDIO_BYTES = 100 * 1024 * 1024;
const MAX_BEATS = 30;
const DEFAULT_TIMEOUT_MS = 600_000;
const BRIDGE_PATH = fileURLToPath(new URL('../scripts/faster_whisper_bridge.py', import.meta.url));

export class AsrError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'AsrError';
    this.code = code;
  }
}

function fail(code, message) {
  throw new AsrError(code, message);
}

export function assertValidLanguageEvidence(actual, index = 0) {
  if (actual?.language_configured !== 'pt'
    || actual.language_detection_independent !== true
    || typeof actual.language_detected !== 'string'
    || !actual.language_detected.trim()
    || !Number.isFinite(actual.language_probability)
    || actual.language_probability < 0 || actual.language_probability > 1) {
    fail('ASR_LANGUAGE_EVIDENCE_INVALID', `A resposta ASR do beat ${index + 1} não contém detecção automática e probabilidade válida entre 0 e 1.`);
  }
  return true;
}

async function validateLocalInputs(modelDirectory, beats) {
  if (typeof modelDirectory !== 'string' || !modelDirectory.trim()) {
    fail('ASR_MODEL_NOT_CONFIGURED', 'O modo karaoke exige --asr-models-dir com o modelo local preparado.');
  }
  if (!Array.isArray(beats) || beats.length < 3 || beats.length > MAX_BEATS) {
    fail('ASR_INVALID_REQUEST', `O ASR exige de 3 a ${MAX_BEATS} beats.`);
  }
  const modelPath = resolve(modelDirectory);
  let modelInfo;
  try {
    modelInfo = await lstat(modelPath);
  } catch {
    fail('ASR_MODEL_MISSING', 'O diretório do modelo local não foi preparado.');
  }
  if (modelInfo.isSymbolicLink() || !modelInfo.isDirectory()) {
    fail('ASR_MODEL_INVALID', 'O diretório local do modelo precisa ser uma pasta regular, sem link simbólico.');
  }

  const normalizedBeats = [];
  const ids = new Set();
  for (const [index, beat] of beats.entries()) {
    if (beat.id === undefined || !['string', 'number'].includes(typeof beat.id) || ids.has(String(beat.id))) {
      fail('ASR_INVALID_REQUEST', `O beat ${index + 1} tem identificador ausente ou duplicado.`);
    }
    ids.add(String(beat.id));
    if (!Number.isFinite(beat.duration) || beat.duration <= 0 || beat.duration > 60) {
      fail('ASR_INVALID_DURATION', `A duração FFprobe do beat ${index + 1} precisa estar entre 0 e 60 segundos.`);
    }
    const requestedAudioPath = resolve(beat.audioPath);
    let requestedInfo;
    try {
      requestedInfo = await lstat(requestedAudioPath);
    } catch {
      fail('ASR_AUDIO_MISSING', `O WAV do beat ${index + 1} não está disponível para o ASR local.`);
    }
    if (requestedInfo.isSymbolicLink()) {
      fail('ASR_AUDIO_INVALID', `O caminho do WAV do beat ${index + 1} não pode ser link simbólico.`);
    }
    let audioPath;
    let metadata;
    try {
      audioPath = await realpath(requestedAudioPath);
      metadata = await stat(audioPath);
    } catch {
      fail('ASR_AUDIO_MISSING', `O WAV do beat ${index + 1} não está disponível para o ASR local.`);
    }
    if (!metadata.isFile() || metadata.size <= 0 || metadata.size > MAX_AUDIO_BYTES) {
      fail('ASR_AUDIO_INVALID', `O WAV do beat ${index + 1} está vazio ou excede 100 MiB.`);
    }
    normalizedBeats.push({ id: beat.id, audioPath, duration: beat.duration });
  }
  return { modelPath, normalizedBeats };
}

function runBridge(pythonPath, request, timeoutMs) {
  return new Promise((resolvePromise, rejectPromise) => {
    const pythonExecutable = pythonPath || (process.platform === 'win32' ? 'python' : 'python3');
    const executable = isAbsolute(pythonExecutable) || pythonExecutable.includes('/') || pythonExecutable.includes('\\')
      ? resolve(pythonExecutable)
      : pythonExecutable;
    let child;
    try {
      child = spawn(executable, [BRIDGE_PATH], {
        cwd: dirname(BRIDGE_PATH),
        shell: false,
        windowsHide: true,
        env: {
          ...process.env,
          HF_HUB_OFFLINE: '1',
          HF_HUB_DISABLE_TELEMETRY: '1',
          TRANSFORMERS_OFFLINE: '1',
          PYTHONHASHSEED: '0',
        },
        stdio: ['pipe', 'pipe', 'ignore'],
      });
    } catch {
      rejectPromise(new AsrError('ASR_RUNTIME_UNAVAILABLE', 'Não foi possível iniciar o runtime Python local do ASR.'));
      return;
    }
    let stdout = '';
    let timedOut = false;
    let tooLarge = false;
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill('SIGKILL');
    }, timeoutMs);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (chunk) => {
      if (stdout.length + chunk.length > 2_000_000) {
        tooLarge = true;
        child.kill('SIGKILL');
      } else {
        stdout += chunk;
      }
    });
    child.once('error', () => {
      clearTimeout(timer);
      rejectPromise(new AsrError('ASR_RUNTIME_UNAVAILABLE', 'O executável Python local não está disponível.'));
    });
    child.once('close', (code) => {
      clearTimeout(timer);
      if (timedOut) {
        rejectPromise(new AsrError('ASR_TIMEOUT', 'A transcrição local excedeu o limite de dez minutos.'));
        return;
      }
      if (tooLarge) {
        rejectPromise(new AsrError('ASR_RESPONSE_TOO_LARGE', 'A resposta local do ASR excedeu o limite permitido.'));
        return;
      }
      let result;
      try {
        result = JSON.parse(stdout);
      } catch {
        rejectPromise(new AsrError('ASR_INVALID_RESPONSE', 'A bridge local não retornou JSON de alinhamento válido.'));
        return;
      }
      if (!result.ok || code !== 0) {
        const codeName = typeof result.code === 'string' ? result.code : 'ASR_RUNTIME_FAILED';
        rejectPromise(new AsrError(codeName, `O ASR local falhou (${codeName}); nenhum alinhamento foi publicado.`));
        return;
      }
      resolvePromise(result);
    });
    const body = JSON.stringify({
      model_dir: request.modelDirectory,
      beats: request.beats.map(({ id, audioPath, duration }) => ({ id, audio_path: audioPath, duration })),
      language_expected: 'pt',
    });
    if (Buffer.byteLength(body, 'utf8') > 64_000) {
      child.kill('SIGKILL');
      clearTimeout(timer);
      rejectPromise(new AsrError('ASR_REQUEST_TOO_LARGE', 'A solicitação local excede o limite de 64 KiB.'));
      return;
    }
    child.stdin.end(body);
  });
}

export class FasterWhisperProvider {
  constructor({ pythonPath = (process.platform === 'win32' ? 'python' : 'python3'), timeoutMs = DEFAULT_TIMEOUT_MS } = {}) {
    this.pythonPath = pythonPath;
    this.timeoutMs = timeoutMs;
    this.name = 'faster-whisper';
  }

  async transcribeBeats({ modelDirectory, beats }) {
    const { modelPath, normalizedBeats } = await validateLocalInputs(modelDirectory, beats);
    const result = await runBridge(this.pythonPath, {
      modelDirectory: modelPath,
      beats: normalizedBeats,
    }, this.timeoutMs);
    if (result.model !== MODEL_ID || result.revision !== MODEL_REVISION
      || result.faster_whisper_version !== FASTER_WHISPER_VERSION
      || result.ctranslate2_version !== CTRN_VERSION
      || result.device !== 'cpu' || result.requested_compute_type !== 'int8'
      || !['int8', 'int8_float32'].includes(result.compute_type)
      || !Array.isArray(result.beats) || result.beats.length !== normalizedBeats.length
      || !Number.isFinite(result.timing?.model_load_seconds)
      || !Number.isFinite(result.timing?.transcription_seconds)
      || (result.timing?.peak_rss_bytes !== null && !Number.isFinite(result.timing?.peak_rss_bytes))) {
      fail('ASR_INVALID_RESPONSE', 'O relatório da bridge diverge da versão, revisão, CPU/INT8 ou quantidade solicitada.');
    }
    for (const [index, expected] of normalizedBeats.entries()) {
      const actual = result.beats[index];
      if (String(actual?.id) !== String(expected.id) || actual.duration !== expected.duration
        || !Array.isArray(actual.words) || !actual.words.length
        || typeof actual.raw_transcript !== 'string') {
        fail('ASR_INVALID_RESPONSE', `A resposta da bridge diverge do beat ${index + 1}.`);
      }
      assertValidLanguageEvidence(actual, index);
    }
    return result;
  }
}

export const FASTER_WHISPER_MODEL = Object.freeze({
  id: MODEL_ID,
  revision: MODEL_REVISION,
  version: FASTER_WHISPER_VERSION,
  ctranslate2: CTRN_VERSION,
});
