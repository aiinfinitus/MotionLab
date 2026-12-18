import asyncio
import os
import subprocess
import edge_tts
from config.settings import BASE_DIR
from utils.ffmpeg_resolver import get_ffmpeg_path

def _normalize_mp3(input_path: str, output_path: str):
    """Garante que o áudio seja MP3, 44100Hz, Stereo, 192k."""
    ffmpeg_exe = get_ffmpeg_path()
    tmp_out = output_path + ".tmp.mp3"
    try:
        cmd = [
            ffmpeg_exe, "-y", "-i", input_path,
            "-ar", "44100",
            "-ac", "2",
            "-ab", "192k",
            "-acodec", "libmp3lame",
            tmp_out
        ]
        # Oculta janela de console no Windows (UX)
        creation_flags = 0
        if os.name == "nt":
            creation_flags = 0x08000000 # subprocess.CREATE_NO_WINDOW

        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            creationflags=creation_flags,
        )
        if proc.returncode != 0 or not os.path.exists(tmp_out):
            err = proc.stderr.decode('utf-8', errors='replace')
            print(f"[Audio Error] _normalize_mp3 falhou.\nComando: {' '.join(cmd)}\nErro: {err}")
            raise RuntimeError(f"FFmpeg falhou na normalização de TTS: {err}")
        
        # Substitui o original pelo normalizado
        if os.path.exists(output_path):
            os.remove(output_path)
        os.rename(tmp_out, output_path)
    finally:
        if os.path.exists(tmp_out):
            try: os.remove(tmp_out)
            except: pass


async def generate_tts_audio(text: str, voice: str, output_path: str):
    """
    Gera um arquivo de áudio a partir do texto via Edge TTS.
    """
    try:
        if not text.strip():
            print("⚠️ Texto de narração vazio. Pulando geração.")
            return None

        if str(voice or "").strip().lower().startswith("kokoro:"):
            from engine.kokoro_tts import generate_kokoro_tts_audio

            print(f"[Audio] Gerando TTS local Kokoro com voz {voice}...")
            await asyncio.to_thread(generate_kokoro_tts_audio, text, voice, output_path)
            return output_path

        print(f"[Audio] Gerando TTS com voz {voice}...")
        communicate = edge_tts.Communicate(text, voice)
        await communicate.save(output_path)
        
        # Validação imediata pós-save
        if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
            raise FileNotFoundError(f"Arquivo não gerado pelo Edge TTS (Voz: {voice})")

        # Normaliza o output do Edge TTS (que vem em taxas variadas)
        _normalize_mp3(output_path, output_path)

        return output_path
    except Exception as e:
        print(f"[Audio Error] Geração de TTS falhou (Voz: {voice}). Erro: {e}")
        if os.path.exists(output_path):
            os.remove(output_path)
        raise e


def get_audio_duration(audio_path: str) -> float:
    """
    Retorna a duração do arquivo de áudio em segundos.
    Usa ffprobe (via slide_render.media_probe). Import lazy para evitar
    circularidade: slide_render.scene_renderer importa este módulo.
    """
    try:
        from slide_render.media_probe import probe_media

        probe = probe_media(audio_path)
        duration = probe.get("audio_duration_sec") or probe.get("duration_sec") or 0.0
        return float(duration) if duration and duration > 0 else 0.0
    except Exception as e:
        print(f"[audio] Erro ao ler duração de {audio_path}: {e}")
        return 0.0
