"""
AnimatedSlidesMaker Desktop — App Flask local
Roda em localhost, abre no navegador automaticamente.
Derivado da base WhiteboardMaker: sem Firebase, Redis, Celery ou R2.

ESTA FASE: licenciamento e autenticação desativados para uso pessoal/local.
O usuário acessa o dashboard diretamente sem login.
"""

import asyncio
import io
import json
import os
import re
import shutil
import time
import uuid
import zipfile
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask, render_template, request, redirect,
    url_for, session, jsonify, send_file, abort
)

from config.settings import (
    BASE_DIR, FLASK_SECRET_KEY, UPLOADS_DIR, VIDEOS_DIR,
    ALLOWED_IMAGE_EXTENSIONS, ALLOWED_AUDIO_EXTENSIONS,
    MAX_BATCH_SIZE, APP_NAME, APP_VERSION, LICENSING_MODE,
    TEMP_DIR, PROJECTS_DIR,
)
from license_client.client import (
    check_license_status,
    get_local_session,
)
from local_render.job_queue import job_manager, JobStatus
from local_render.processor import process_job, process_merge_job
from local_render.slide_processor import process_slide_job, cancel_slide_job
from local_render.pipeline import merge_videos_local
from utils.path_security import (
    is_path_inside,
    validate_upload_path,
    safe_join,
    natural_sort_key,
    PathSecurityError,
)

# ─────────────────────────────────────────────
# Flask setup
# ─────────────────────────────────────────────

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
)
app.secret_key = FLASK_SECRET_KEY

# Diretório gravável para previews de áudio (evita escrita em Program Files)
PREVIEW_AUDIO_DIR = os.path.join(UPLOADS_DIR, "preview_audio")
os.makedirs(PREVIEW_AUDIO_DIR, exist_ok=True)

# Registra processadores de jobs e inicia worker
job_manager.set_processor(process_job)
job_manager.set_merge_processor(process_merge_job)
job_manager.set_slide_processor(process_slide_job)

# Geração de cena narrada via ASM Scene Engine (Phase 9C2)
from local_render.scene_engine import process_scene_generation_job  # noqa: E402
job_manager.set_scene_generation_processor(process_scene_generation_job)

# Fluxo "Novo vídeo com IA" (Phase 10C)
from local_render import ai_video  # noqa: E402
ai_video.register_processors(job_manager)
job_manager.start()

# ─────────────────────────────────────────────
# Opções de mão (assets locais)
# ─────────────────────────────────────────────

HAND_OPTIONS = {
    "default": {
        "label": "Mão Padrão",
        "preview": "/static/hands/hand-default-preview.png",
        "path": os.path.join(BASE_DIR, "assets", "hands", "drawing-hand.png"),
        "mask": os.path.join(BASE_DIR, "assets", "hands", "hand-mask.png"),
        "ox": 0, "oy": 0,
    }
}

# ─────────────────────────────────────────────
# Decorators
# ─────────────────────────────────────────────

def _is_personal_use() -> bool:
    return str(LICENSING_MODE).lower() == "disabled-personal-use"


def login_required(f):
    """No modo pessoal, ignora login e abre a interface principal."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if _is_personal_use():
            return f(*args, **kwargs)
        if not session.get("logged_in"):
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return decorated


def license_required(f):
    """Verifica licença antes de permitir geração de vídeo.

    No modo pessoal, licença é sempre considerada válida.
    """
    @wraps(f)
    def decorated(*args, **kwargs):
        if _is_personal_use():
            return f(*args, **kwargs)
        authorized, message = check_license_status()
        if not authorized:
            return jsonify({"error": "license_required", "message": message}), 403
        return f(*args, **kwargs)
    return decorated

# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────

def _allowed_image(filename: str) -> bool:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in ALLOWED_IMAGE_EXTENSIONS


def _allowed_video(filename: str) -> bool:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext == "mp4"


def _safe_filename(filename: str) -> str:
    """Remove caracteres perigosos e normaliza nomes de arquivo."""
    import re
    base = os.path.basename(filename)
    name, _, ext = base.rpartition(".")
    safe = re.sub(r"[^\w\-_.]", "_", name or base)
    safe = safe.strip("._") or "file"
    return f"{safe}.{ext}" if ext else safe


def _save_upload(file, subdir: str = UPLOADS_DIR) -> str:
    ext = file.filename.rsplit(".", 1)[-1].lower()
    filename = f"{uuid.uuid4().hex}.{ext}"
    path = os.path.join(subdir, filename)
    file.save(path)
    return path


def _normalize_audio(file) -> str:
    """Salva e converte áudio para MP3 via ffmpeg com parâmetros fixos (44.1kHz, Stereo, 192k)."""
    import subprocess
    from utils.ffmpeg_resolver import get_ffmpeg_path
    
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    src = os.path.join(UPLOADS_DIR, f"{uuid.uuid4().hex}.{ext}")
    dst = os.path.join(UPLOADS_DIR, f"{uuid.uuid4().hex}.mp3")
    file.save(src)
    
    ffmpeg_exe = get_ffmpeg_path()
    try:
        # Normalização Absoluta: MP3, 44100Hz, Stereo, 192k
        cmd = [
            ffmpeg_exe, "-y", "-i", src,
            "-vn",
            "-ar", "44100",
            "-ac", "2",
            "-ab", "192k",
            "-acodec", "libmp3lame",
            dst
        ]
        
        # Oculta janela de console no Windows (UX)
        creation_flags = 0
        if os.name == "nt":
            creation_flags = 0x08000000 # subprocess.CREATE_NO_WINDOW

        proc = subprocess.run(cmd, capture_output=True, timeout=60, creationflags=creation_flags)
        
        if os.path.exists(src):
            os.remove(src)
            
        if proc.returncode != 0 or not os.path.exists(dst):
            err = proc.stderr.decode('utf-8', errors='replace')
            print(f"[Audio Error] _normalize_audio falhou.\nComando: {' '.join(cmd)}\nErro: {err}")
            raise RuntimeError(f"ffmpeg falhou na normalização: {err}")
            
    except Exception as exc:
        if os.path.exists(src):
            os.remove(src)
        if os.path.exists(dst):
            os.remove(dst)
        raise ValueError(f"Não foi possível processar/normalizar o áudio: {exc}")
        
    return dst


def _normalize_art_filter(value: str) -> str:
    value = (value or "original").strip().lower()
    return value if value in {"original", "bw", "colored_pencil"} else "original"


def _build_params(form, narration_override=None, custom_audio_path=None, audio_source_override=None) -> dict:
    hand_style = form.get("hand_style", "default")
    hand_info = HAND_OPTIONS.get(hand_style, HAND_OPTIONS["default"])

    narration_text = narration_override if narration_override is not None else form.get("narration_text", "")
    audio_source = audio_source_override if audio_source_override is not None else form.get("audio_source", "tts")

    if custom_audio_path and audio_source == "upload" and not (narration_text or "").strip():
        narration_text = "[Áudio personalizado]"

    return {
        "frame_rate": int(form.get("fps", 30)),
        "sketch_duration_sec": float(form.get("sketch_duration", 12)),
        "fill_duration_sec": float(form.get("fill_duration", 6)),
        "draw_mode": form.get("draw_mode", "Apenas Contornos"),
        "hand_path": hand_info["path"],
        "hand_mask_path": hand_info["mask"],
        "hand_ox": hand_info.get("ox", 0),
        "hand_oy": hand_info.get("oy", 0),
        "art_filter": _normalize_art_filter(form.get("art_filter", "original")),
        "narration_text": narration_text,
        "narration_voice": form.get("narration_voice", "pt-BR-FranciscaNeural"),
        "tts_override_path": custom_audio_path if audio_source == "upload" else None,
        "bg_music": form.get("bg_music", "none"),
        "camera_effect": form.get("camera_effect", "estatica"),
        "quality_mode": form.get("quality_mode", "auto"),
        "stroke_width": 2,
        "music_mode": form.get("music_mode", "individual"),
        "audio_source": audio_source,
    }

# ─────────────────────────────────────────────
# Rotas — Públicas
# ─────────────────────────────────────────────

@app.route("/")
def index():
    if _is_personal_use() or session.get("logged_in"):
        return redirect(url_for("home"))
    return redirect(url_for("login_page"))


@app.route("/home")
@login_required
def home():
    """Home do produto — fluxo IA é a ação primária (Phase 10C)."""
    return render_template(
        "home_desktop.html",
        app_name=APP_NAME, app_version=APP_VERSION,
        ai_available=ai_video.ai_creation_available())


@app.route("/novo-video-ia")
@login_required
def novo_video_ia():
    """Wizard 'Novo vídeo com IA' — tópico → storyboard → gerar."""
    return render_template(
        "novo_video_ia.html",
        app_name=APP_NAME, app_version=APP_VERSION,
        ai_available=ai_video.ai_creation_available())


@app.route("/login", methods=["GET"])
def login_page():
    if _is_personal_use() or session.get("logged_in"):
        return redirect(url_for("dashboard"))
    error = request.args.get("error", "")
    return render_template("login_desktop.html", error=error, app_name=APP_NAME, app_version=APP_VERSION)


@app.route("/login", methods=["POST"])
def do_login():
    if _is_personal_use():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login_page", error="Autenticação online não disponível."))


@app.route("/selecionar_licenca", methods=["GET"])
def selecionar_licenca_page():
    if _is_personal_use():
        return redirect(url_for("dashboard"))
    if not session.get("available_licenses"):
        return redirect(url_for("login_page"))
    return render_template(
        "selecionar_licenca.html",
        licenses=session["available_licenses"],
        app_name=APP_NAME,
        app_version=APP_VERSION
    )


@app.route("/selecionar_licenca", methods=["POST"])
def do_selecionar_licenca():
    if _is_personal_use():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login_page", error="Autenticação online não disponível."))


@app.route("/logout", methods=["POST", "GET"])
def logout():
    session.clear()
    if _is_personal_use():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login_page"))

# ─────────────────────────────────────────────
# Rotas — Dashboard e Páginas
# ─────────────────────────────────────────────

@app.route("/dashboard")
@login_required
def dashboard():
    local_session = get_local_session()
    license_data = (local_session or {}).get("license_data", {})
    if _is_personal_use():
        license_badge = "Uso pessoal"
    elif license_data:
        license_badge = "✓ Licenciado"
    else:
        license_badge = ""
    return render_template(
        "dashboard_desktop.html",
        user_name=session.get("user_name", ""),
        user_email=session.get("user_email", ""),
        hand_options=HAND_OPTIONS,
        license_data=license_data,
        license_badge=license_badge,
        app_name=APP_NAME,
        app_version=APP_VERSION,
    )


@app.route("/meus_videos")
@login_required
def meus_videos():
    jobs = job_manager.list_jobs()
    completed = [j for j in jobs if j["status"] == JobStatus.COMPLETED]
    return render_template(
        "meus_videos_desktop.html",
        user_name=session.get("user_name", ""),
        videos=completed,
        app_name=APP_NAME,
    )


@app.route("/license_info")
@login_required
def license_info():
    """Retorna informações da licença atual para o frontend."""
    local_session = get_local_session()
    if not local_session:
        return jsonify({"error": "Nenhuma sessão ativa."}), 401
    return jsonify({
        "license_key": local_session.get("license_key"),
        "license_data": local_session.get("license_data", {}),
        "last_validated_at": local_session.get("last_validated_at"),
        "machine_id": local_session.get("machine_id"),
        "mode": LICENSING_MODE,
    })

# ─────────────────────────────────────────────
# Rotas — Geração de Vídeo
# ─────────────────────────────────────────────

@app.route("/upload", methods=["POST"])
@login_required
@license_required
def upload():
    """Recebe imagem + parâmetros, enfileira job localmente."""
    file = request.files.get("file")
    if not file or not _allowed_image(file.filename):
        return jsonify({"error": "Arquivo inválido. Use PNG, JPG ou WEBP."}), 400

    filepath = _save_upload(file)

    custom_audio_path = None
    custom_audio = request.files.get("custom_audio")
    if custom_audio and custom_audio.filename:
        try:
            custom_audio_path = _normalize_audio(custom_audio)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    params = _build_params(request.form, custom_audio_path=custom_audio_path)
    job_id = job_manager.enqueue(filepath, params)
    return jsonify({"job_id": job_id})


@app.route("/upload_batch", methods=["POST"])
@login_required
@license_required
def upload_batch():
    """Recebe múltiplas imagens e enfileira um job por imagem."""
    files = request.files.getlist("files")
    if not files:
        return jsonify({"error": "Nenhum arquivo enviado."}), 400
    if len(files) > MAX_BATCH_SIZE:
        return jsonify({"error": f"Máximo de {MAX_BATCH_SIZE} imagens por lote."}), 400

    textos = request.form.getlist("textos[]")
    audio_sources = request.form.getlist("audio_sources[]")
    custom_audios = request.files.getlist("custom_audios[]")

    job_ids = []
    for i, f in enumerate(files[:MAX_BATCH_SIZE]):
        if not _allowed_image(f.filename):
            continue

        filepath = _save_upload(f)
        specific_text = textos[i] if i < len(textos) else ""
        audio_source = audio_sources[i] if i < len(audio_sources) else "tts"
        custom_audio = custom_audios[i] if i < len(custom_audios) else None
        custom_audio_path = None

        if audio_source == "upload":
            if not custom_audio or not custom_audio.filename:
                return jsonify({"error": f"Selecione um áudio para a cena {i + 1}."}), 400
            try:
                custom_audio_path = _normalize_audio(custom_audio)
            except ValueError as exc:
                return jsonify({"error": f"Cena {i + 1}: {str(exc)}"}), 400

        params = _build_params(
            request.form,
            narration_override=specific_text,
            custom_audio_path=custom_audio_path,
            audio_source_override=audio_source,
        )
        job_ids.append(job_manager.enqueue(filepath, params))

    return jsonify({"job_ids": job_ids})


@app.route("/status/<job_id>")
@login_required
def job_status(job_id):
    """Retorna status do job para polling do frontend."""
    data = job_manager.get_status(job_id)
    if not data:
        return jsonify({"status": "not_found"}), 404
    return jsonify(data)


@app.route("/queue_stats")
@login_required
def queue_stats():
    return jsonify(job_manager.get_queue_stats())


@app.route("/download/<job_id>")
@login_required
def download_video(job_id):
    """Serve o vídeo gerado para download."""
    data = job_manager.get_status(job_id)
    if not data or data.get("status") != JobStatus.COMPLETED:
        abort(404)
    video_path = (data.get("result") or {}).get("video_path")
    if not video_path or not os.path.exists(video_path):
        abort(404)
    return send_file(
        video_path,
        as_attachment=True,
        download_name=f"AnimatedSlidesMaker_{job_id[:8]}.mp4",
        mimetype="video/mp4",
    )


@app.route("/stream/<job_id>")
@login_required
def stream_video(job_id):
    """Serve o vídeo gerado para exibição inline no player."""
    data = job_manager.get_status(job_id)
    if not data or data.get("status") != JobStatus.COMPLETED:
        abort(404)
    video_path = (data.get("result") or {}).get("video_path")
    if not video_path or not os.path.exists(video_path):
        abort(404)
    # as_attachment=False permite que o browser reproduza no <video> tag
    return send_file(video_path, mimetype="video/mp4")


@app.route("/download_zip", methods=["POST"])
@login_required
def download_zip():
    """Recebe lista de job_ids e devolve ZIP com todos os vídeos prontos."""
    data = request.get_json(silent=True) or {}
    job_ids = data.get("job_ids", [])
    if not job_ids:
        abort(400)

    buf = io.BytesIO()
    added = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, job_id in enumerate(job_ids, start=1):
            job_data = job_manager.get_status(job_id)
            if not job_data or job_data.get("status") != JobStatus.COMPLETED:
                continue
            video_path = (job_data.get("result") or {}).get("video_path")
            if video_path and os.path.exists(video_path):
                zf.write(video_path, f"AnimatedSlidesMaker_{i:02d}_{job_id[:6]}.mp4")
                added += 1

    if added == 0:
        abort(404)

    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="AnimatedSlidesMaker_lote.zip", mimetype="application/zip")


def _video_entry(job: dict) -> dict:
    """Monta a linha de exibição de um job para a tela Meus Vídeos."""
    params = job.get("params") or {}
    result = job.get("result") or {}
    video_path = result.get("video_path")
    label = params.get("label") or ""
    name = label or (os.path.basename(video_path) if video_path else
                     f"Job {job['job_id'][:8]}")
    size_bytes = None
    file_missing = True
    if video_path and os.path.isfile(video_path):
        file_missing = False
        try:
            size_bytes = os.path.getsize(video_path)
        except OSError:
            pass
    return {
        "job_id": job["job_id"],
        "status": job.get("status"),
        "name": name,
        "size_bytes": size_bytes,
        "file_missing": file_missing,
        "created_at": job.get("created_at"),
        "finished_at": job.get("finished_at"),
        "error": job.get("error"),
    }


@app.route("/api/videos")
@login_required
def api_videos():
    """Lista vídeos gerados (jobs com histórico), do mais recente ao antigo."""
    jobs = job_manager.list_jobs()
    return jsonify({"videos": [_video_entry(j) for j in jobs]})


@app.route("/api/video/delete/<job_id>", methods=["POST"])
@login_required
def delete_video(job_id):
    """
    Exclui um vídeo gerado e seu registro do histórico.

    Regras: job precisa existir; jobs ativos (queued/processing) são
    recusados. O MP4 só é apagado se estiver dentro de VIDEOS_DIR —
    paths arbitrários gravados no histórico nunca são confiados. Se o
    arquivo já não existir (ou estiver fora do diretório permitido), o
    registro ainda é removido, sinalizado na resposta.
    """
    data = job_manager.get_status(job_id)
    if not data:
        return jsonify({"error": "Job não encontrado."}), 404
    if data.get("status") in (JobStatus.QUEUED, JobStatus.PROCESSING):
        return jsonify({"error": "Não é possível excluir um vídeo em processamento."}), 409

    video_path = (data.get("result") or {}).get("video_path")
    file_deleted = False
    if video_path and os.path.isfile(video_path):
        if is_path_inside(video_path, VIDEOS_DIR) and \
                video_path.lower().endswith(".mp4"):
            try:
                os.remove(video_path)
                file_deleted = True
            except OSError as exc:
                return jsonify({"error": f"Falha ao excluir arquivo: {exc}"}), 500

    result = job_manager.delete_job(job_id)
    if result != "deleted":
        return jsonify({"error": "Job não pôde ser removido do histórico."}), 409
    return jsonify({"ok": True, "job_id": job_id, "file_deleted": file_deleted})


@app.route("/merge_batch", methods=["POST"])
@login_required
@license_required
def merge_batch():
    """Merge síncrono local de múltiplos vídeos já concluídos."""
    data = request.get_json(silent=True) or {}
    job_ids = data.get("job_ids", [])
    bg_music = data.get("bg_music", "none")

    if not job_ids:
        return jsonify({"error": "Nenhum vídeo para mesclar."}), 400

    video_paths = []
    for jid in job_ids:
        jd = job_manager.get_status(jid)
        if jd and jd.get("status") == JobStatus.COMPLETED:
            vp = (jd.get("result") or {}).get("video_path")
            if vp and os.path.exists(vp):
                video_paths.append(vp)

    if not video_paths:
        return jsonify({"error": "Nenhum vídeo pronto para mesclar."}), 400

    output_path, message = merge_videos_local(video_paths, bg_music=bg_music)
    if not output_path:
        return jsonify({"error": message}), 500

    # Registra o vídeo merged como job concluído via API pública do job_manager
    merge_job_id = job_manager.register_completed(
        video_path=output_path,
        label="Merge",
    )

    return jsonify({"ok": True, "job_id": merge_job_id, "message": message}), 200


@app.route("/merge_batch_async", methods=["POST"])
@login_required
@license_required
def merge_batch_async():
    """Merge assíncrono: enfileira o merge como job normal."""
    data = request.get_json(silent=True) or {}
    job_ids = data.get("job_ids", [])
    bg_music = data.get("bg_music", "none")

    if not job_ids:
        return jsonify({"error": "Nenhum vídeo para mesclar."}), 400

    # Enfileira como job de merge
    params = {
        "job_type": "merge",
        "job_ids": job_ids,
        "bg_music": bg_music,
    }
    merge_job_id = job_manager.enqueue(image_path=None, params=params)

    return jsonify({"ok": True, "job_id": merge_job_id}), 200


# ─────────────────────────────────────────────
# Rotas — Áudio
# ─────────────────────────────────────────────

@app.route("/preview_audio", methods=["POST"])
@login_required
def preview_audio():
    """Gera preview de áudio TTS localmente."""
    from slide_project.validator import MAX_NARRATION_LEN, MAX_VOICE_LEN

    data = request.get_json(silent=True) or {}
    text = data.get("text")
    voice = data.get("voice")

    if not isinstance(text, str) or not text.strip():
        return jsonify({"error": "Texto vazio para prévia de áudio."}), 400
    if len(text) > MAX_NARRATION_LEN:
        return jsonify({"error": "Texto excede o tamanho máximo para prévia."}), 400
    text = text.strip()

    if voice is None:
        voice = "pt-BR-FranciscaNeural"
    if not isinstance(voice, str) or not voice.strip():
        return jsonify({"error": "Voz inválida para prévia de áudio."}), 400
    voice = voice.strip()
    if len(voice) > MAX_VOICE_LEN:
        return jsonify({"error": "Voz inválida para prévia de áudio."}), 400

    temp_dir = PREVIEW_AUDIO_DIR
    filename = f"preview_{uuid.uuid4().hex}.mp3"
    filepath = os.path.join(temp_dir, filename)

    try:
        from engine.audio import generate_tts_audio

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(generate_tts_audio(text, voice, filepath))
        finally:
            loop.close()
    except Exception as e:
        return jsonify({"error": f"Erro ao gerar preview: {e}"}), 500

    # Limpeza leve de previews antigos para não crescer disco indefinidamente.
    _cleanup_old_preview_audio_files(max_age_seconds=24 * 3600)

    url = url_for("preview_audio_file", filename=filename)
    return jsonify({"url": url})


@app.route("/preview_audio_file/<filename>", methods=["GET"])
@login_required
def preview_audio_file(filename: str):
    """Serve preview de áudio a partir de diretório de usuário (AppData)."""
    if not filename.startswith("preview_") or not filename.endswith(".mp3"):
        abort(404)
    if "/" in filename or "\\" in filename or ".." in filename:
        abort(404)

    filepath = os.path.join(PREVIEW_AUDIO_DIR, filename)
    if not os.path.exists(filepath):
        abort(404)
    return send_file(filepath, mimetype="audio/mpeg")


def _cleanup_old_preview_audio_files(max_age_seconds: int = 86400) -> None:
    """Remove previews antigos sem interromper fluxo principal."""
    try:
        now = time.time()
        for name in os.listdir(PREVIEW_AUDIO_DIR):
            if not name.startswith("preview_") or not name.endswith(".mp3"):
                continue
            path = os.path.join(PREVIEW_AUDIO_DIR, name)
            try:
                if not os.path.isfile(path):
                    continue
                if (now - os.path.getmtime(path)) > max_age_seconds:
                    os.remove(path)
            except Exception:
                continue
    except Exception:
        return


# ─────────────────────────────────────────────
# Rotas — Verificação de licença e versão
# ─────────────────────────────────────────────

@app.route("/check_update")
@login_required
def check_update_route():
    """Update desativado no modo pessoal."""
    return jsonify({
        "has_update": False,
        "current_version": APP_VERSION,
        "latest_version": APP_VERSION,
        "is_mandatory": False,
        "download_url": None,
        "changelog": None,
        "updates_allowed": True,
    })


@app.route("/check_license")
@login_required
def check_license_route():
    authorized, message = check_license_status()
    return jsonify({"authorized": authorized, "message": message, "mode": LICENSING_MODE})


@app.route('/api/extract_pdf', methods=['POST'])
@login_required
def extract_pdf():
    pdf_file = request.files.get("pdf")
    if not pdf_file:
        return jsonify({"ok": False, "error": "Nenhum arquivo PDF enviado."})

    clean_pdf_margins = str(request.form.get("clean_pdf_margins", "")).lower() in {
        "1", "true", "yes", "on"
    }
    
    try:
        import pypdfium2 as pdfium
        import base64
        import io
        from PIL import ImageDraw

        pdf_bytes = pdf_file.read()
        doc = pdfium.PdfDocument(pdf_bytes)

        try:
            # O limite da batch é 15 no frontend
            page_count = min(len(doc), 15)
            images_b64 = []

            for i in range(page_count):
                page = doc[i]
                try:
                    # Rende a pagina com zoom para maior resolucao
                    bitmap = page.render(scale=2.0)
                    try:
                        img = bitmap.to_pil().convert("RGB")
                    finally:
                        bitmap.close()
                finally:
                    page.close()

                out = io.BytesIO()
                if clean_pdf_margins:
                    draw = ImageDraw.Draw(img)

                    clean_w = max(140, int(img.width * 0.20))
                    clean_h = max(40, int(img.height * 0.035))
                    pad_x = max(8, int(img.width * 0.006))
                    pad_y = max(3, int(img.height * 0.002))

                    draw.rectangle(
                        [
                            img.width - clean_w - pad_x,
                            img.height - clean_h - pad_y,
                            img.width,
                            img.height,
                        ],
                        fill=(255, 255, 255),
                    )

                img.save(out, format="JPEG", quality=92)
                img_data = out.getvalue()

                b64_str = base64.b64encode(img_data).decode("utf-8")
                images_b64.append("data:image/jpeg;base64," + b64_str)
        finally:
            doc.close()

        return jsonify({"ok": True, "images": images_b64})
    except ImportError:
        return jsonify({"ok": False, "error": "Biblioteca de PDF não instalada."})
    except Exception as e:
        return jsonify({"ok": False, "error": f"Erro ao extrair PDF: {str(e)}"})


# ─────────────────────────────────────────────
# Rotas — Vídeos de Slides (Phase 2)
# ─────────────────────────────────────────────

# Constantes de validação de settings
_ALLOWED_FIT_MODES = {"contain", "cover", "stretch"}
_MAX_SCENES = 50
_MAX_WIDTH = 3840
_MAX_HEIGHT = 2160
_MAX_FPS = 120
_MAX_SILENCE = 5.0
_MAX_BG_MUSIC_VOLUME = 1.0
_MAX_MUSIC_FADE_SEC = 10.0
_ALLOWED_MUSIC_EXTENSIONS = {"mp3", "wav", "m4a", "aac", "ogg"}


def _validate_slide_settings(settings_data: dict) -> dict:
    """Valida e normaliza settings do job slide_video."""
    settings = {
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "video_fit_mode": "contain",
        "short_video_mode": "loop",
        "long_video_mode": "cut",
        "silence_before_sec": 0.3,
        "silence_after_sec": 0.7,
        "bg_color": "black",
        "normalize_narration": True,
        "trim_trailing_silence": True,
        "trailing_silence_keep_sec": 0.35,
        "trailing_silence_threshold_db": -45.0,
        "subtitles_enabled": False,
        "subtitle_position": "bottom",
        "subtitle_size": "medium",
        "subtitle_background": True,
    }
    settings.update(settings_data)
    # Fase 8: transição é por cena — settings globais legadas nunca foram
    # consumidas pelo renderer e não podem entrar em SlideVideoRenderSettings.
    settings.pop("transition_type", None)
    settings.pop("transition_duration_sec", None)
    settings.pop("transition_enabled", None)

    # Valida tipos e limites
    try:
        width = int(settings["width"])
        height = int(settings["height"])
        fps = int(settings["fps"])
        silence_before = float(settings["silence_before_sec"])
        silence_after = float(settings["silence_after_sec"])
        bg_music_volume = float(settings.get("bg_music_volume", 0.15))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Setting com tipo inválido: {exc}")

    if not (1 <= width <= _MAX_WIDTH):
        raise ValueError(f"width fora do limite: {width}")
    if not (1 <= height <= _MAX_HEIGHT):
        raise ValueError(f"height fora do limite: {height}")
    if not (1 <= fps <= _MAX_FPS):
        raise ValueError(f"fps fora do limite: {fps}")
    if settings["video_fit_mode"] not in _ALLOWED_FIT_MODES:
        raise ValueError(f"video_fit_mode inválido: {settings['video_fit_mode']}")
    if not (0.0 <= silence_before <= _MAX_SILENCE):
        raise ValueError(f"silence_before_sec fora do limite: {silence_before}")
    if not (0.0 <= silence_after <= _MAX_SILENCE):
        raise ValueError(f"silence_after_sec fora do limite: {silence_after}")
    if not (0.0 <= bg_music_volume <= _MAX_BG_MUSIC_VOLUME):
        raise ValueError(f"bg_music_volume fora do limite: {bg_music_volume}")

    # Legendas (Fase 5) — tipos e enums validados no backend
    from slide_render.subtitles import SUBTITLE_POSITIONS, SUBTITLE_SIZES
    for key in ("subtitles_enabled", "subtitle_background"):
        if not isinstance(settings[key], bool):
            raise ValueError(f"{key} deve ser booleano.")
    if settings["subtitle_position"] not in SUBTITLE_POSITIONS:
        raise ValueError(
            f"subtitle_position inválido: {settings['subtitle_position']}"
        )
    if settings["subtitle_size"] not in SUBTITLE_SIZES:
        raise ValueError(f"subtitle_size inválido: {settings['subtitle_size']}")

    settings["width"] = width
    settings["height"] = height
    settings["fps"] = fps
    settings["silence_before_sec"] = silence_before
    settings["silence_after_sec"] = silence_after
    # bg_music_volume é passado separadamente no payload do job, não no settings
    settings.pop("bg_music_volume", None)
    return settings


@app.route("/videos_de_slides")
@login_required
def videos_de_slides_page():
    """Página mínima para criar vídeos a partir de clipes MP4."""
    return render_template(
        "videos_de_slides.html",
        app_name=APP_NAME,
        app_version=APP_VERSION,
    )


@app.route("/api/slide-video/import", methods=["POST"])
@login_required
def slide_video_import():
    """Recebe vários arquivos MP4 e retorna metadados ordenados naturalmente."""
    from slide_render.media_probe import probe_media

    files = request.files.getlist("videos")
    if not files:
        single = request.files.get("video")
        if single and single.filename:
            files = [single]
    if not files:
        return jsonify({"error": "Nenhum arquivo enviado."}), 400

    uploaded = []
    for f in files:
        if not f or not f.filename:
            continue
        if not _allowed_video(f.filename):
            continue
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(0)
        if size == 0:
            continue
        path = _save_upload(f, subdir=UPLOADS_DIR)
        try:
            probe = probe_media(path)
            uploaded.append({
                "id": uuid.uuid4().hex,
                "original_name": _safe_filename(f.filename),
                "path": path,
                "duration_sec": probe["duration_sec"],
                "width": probe["width"],
                "height": probe["height"],
                "has_audio": probe["has_audio"],
            })
        except Exception as exc:
            try:
                os.remove(path)
            except Exception:
                pass
            return jsonify({"error": f"Arquivo inválido ou corrompido: {f.filename}: {exc}"}), 400

    uploaded.sort(key=lambda x: natural_sort_key(x["original_name"]))
    for i, item in enumerate(uploaded, start=1):
        item["order"] = i

    return jsonify({"scenes": uploaded})


# ── Fase 9C — AnimatedScenePackage v1 via multipart ──────────────────
# Limites do transporte (não são o contrato do package; o core importer
# segue autoridade de schema/mídia). Documentados em
# docs/PHASE_9_SCENE_PACKAGE.md.
MAX_SCENE_PACKAGE_VIDEO_BYTES = 512 * 1024 * 1024          # por MP4
MAX_SCENE_PACKAGE_TOTAL_VIDEO_BYTES = 2 * 1024 * 1024 * 1024  # soma dos MP4s
MAX_SCENE_PACKAGE_AUDIO_BYTES = 256 * 1024 * 1024          # por áudio de narração
MAX_SCENE_PACKAGE_TOTAL_EXTRA_BYTES = 1 * 1024 * 1024 * 1024  # soma narration/*
MAX_SCENE_PACKAGE_JSON_BYTES = 256 * 1024                  # timing/attachment
SCENE_PACKAGE_UPLOAD_OVERHEAD = 4 * 1024 * 1024            # multipart+manifest
_SCENE_PACKAGE_CHUNK = 1024 * 1024                          # 1 MiB
_SCENE_PACKAGE_AUDIO_EXTS = {"wav", "mp3", "m4a", "aac", "ogg", "flac"}


class _ScenePackageUploadTooLarge(Exception):
    """Limite de transporte excedido → HTTP 413."""


def _is_narration_filename(name):
    """Boundary de transporte para recursos de narração v2."""
    low = name.lower()
    if low.endswith((".timing.json", ".attachment.json")):
        return True
    return (".audio." in low
            and low.rsplit(".", 1)[-1] in _SCENE_PACKAGE_AUDIO_EXTS)


def _validate_package_rel_path(rel):
    """
    Boundary de transporte: valida o path POSIX relativo informado pelo
    cliente antes de materializar qualquer arquivo no staging. A
    validação semântica completa continua no core importer.
    """
    if not isinstance(rel, str) or not rel:
        return None
    if "\\" in rel or "\0" in rel or ":" in rel:
        return None
    if rel.startswith("/") or rel.startswith("//"):
        return None
    parts = [p for p in rel.split("/") if p != ""]
    if len(parts) < 2 or any(p in ("..", ".") for p in parts):
        return None
    if parts[0] == "scenes":
        if not parts[-1].lower().endswith(".mp4"):
            return None
        return parts
    if parts[0] == "narration" and len(parts) == 2:
        if not _is_narration_filename(parts[-1]):
            return None
        return parts
    return None


def _copy_upload_bounded(storage, dest_path, per_file_limit,
                         total_remaining, label="Vídeo"):
    """Copia o stream do upload em chunks de 1 MiB.

    Os dois limites são aplicados DENTRO do loop: nenhum byte é escrito
    além do limite por arquivo nem do total restante — mesmo sem
    Content-Length confiável, o staging nunca excede o limite total.
    """
    file_total = 0
    with open(dest_path, "wb") as out:
        while True:
            chunk = storage.stream.read(_SCENE_PACKAGE_CHUNK)
            if not chunk:
                break
            file_total += len(chunk)
            if file_total > per_file_limit:
                raise _ScenePackageUploadTooLarge(
                    f"{label} excede o limite de "
                    f"{per_file_limit // (1024 * 1024)} MiB por arquivo."
                )
            if file_total > total_remaining:
                raise _ScenePackageUploadTooLarge(
                    "Pacote excede o limite total de upload."
                )
            out.write(chunk)
    return file_total


def _scene_package_public_error(exc, request_root):
    """Mensagem pública para erros do core importer.

    ScenePackageMediaError pode encapsular ProbeError com path absoluto
    do staging/usuário — nunca expor filesystem local em HTTP. Erros
    declarativos (schema/version/paths do manifest) seguem legíveis;
    qualquer path absoluto residual vira mensagem genérica.
    """
    from slide_import.scene_package import ScenePackageMediaError
    if isinstance(exc, ScenePackageMediaError):
        return "Mídia do pacote ausente, corrompida ou inválida."
    msg = str(exc)
    for root in (request_root, os.path.realpath(request_root),
                 TEMP_DIR, os.path.realpath(TEMP_DIR),
                 UPLOADS_DIR, os.path.realpath(UPLOADS_DIR)):
        msg = msg.replace(root, "<staging>")
    if re.search(r"[A-Za-z]:[\\/]|\\\\", msg):
        return "Pacote de cenas inválido."
    return msg


def _narration_info_for_ui(timing_path, fallback_duration_ms=None,
                           lead_in_ms=None, tail_hold_ms=None):
    """
    Fase 9C1: metadados neutros de narração para a UI. Lê o timing já
    validado do pacote e expõe apenas campos de produto — nunca paths,
    SHAs nem provider. Falha de leitura degrada para metadados mínimos
    (a integridade continua garantida pelo render gate).
    """
    info = {
        "language": None,
        "duration_ms": fallback_duration_ms,
        "segment_count": None,
        "has_word_timing": False,
        "lead_in_ms": lead_in_ms or 0,
        "tail_hold_ms": tail_hold_ms or 0,
    }
    try:
        with open(timing_path, "r", encoding="utf-8") as fh:
            timing = json.load(fh)
    except Exception:
        return info
    if isinstance(timing, dict):
        lang = timing.get("language")
        if isinstance(lang, str) and lang:
            info["language"] = lang
        dur = timing.get("duration_ms")
        if isinstance(dur, (int, float)):
            info["duration_ms"] = int(dur)
        segs = timing.get("segments")
        if isinstance(segs, list):
            info["segment_count"] = len(segs)
            info["has_word_timing"] = any(
                isinstance(seg, dict)
                and isinstance(seg.get("words"), list)
                and len(seg["words"]) > 0
                for seg in segs)
    return info


def _scenes_from_import_result(result):
    """
    Monta a lista de cenas da UI a partir de um ScenePackageImportResult —
    compartilhada pelo upload manual e pelo auto-import do Scene Engine
    (Fase 9C2). Mesma montagem = mesma semântica de narração.
    """
    scenes = []
    for order, s in enumerate(result.scenes, start=1):
        scene = {
            "id": uuid.uuid4().hex,
            "order": order,
            "original_name": os.path.basename(s.original_name),
            "path": s.imported_video_path,
            "duration_sec": s.duration_sec,
            "width": s.width,
            "height": s.height,
            "has_audio": s.has_audio,
        }
        if s.narration_audio_path:
            scene["narration"] = {
                "audio_path": s.narration_audio_path,
                "timing_path": s.narration_timing_path,
                "attachment_path": s.narration_attachment_path,
                "duration_ms": s.narration_duration_ms,
                "audio_duration_ms": s.narration_audio_duration_ms,
                "audio_sha256": s.narration_audio_sha256,
                "timing_sha256": s.narration_timing_sha256,
                "lead_in_ms": s.narration_lead_in_ms,
                "tail_hold_ms": s.narration_tail_hold_ms,
            }
            # Fase 9C1: metadados neutros para a UI (idioma, precisão do
            # timing, nº de segmentos) — nunca paths, SHAs nem provider.
            scene["narration_info"] = _narration_info_for_ui(
                s.narration_timing_path,
                fallback_duration_ms=s.narration_duration_ms,
                lead_in_ms=s.narration_lead_in_ms,
                tail_hold_ms=s.narration_tail_hold_ms,
            )
        scenes.append(scene)
    return scenes


@app.route("/api/slide-video/import-scene-package", methods=["POST"])
@login_required
def slide_video_import_scene_package():
    """
    Reconstrói um AnimatedScenePackage v1/v2 enviado via multipart em um
    staging temporário controlado e delega toda a validação semântica a
    slide_import.scene_package. O cliente nunca informa um path local.

    Wire format v2: além de video_i/video_path_i, recursos de narração
    chegam como extra_i + extra_path_i (paths sob "narration/").
    """
    import shutil  # noqa: F811 (mantido p/ clareza local do endpoint)

    from slide_import.scene_package import (
        MAX_MANIFEST_BYTES,
        ScenePackageError,
        import_scene_package,
    )
    from slide_project.validator import MAX_SCENES
    from utils.path_security import PathSecurityError, safe_join

    # Fast reject por Content-Length (não é a única defesa)
    cl = request.content_length
    if cl is not None and cl > (
        MAX_SCENE_PACKAGE_TOTAL_VIDEO_BYTES
        + MAX_SCENE_PACKAGE_TOTAL_EXTRA_BYTES
        + MAX_MANIFEST_BYTES
        + SCENE_PACKAGE_UPLOAD_OVERHEAD
    ):
        return jsonify({"error": "Pacote excede o limite total de upload."}), 413

    manifest_file = request.files.get("manifest")
    if manifest_file is None:
        return jsonify({"error": "Campo 'manifest' ausente."}), 400

    raw_count = request.form.get("video_count", "")
    # isascii() antes de isdigit(): dígitos unicode exóticos ("²", "１２")
    # passam em isdigit() mas quebram int() — input inválido é 400, não 500.
    if (not isinstance(raw_count, str) or not raw_count.isascii()
            or not raw_count.isdigit()):
        return jsonify({"error": "video_count inválido ou ausente."}), 400
    video_count = int(raw_count)
    if not 1 <= video_count <= MAX_SCENES:
        return jsonify(
            {"error": f"video_count deve estar entre 1 e {MAX_SCENES}."}), 400

    raw_extra = request.form.get("extra_count", "0")
    if (not isinstance(raw_extra, str) or not raw_extra.isascii()
            or not raw_extra.isdigit()):
        return jsonify({"error": "extra_count inválido."}), 400
    extra_count = int(raw_extra)
    if not 0 <= extra_count <= 3 * MAX_SCENES:
        return jsonify({"error": "extra_count fora do limite."}), 400

    staging_root = os.path.join(TEMP_DIR, "scene_package_uploads")
    request_root = os.path.join(staging_root, uuid.uuid4().hex)
    os.makedirs(request_root)
    import_dir = None
    try:
        # O filename multipart não decide o destino: sempre manifest.json.
        manifest_raw = manifest_file.stream.read(MAX_MANIFEST_BYTES + 1)
        if len(manifest_raw) > MAX_MANIFEST_BYTES:
            raise _ScenePackageUploadTooLarge(
                "manifest.json excede o limite de "
                f"{MAX_MANIFEST_BYTES // (1024 * 1024)} MiB."
            )
        with open(os.path.join(request_root, "manifest.json"), "wb") as fh:
            fh.write(manifest_raw)

        seen_rel = set()
        total_video_bytes = 0
        for i in range(video_count):
            storage = request.files.get(f"video_{i}")
            rel = request.form.get(f"video_path_{i}", "")
            if storage is None or not rel:
                return jsonify(
                    {"error": f"video_{i}/video_path_{i} ausentes."}), 400
            parts = _validate_package_rel_path(rel)
            if parts is None:
                return jsonify(
                    {"error": f"video_path_{i} inválido: {rel!r}."}), 400
            norm = os.path.normcase(rel)
            if norm in seen_rel:
                return jsonify(
                    {"error": f"video_path duplicado: {rel!r}."}), 400
            seen_rel.add(norm)
            dest = safe_join(request_root, *parts)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            written = _copy_upload_bounded(
                storage, dest, MAX_SCENE_PACKAGE_VIDEO_BYTES,
                MAX_SCENE_PACKAGE_TOTAL_VIDEO_BYTES - total_video_bytes)
            if written == 0:
                return jsonify(
                    {"error": f"Vídeo vazio: {rel!r}."}), 400
            total_video_bytes += written

        # v2: recursos de narração sob narration/ (mesmo seen_rel —
        # colisão com path de vídeo é rejeitada).
        total_extra_bytes = 0
        for i in range(extra_count):
            storage = request.files.get(f"extra_{i}")
            rel = request.form.get(f"extra_path_{i}", "")
            if storage is None or not rel:
                return jsonify(
                    {"error": f"extra_{i}/extra_path_{i} ausentes."}), 400
            parts = _validate_package_rel_path(rel)
            if parts is None or parts[0] != "narration":
                return jsonify(
                    {"error": f"extra_path_{i} inválido: {rel!r}."}), 400
            norm = os.path.normcase(rel)
            if norm in seen_rel:
                return jsonify(
                    {"error": f"extra_path duplicado: {rel!r}."}), 400
            seen_rel.add(norm)
            dest = safe_join(request_root, *parts)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            is_json = rel.lower().endswith(".json")
            per_file = (MAX_SCENE_PACKAGE_JSON_BYTES if is_json
                        else MAX_SCENE_PACKAGE_AUDIO_BYTES)
            label = "JSON de narração" if is_json else "Áudio de narração"
            written = _copy_upload_bounded(
                storage, dest, per_file,
                MAX_SCENE_PACKAGE_TOTAL_EXTRA_BYTES - total_extra_bytes,
                label=label)
            if written == 0:
                return jsonify(
                    {"error": f"Recurso de narração vazio: {rel!r}."}), 400
            total_extra_bytes += written

        dest_root = os.path.join(UPLOADS_DIR, "scene_packages")
        result = import_scene_package(request_root, dest_root)
        import_dir = result.import_dir
        try:
            scenes = _scenes_from_import_result(result)
            resp = jsonify({
                "format": result.format,
                "version": result.version,
                "producer": result.producer,
                "scene_count": len(scenes),
                "scenes": scenes,
            })
        except Exception:
            # Falha pós-import: não deixar import final órfão.
            shutil.rmtree(import_dir, ignore_errors=True)
            raise
        import_dir = None  # entregue — não limpar
        return resp
    except _ScenePackageUploadTooLarge as exc:
        return jsonify({"error": str(exc)}), 413
    except ScenePackageError as exc:
        # Detalhe completo no log local; resposta HTTP sanitizada.
        app.logger.warning("Scene package rejeitado: %s", exc)
        return jsonify(
            {"error": _scene_package_public_error(exc, request_root)}), 400
    except PathSecurityError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        app.logger.exception("Falha inesperada no import de scene package")
        return jsonify({"error": "Falha interna ao importar pacote."}), 500
    finally:
        shutil.rmtree(request_root, ignore_errors=True)
        if import_dir:
            shutil.rmtree(import_dir, ignore_errors=True)


# ─────────────────────────────────────────────
# Rotas — Geração de cena via ASM Scene Engine (Phase 9C2)
# ─────────────────────────────────────────────
#
# O Scene Engine roda como processo separado (fronteira estável). O request
# viaja em arquivo JSON dentro do workspace do job; o usuário envia apenas
# o arquivo da cena (.json), o plano de sincronização opcional e metadados
# de narração. A resposta do job já vem com as cenas importadas pelo MESMO
# importer do pacote manual.

MAX_SCENE_SPEC_UPLOAD_BYTES = 1024 * 1024
MAX_SYNC_PLAN_UPLOAD_BYTES = 1024 * 1024
MAX_GEN_BEATS = 50
MAX_GEN_BEAT_CHARS = 1000


def _gen_singleflight_active():
    """Um job de geração ativo por sessão/app (fila única compartilhada)."""
    for j in job_manager.list_jobs():
        if (j.get("params", {}).get("job_type") == "scene_generation"
                and j.get("status") in (JobStatus.QUEUED, JobStatus.PROCESSING)):
            return j["job_id"]
    return None


@app.route("/api/scene-engine/status", methods=["GET"])
@login_required
def scene_engine_status():
    """Configuração + capacidades + disponibilidade dos providers."""
    from local_render.scene_engine import (
        SceneGenerationError, generation_available, provider_statuses,
    )
    if not generation_available():
        return jsonify({"configured": False, "providers": []})
    try:
        providers = provider_statuses()
    except SceneGenerationError as exc:
        return jsonify({
            "configured": True, "providers": [],
            "error": str(exc),
        })
    out = []
    for p in providers:
        caps = p.get("capabilities") or {}
        out.append({
            "adapter_id": p.get("adapter_id"),
            "adapter_version": p.get("adapter_version"),
            "available": bool(p.get("available")),
            "reason": p.get("reason"),
            "supports_word_timing": bool(caps.get("supports_word_timestamps")),
            "supports_segment_timing": bool(caps.get("supports_segment_timestamps")),
            "requires_network": bool(caps.get("requires_network")),
            "supported_languages": caps.get("supported_languages"),
        })
    return jsonify({"configured": True, "providers": out})


@app.route("/api/scene-engine/voices", methods=["GET"])
@login_required
def scene_engine_voices():
    """Inventário de vozes do provider via boundary (nunca lista local)."""
    from local_render.scene_engine import (
        SceneGenerationError, list_voices,
    )
    provider = request.args.get("provider", "")
    language = request.args.get("language") or None
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", provider or ""):
        return jsonify({"error": "provider inválido."}), 400
    if language is not None and not re.fullmatch(
            r"[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8}){0,3}", language):
        return jsonify({"error": "language inválida."}), 400
    try:
        voices = list_voices(provider, language)
    except SceneGenerationError as exc:
        return jsonify({"error": str(exc), "voices": []}), 502
    return jsonify({"voices": voices})


@app.route("/api/scene-engine/generate", methods=["POST"])
@login_required
def scene_engine_generate():
    """
    Inicia a geração de uma cena narrada. multipart:
      scene_spec — arquivo .json (SceneSpec v1)
      sync_plan  — arquivo .json opcional (NarrationSyncPlan v1)
      meta       — JSON: {title, project_key, narration{language,segments,
                   lead_in_ms,tail_hold_ms}, tts{provider,voice,precision}}
    """
    from local_render.scene_engine import (
        GEN_WORK_ROOT, SceneGenerationError, generation_available,
    )

    if not generation_available():
        return jsonify({"error": "Gerador de cenas não configurado."}), 503

    if _gen_singleflight_active():
        return jsonify(
            {"error": "Já existe uma geração de cena em andamento."}), 409

    spec_file = request.files.get("scene_spec")
    if spec_file is None:
        return jsonify({"error": "Campo 'scene_spec' ausente."}), 400
    plan_file = request.files.get("sync_plan")  # opcional

    meta_raw = request.form.get("meta", "")
    try:
        meta = json.loads(meta_raw)
    except Exception:
        return jsonify({"error": "Campo 'meta' inválido."}), 400
    if not isinstance(meta, dict):
        return jsonify({"error": "Campo 'meta' inválido."}), 400

    # ── validação do meta (semântica profunda fica no engine) ──
    narration = meta.get("narration")
    tts = meta.get("tts")
    if not isinstance(narration, dict) or not isinstance(tts, dict):
        return jsonify({"error": "meta.narration/meta.tts ausentes."}), 400
    segments = narration.get("segments")
    if (not isinstance(segments, list) or not segments
            or len(segments) > MAX_GEN_BEATS):
        return jsonify({"error": "Lista de trechos de narração inválida."}), 400
    for i, seg in enumerate(segments):
        if (not isinstance(seg, dict)
                or not isinstance(seg.get("text"), str)
                or not seg["text"].strip()
                or len(seg["text"]) > MAX_GEN_BEAT_CHARS):
            return jsonify(
                {"error": f"Trecho de narração {i + 1} inválido."}), 400
    provider = tts.get("provider")
    voice = tts.get("voice")
    if (not isinstance(provider, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", provider or "")):
        return jsonify({"error": "Provider inválido."}), 400
    if (not isinstance(voice, str) or not voice.strip()
            or len(voice) > 128):
        return jsonify({"error": "Voz inválida."}), 400
    language = narration.get("language")
    if (language is not None and not re.fullmatch(
            r"[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8}){0,3}", str(language))):
        return jsonify({"error": "Idioma inválido."}), 400
    title = meta.get("title")
    if title is not None and (not isinstance(title, str) or len(title) > 200):
        return jsonify({"error": "Título inválido."}), 400
    project_key = meta.get("project_key")
    if (not isinstance(project_key, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", project_key or "")):
        return jsonify({"error": "project_key inválido."}), 400
    for pad_key in ("lead_in_ms", "tail_hold_ms"):
        v = narration.get(pad_key)
        if v is not None and (not isinstance(v, int) or not 0 <= v <= 60_000):
            return jsonify({"error": f"{pad_key} inválido."}), 400
    precision = tts.get("precision")
    if precision is not None and precision not in ("word", "segment"):
        return jsonify({"error": "Precisão inválida."}), 400

    # ── staging dos uploads (workspace do job; limpo no fim do job) ──
    job_dir = os.path.join(GEN_WORK_ROOT, uuid.uuid4().hex)
    os.makedirs(job_dir, exist_ok=True)
    try:
        spec_path = os.path.join(job_dir, "scene-spec.json")
        spec_file.stream.seek(0)
        spec_raw = spec_file.stream.read(MAX_SCENE_SPEC_UPLOAD_BYTES + 1)
        if len(spec_raw) > MAX_SCENE_SPEC_UPLOAD_BYTES:
            raise _ScenePackageUploadTooLarge(
                "Arquivo da cena excede 1 MiB.")
        if len(spec_raw) == 0:
            return jsonify({"error": "Arquivo da cena vazio."}), 400
        with open(spec_path, "wb") as fh:
            fh.write(spec_raw)

        plan_path = None
        if plan_file is not None and plan_file.filename:
            plan_raw = plan_file.stream.read(MAX_SYNC_PLAN_UPLOAD_BYTES + 1)
            if len(plan_raw) > MAX_SYNC_PLAN_UPLOAD_BYTES:
                raise _ScenePackageUploadTooLarge(
                    "Plano de sincronização excede 1 MiB.")
            if len(plan_raw) > 0:
                plan_path = os.path.join(job_dir, "narration-sync-plan.json")
                with open(plan_path, "wb") as fh:
                    fh.write(plan_raw)
    except _ScenePackageUploadTooLarge as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        return jsonify({"error": str(exc)}), 413
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        return jsonify({"error": "Falha ao preparar a geração."}), 500

    params = {
        "job_type": "scene_generation",
        "project_key": project_key,
        "title": title,
        "narration": {
            "language": language,
            "segments": [
                {"id": seg.get("id") or f"beat-{i + 1:03d}",
                 "text": seg["text"]}
                for i, seg in enumerate(segments)
            ],
            "lead_in_ms": narration.get("lead_in_ms"),
            "tail_hold_ms": narration.get("tail_hold_ms"),
        },
        "tts": {
            "provider": provider,
            "voice": voice,
            "precision": precision,
        },
        "spec_path": spec_path,
        "plan_path": plan_path,
        "work_dir": job_dir,
    }
    job_id = job_manager.enqueue(image_path="__scene_generation__", params=params)
    return jsonify({"job_id": job_id})


@app.route("/api/scene-engine/cancel/<job_id>", methods=["POST"])
@login_required
def scene_engine_cancel(job_id):
    """Cancela uma geração — encerra apenas o processo-filho owned."""
    from local_render.scene_engine import _ACTIVE_PROCS, _terminate_owned
    data = job_manager.get_status(job_id)
    if not data or data.get("params", {}).get("job_type") != "scene_generation":
        return jsonify({"status": "not_found"}), 404
    cancelled = job_manager.cancel_job(job_id)
    proc = _ACTIVE_PROCS.get(job_id)
    if proc is not None and proc.poll() is None:
        _terminate_owned(proc)
    return jsonify({"ok": cancelled, "job_id": job_id,
                    "status": JobStatus.CANCELLED if cancelled else data.get("status")})


@app.route("/api/scene-engine/discard-import", methods=["POST"])
@login_required
def scene_engine_discard_import():
    """Descarta mídia importada de uma geração cujo contexto de projeto
    mudou antes da aplicação (regra: só dirs sob uploads/scene_packages)."""
    body = request.get_json(silent=True) or {}
    import_dir = body.get("import_dir")
    if not isinstance(import_dir, str) or not import_dir:
        return jsonify({"error": "import_dir inválido."}), 400
    root = os.path.join(UPLOADS_DIR, "scene_packages")
    target = os.path.realpath(os.path.join(root, import_dir))
    if os.path.dirname(target) != os.path.realpath(root):
        return jsonify({"error": "import_dir inválido."}), 400
    if os.path.isdir(target):
        shutil.rmtree(target, ignore_errors=True)
    return jsonify({"ok": True})


@app.route("/api/slide-video/import-audio", methods=["POST"])
@login_required
def slide_video_import_audio():
    """Recebe um arquivo de áudio e retorna identificador controlado."""
    from slide_render.media_probe import probe_media

    f = request.files.get("audio")
    if not f or not f.filename:
        return jsonify({"error": "Nenhum arquivo enviado."}), 400

    ext = (f.filename.rsplit(".", 1)[-1] or "").lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        return jsonify({"error": f"Extensão de áudio não permitida: {ext}"}), 400

    f.seek(0, os.SEEK_END)
    size = f.tell()
    f.seek(0)
    if size == 0:
        return jsonify({"error": "Arquivo vazio."}), 400

    audio_dir = os.path.join(UPLOADS_DIR, "slide_audio")
    os.makedirs(audio_dir, exist_ok=True)
    path = _save_upload(f, subdir=audio_dir)

    try:
        probe = probe_media(path)
        if not probe.get("has_audio"):
            os.remove(path)
            return jsonify({"error": "Arquivo enviado não contém stream de áudio válido."}), 400
    except Exception as exc:
        try:
            os.remove(path)
        except Exception:
            pass
        return jsonify({"error": f"Arquivo de áudio inválido: {exc}"}), 400

    return jsonify({
        "audio_id": os.path.basename(path),
        "path": path,
        "duration_sec": probe.get("duration_sec"),
        "original_name": _safe_filename(f.filename),
    })


_PREVIEW_AUDIO_MIMETYPES = {
    "mp3": "audio/mpeg",
    "mpeg": "audio/mpeg",
    "wav": "audio/wav",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "ogg": "audio/ogg",
    "webm": "audio/webm",
    "mp4": "video/mp4",
}


@app.route("/api/slide-video/preview-imported-audio", methods=["POST"])
@login_required
def slide_video_preview_imported_audio():
    """
    Stream seguro do áudio importado de uma cena para preview no browser.

    Recebe project_id + asset_path no corpo JSON (nunca na URL) e resolve
    o caminho apenas dentro das raízes de mídia permitidas (UPLOADS_DIR e,
    quando informado, o diretório do projeto). Funciona tanto para uploads
    recém-importados quanto para assets persistidos em projetos salvos.
    """
    from slide_project.paths import allowed_media_roots, resolve_media_path
    from slide_project.exceptions import ProjectValidationError
    from slide_render.media_probe import probe_media

    data = request.get_json(silent=True) or {}
    project_id = data.get("project_id") or None
    asset_path = data.get("asset_path")

    if not isinstance(asset_path, str) or not asset_path.strip():
        return jsonify({"error": "asset_path ausente."}), 400

    try:
        media_roots = allowed_media_roots(project_id)
    except ProjectValidationError as exc:
        return jsonify({"error": f"project_id inválido: {exc}"}), 400

    try:
        real_path = resolve_media_path(
            asset_path, media_roots, allowed_extensions=ALLOWED_AUDIO_EXTENSIONS
        )
    except PathSecurityError:
        # Nunca ecoar o path do cliente/mídia na resposta (Fase 9C1).
        return jsonify(
            {"error": "Arquivo de áudio ausente ou indisponível."}), 400

    try:
        probe = probe_media(real_path)
    except Exception as exc:
        return jsonify({"error": f"Arquivo de áudio inválido: {exc}"}), 400
    if not probe.get("has_audio"):
        return jsonify({"error": "Arquivo não contém stream de áudio válido."}), 400

    ext = real_path.rsplit(".", 1)[-1].lower()
    mimetype = _PREVIEW_AUDIO_MIMETYPES.get(ext, "application/octet-stream")
    return send_file(real_path, mimetype=mimetype)


@app.route("/api/slide-video/preview-scene-video", methods=["POST"])
@login_required
def slide_video_preview_scene_video():
    """
    Stream seguro do vídeo de uma cena importada para preview no browser.

    Mesmo contrato do preview-imported-audio: project_id + asset_path no
    corpo JSON, resolução limitada às raízes de mídia permitidas e probe
    antes do stream. Serve o vídeo real que será usado no render (nunca
    reconstrói SceneSpec nem renderiza novamente).
    """
    from slide_project.paths import (
        ALLOWED_VIDEO_EXTENSIONS,
        allowed_media_roots,
        resolve_media_path,
    )
    from slide_project.exceptions import ProjectValidationError
    from slide_render.media_probe import probe_media

    data = request.get_json(silent=True) or {}
    project_id = data.get("project_id") or None
    asset_path = data.get("asset_path")

    if not isinstance(asset_path, str) or not asset_path.strip():
        return jsonify({"error": "asset_path ausente."}), 400

    try:
        media_roots = allowed_media_roots(project_id)
    except ProjectValidationError as exc:
        return jsonify({"error": f"project_id inválido: {exc}"}), 400

    try:
        real_path = resolve_media_path(
            asset_path, media_roots, allowed_extensions=ALLOWED_VIDEO_EXTENSIONS
        )
    except PathSecurityError:
        return jsonify(
            {"error": "Arquivo de vídeo ausente ou indisponível."}), 400

    try:
        probe = probe_media(real_path)
    except Exception as exc:
        return jsonify({"error": f"Arquivo de vídeo inválido: {exc}"}), 400
    if not probe.get("video_codec"):
        return jsonify({"error": "Arquivo não contém stream de vídeo válido."}), 400

    return send_file(real_path, mimetype="video/mp4")


def _music_number(value, field, lo, hi, default):
    """Número real finito do payload de música; ausente → default."""
    import math
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"music.{field} inválido.")
    if not (lo <= value <= hi):
        raise ValueError(f"music.{field} fora do limite [{lo}, {hi}].")
    return float(value)


def _build_music_params(data: dict, media_roots: list) -> dict:
    """
    Resolve o bloco 'music' do payload de render para parâmetros de job.

    Formatos:
    - music.source="none"     → sem música;
    - music.source="library"  → library_id resolvido pelo manifesto interno;
    - music.source="imported" → asset_path validado dentro de media_roots;
    - ausência de 'music'     → compat legado bg_music (filename da biblioteca).

    Paths arbitrários nunca são aceitos. Levanta ValueError → HTTP 400.
    """
    from slide_render.background_music import (
        MusicError,
        resolve_library_track,
    )
    from slide_project.paths import resolve_media_path

    block = data.get("music")
    if block is None:
        # Compatibilidade com clientes antigos: bg_music = filename da biblioteca
        bg_music = data.get("bg_music", "none")
        if bg_music and bg_music != "none":
            candidate = os.path.join(BASE_DIR, "static", "audio", os.path.basename(bg_music))
            if not os.path.exists(candidate):
                raise ValueError("Música de fundo inválida.")
            volume = _music_number(data.get("bg_music_volume"), "volume", 0.0, 1.0, 0.15)
            return {"path": candidate, "volume": volume,
                    "ducking_enabled": True, "fade_in_sec": 1.0, "fade_out_sec": 2.0}
        return {"path": None}

    if not isinstance(block, dict):
        raise ValueError("music deve ser um objeto.")
    source = block.get("source", "none")
    if source not in ("none", "library", "imported"):
        raise ValueError(f"music.source inválido: {source!r}.")

    path = None
    if source == "library":
        try:
            path = resolve_library_track(block.get("library_id"))
        except MusicError as exc:
            raise ValueError(str(exc)) from exc
    elif source == "imported":
        asset_path = block.get("asset_path")
        if not isinstance(asset_path, str) or not asset_path:
            raise ValueError("music.asset_path ausente para source 'imported'.")
        try:
            path = resolve_media_path(asset_path, media_roots,
                                      allowed_extensions=_ALLOWED_MUSIC_EXTENSIONS)
        except PathSecurityError as exc:
            raise ValueError(f"music.asset_path não autorizado: {exc}") from exc

    volume = _music_number(block.get("volume"), "volume", 0.0, 1.0, 0.50)

    ducking = block.get("ducking_enabled", True)
    if not isinstance(ducking, bool):
        raise ValueError("music.ducking_enabled deve ser booleano.")

    fade_in = _music_number(block.get("fade_in_sec"), "fade_in_sec", 0.0, _MAX_MUSIC_FADE_SEC, 1.0)
    fade_out = _music_number(block.get("fade_out_sec"), "fade_out_sec", 0.0, _MAX_MUSIC_FADE_SEC, 2.0)

    return {
        "path": path,
        "volume": volume,
        "ducking_enabled": ducking,
        "fade_in_sec": fade_in,
        "fade_out_sec": fade_out,
    }


@app.route("/api/slide-video/music-library")
@login_required
def slide_video_music_library():
    """Lista as faixas da biblioteca interna (id, label, license_status)."""
    from slide_render.background_music import MusicError, load_music_library
    try:
        tracks = load_music_library()
    except MusicError as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify({"tracks": tracks})


@app.route("/api/slide-video/import-music", methods=["POST"])
@login_required
def slide_video_import_music():
    """
    Recebe um arquivo de música e o guarda em UPLOADS_DIR/slide_music/.

    O arquivo original é preservado (normalização acontece no render).
    Retorna identificador controlado — nunca o path como entrada futura.
    """
    from slide_render.media_probe import probe_media

    f = request.files.get("audio")
    if not f or not f.filename:
        return jsonify({"error": "Nenhum arquivo enviado."}), 400

    ext = (f.filename.rsplit(".", 1)[-1] or "").lower()
    if ext not in _ALLOWED_MUSIC_EXTENSIONS:
        return jsonify({"error": f"Extensão de música não permitida: {ext}"}), 400

    f.seek(0, os.SEEK_END)
    size = f.tell()
    f.seek(0)
    if size == 0:
        return jsonify({"error": "Arquivo vazio."}), 400

    music_dir = os.path.join(UPLOADS_DIR, "slide_music")
    os.makedirs(music_dir, exist_ok=True)
    path = _save_upload(f, subdir=music_dir)

    try:
        probe = probe_media(path)
        if not probe.get("has_audio") or (probe.get("duration_sec") or 0) <= 0:
            os.remove(path)
            return jsonify({"error": "Arquivo não contém stream de áudio válido."}), 400
    except Exception as exc:
        try:
            os.remove(path)
        except Exception:
            pass
        return jsonify({"error": f"Arquivo de música inválido: {exc}"}), 400

    return jsonify({
        "music_id": os.path.basename(path),
        "path": path,
        "duration_sec": probe.get("duration_sec"),
        "original_name": _safe_filename(f.filename),
    })


@app.route("/api/slide-video/render", methods=["POST"])
@login_required
def slide_video_render():
    """Recebe cenas com narração e enfileira renderização de vídeo de slides."""
    from slide_render.media_probe import probe_media

    data = request.get_json(silent=True) or {}
    scenes_data = data.get("scenes", [])
    if not scenes_data:
        return jsonify({"error": "Nenhuma cena para renderizar."}), 400

    if len(scenes_data) > _MAX_SCENES:
        return jsonify({"error": f"Máximo de {_MAX_SCENES} cenas excedido."}), 400

    try:
        settings = _validate_slide_settings(data.get("settings", {}))
    except ValueError as exc:
        return jsonify({"error": f"Settings inválidos: {exc}"}), 400

    # Raízes de mídia permitidas: UPLOADS_DIR + diretório do projeto (se informado)
    from slide_project.paths import allowed_media_roots, resolve_media_path
    from slide_project.exceptions import ProjectValidationError

    project_id = data.get("project_id") or None
    try:
        media_roots = allowed_media_roots(project_id)
    except ProjectValidationError as exc:
        return jsonify({"error": f"project_id inválido: {exc}"}), 400

    # Música (Fase 6): bloco 'music' é o formato atual; 'bg_music' legado
    # continua aceito como filename da biblioteca para compatibilidade.
    try:
        music_param = _build_music_params(data, media_roots)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    scene_models = []
    _valid_playback_modes = {"loop", "freeze_last", "trim"}
    from slide_project.models import TRANSITION_TYPES, MOTION_EFFECTS, COLOR_EFFECTS
    from slide_project.serializer import _validate_client_audio_safety
    _last_idx = len(scenes_data)
    for idx, s in enumerate(scenes_data, start=1):
        src = s.get("path", "")
        try:
            real_src = resolve_media_path(src, media_roots, allowed_extensions={"mp4"})
        except PathSecurityError as exc:
            return jsonify({"error": f"Cena {idx}: {exc}"}), 400

        playback_mode = s.get("playback_mode", "loop")
        if playback_mode not in _valid_playback_modes:
            return jsonify({"error": f"Cena {idx}: playback_mode inválido: {playback_mode}"}), 400

        from slide_project.models import SUBTITLE_MODES
        subtitle_mode = s.get("subtitle_mode", "inherit")
        if subtitle_mode not in SUBTITLE_MODES:
            return jsonify({"error": f"Cena {idx}: subtitle_mode inválido: {subtitle_mode}"}), 400
        subtitle_text = s.get("subtitle_text")
        if subtitle_text is not None and not isinstance(subtitle_text, str):
            return jsonify({"error": f"Cena {idx}: subtitle_text inválido."}), 400
        if isinstance(subtitle_text, str) and len(subtitle_text) > 10000:
            return jsonify({"error": f"Cena {idx}: subtitle_text excede o tamanho máximo."}), 400

        # RLB-02: keep_original_audio é trust boundary — boolean real,
        # nunca coerção de dado não confiável.
        keep_original_audio = s.get("keep_original_audio", False)
        if not isinstance(keep_original_audio, bool):
            return jsonify({
                "error": f"Cena {idx}: keep_original_audio deve ser booleano."
            }), 400

        imported_audio = None
        imported_audio_id = s.get("imported_audio_id")
        imported_audio_path = s.get("imported_audio_path")
        if imported_audio_id:
            # Nunca aceita caminho arbitrário do navegador; resolve por ID dentro do diretório controlado
            try:
                audio_dir = os.path.join(UPLOADS_DIR, "slide_audio")
                real_audio = validate_upload_path(
                    os.path.join(audio_dir, os.path.basename(imported_audio_id)),
                    audio_dir,
                    allowed_extensions=ALLOWED_AUDIO_EXTENSIONS,
                )
                imported_audio = real_audio
            except PathSecurityError:
                imported_audio = None
        elif imported_audio_path:
            # Fallback legado: valida dentro das raízes permitidas
            try:
                imported_audio = resolve_media_path(
                    imported_audio_path,
                    media_roots,
                    allowed_extensions=ALLOWED_AUDIO_EXTENSIONS,
                )
            except PathSecurityError:
                imported_audio = None

        # RLB-02: áudio original é mutuamente exclusivo com narração/import
        # e exige que a fonte realmente contenha uma faixa de áudio —
        # validado por probe ANTES do enqueue (defense-in-depth no renderer).
        if keep_original_audio:
            if (s.get("narration_text") or "").strip():
                return jsonify({
                    "error": f"Cena {idx}: áudio original não pode ser "
                             "combinado com narração."
                }), 400
            if imported_audio_id or imported_audio_path:
                return jsonify({
                    "error": f"Cena {idx}: áudio original não pode ser "
                             "combinado com áudio importado."
                }), 400
            try:
                src_probe = probe_media(real_src)
            except Exception as exc:
                # Resposta sanitizada: ProbeError carrega path absoluto e
                # stderr do ffprobe — log interno apenas, nunca ao cliente.
                app.logger.warning(
                    "probe_media falhou para cena %s: %s", idx, exc
                )
                return jsonify({
                    "error": f"Cena {idx}: arquivo de vídeo inválido ou "
                             "ilegível."
                }), 400
            if not src_probe.get("has_audio"):
                return jsonify({
                    "error": f"Cena {idx}: áudio original solicitado, "
                             "mas o vídeo não contém faixa de áudio."
                }), 400

        # Campos visuais por cena (Fase 8) — enums estritos + duração
        # finita 0..0.5; cut↔0, transição real↔>0. Nunca chega string
        # arbitrária ao filter graph.
        from slide_project.validator import validate_scene_visual_fields
        try:
            visual = validate_scene_visual_fields(s, f"Cena {idx}")
        except ProjectValidationError as exc:
            return jsonify({"error": str(exc)}), 400

        # Fase 9B2: narração persistida de pacote — mesmo bind/validação
        # do save (embedded echo do cliente ou derivação por sidecars do
        # import). A identidade com os bytes do áudio é verificada por
        # SHA-256 aqui e novamente dentro do renderer.
        from slide_project.narration import bind_client_narration
        try:
            narration_block = bind_client_narration(
                s, imported_audio, idx - 1)
        except ProjectValidationError as exc:
            return jsonify({"error": str(exc)}), 400
        if narration_block is not None:
            if keep_original_audio:
                return jsonify({
                    "error": f"Cena {idx}: narração de pacote não pode ser "
                             "combinada com áudio original."
                }), 400
            if (s.get("narration_text") or "").strip():
                return jsonify({
                    "error": f"Cena {idx}: narração de pacote não pode ser "
                             "combinada com texto TTS."
                }), 400
            if not imported_audio:
                return jsonify({
                    "error": f"Cena {idx}: narração de pacote exige o "
                             "áudio importado da cena."
                }), 400
        # A última cena não tem sucessora (F8D): backend estrito —
        # payload externo com transição explícita é rejeitado em vez de
        # canonicalizado silenciosamente. Campos ausentes → cut/0.
        if idx == _last_idx and (
            visual["transition_type"] != "cut"
            or visual["transition_duration_sec"] != 0.0
        ):
            return jsonify({
                "error": f"Cena {idx}: última cena não pode possuir "
                         "transição para próxima cena."
            }), 400

        scene_models.append({
            "id": s.get("id") or uuid.uuid4().hex,
            "order": idx,
            "source_video_path": real_src,
            "narration_text": (s.get("narration_text") or "").strip() or None,
            "narration_voice": s.get("narration_voice", "pt-BR-FranciscaNeural"),
            "narration_audio_path": imported_audio,
            "use_imported_audio": bool(imported_audio),
            "keep_original_audio": keep_original_audio,
            "transition_type": visual["transition_type"],
            "transition_duration_sec": visual["transition_duration_sec"],
            "motion_effect": visual["motion_effect"],
            "color_effect": visual["color_effect"],
            "playback_mode": s.get("playback_mode", "loop"),
            "subtitle_mode": subtitle_mode,
            "subtitle_text": subtitle_text,
            "narration": narration_block,
        })

    # Cross-field: transição não pode exceder o silêncio de fronteira
    # disponível (silence_after + silence_before das settings efetivas).
    from types import SimpleNamespace
    try:
        _validate_client_audio_safety(settings, [
            SimpleNamespace(
                id=m["id"],
                transition_type=m["transition_type"],
                transition_duration_sec=m["transition_duration_sec"],
            ) for m in scene_models
        ])
    except ProjectValidationError as exc:
        return jsonify({"error": str(exc)}), 400

    # RLB-02: qualquer boundary adjacente a cena com áudio original deve
    # ser cut/0 — transitions usam padding de silêncio artificial que
    # áudio original não possui; non-cut cortaria conteúdo real.
    for i in range(len(scene_models) - 1):
        if scene_models[i]["transition_type"] != "cut" and (
            scene_models[i]["keep_original_audio"]
            or scene_models[i + 1]["keep_original_audio"]
        ):
            return jsonify({
                "error": f"Cenas {i + 1}–{i + 2}: áudio original exige "
                         "transição 'Corte' nas fronteiras adjacentes."
            }), 400

    params = {
        "job_type": "slide_video",
        "scenes": scene_models,
        "settings": settings,
        "music": music_param,
    }

    job_id = job_manager.enqueue(image_path="__slide_video__", params=params)
    return jsonify({"job_id": job_id})


@app.route("/api/slide-video/status/<job_id>")
@login_required
def slide_video_status(job_id):
    """Retorna status de um job de vídeo de slides."""
    data = job_manager.get_status(job_id)
    if not data:
        return jsonify({"status": "not_found"}), 404
    return jsonify(data)


@app.route("/api/slide-video/cancel/<job_id>", methods=["POST"])
@login_required
def slide_video_cancel(job_id):
    """Solicita cancelamento de um job de vídeo de slides."""
    data = job_manager.get_status(job_id)
    if not data:
        return jsonify({"status": "not_found"}), 404
    cancelled = job_manager.cancel_job(job_id)
    cancel_slide_job(job_id)
    if cancelled:
        return jsonify({"ok": True, "job_id": job_id, "status": JobStatus.CANCELLED})
    return jsonify({"ok": True, "job_id": job_id, "status": data.get("status")})


@app.route("/api/slide-video/download/<job_id>")
@login_required
def slide_video_download(job_id):
    """Serve o vídeo final de slides para download."""
    data = job_manager.get_status(job_id)
    if not data or data.get("status") != JobStatus.COMPLETED:
        abort(404)
    video_path = (data.get("result") or {}).get("video_path")
    if not video_path or not os.path.exists(video_path):
        abort(404)
    try:
        validate_upload_path(video_path, VIDEOS_DIR, allowed_extensions={"mp4"})
    except PathSecurityError:
        abort(404)
    return send_file(
        video_path,
        as_attachment=True,
        download_name=f"AnimatedSlidesMaker_SlideVideo_{job_id[:8]}.mp4",
        mimetype="video/mp4",
    )


# ─────────────────────────────────────────────
# Rotas — Projetos .asmproj (Phase 4)
# ─────────────────────────────────────────────
#
# Arquitetura stateless: o backend não mantém "projeto aberto" global.
# O frontend envia o objeto do projeto em cada operação; o backend valida,
# executa e devolve o objeto normalizado.

_MAX_PROJECT_UPLOAD_BYTES = 5 * 1024 * 1024


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_HOSTILE_NAME_RE = re.compile(r'[/\\]|\.\.|[\x00-\x1f\x7f]')


def _project_name_invalid(name) -> bool:
    """Nome de projeto não pode conter separadores de path ou traversal."""
    return (
        not isinstance(name, str)
        or not name.strip()
        or len(name) > 120
        or bool(_HOSTILE_NAME_RE.search(name))
        or name.strip().startswith(".")
    )


def _default_project_settings() -> dict:
    # v3: música vive no bloco top-level 'music' — sem bg_music nas settings
    return _validate_slide_settings({})


def _project_error_response(exc: Exception):
    """Mapeia exceções do slide_project para respostas HTTP."""
    from slide_project.exceptions import (
        ProjectIOError,
        ProjectPathError,
        ProjectValidationError,
        ProjectVersionError,
    )
    if isinstance(exc, ProjectIOError) and "não encontrado" in str(exc):
        return jsonify({"error": str(exc)}), 404
    if isinstance(exc, (ProjectValidationError, ProjectVersionError,
                      ProjectPathError, ProjectIOError, PathSecurityError)):
        return jsonify({"error": str(exc)}), 400
    return jsonify({"error": f"Erro no projeto: {exc}"}), 500


def _count_missing(project) -> int:
    return sum(
        1 for s in project.scenes if s.video_missing or s.audio_missing
    )


@app.route("/api/slide-project/new", methods=["POST"])
@login_required
def slide_project_new():
    """Cria um projeto novo em memória (não persiste até Salvar)."""
    from slide_project.models import SlideProject
    from slide_project.serializer import project_to_client

    data = request.get_json(silent=True) or {}
    name = data.get("name") or "Novo Projeto"
    if _project_name_invalid(name):
        return jsonify({"error": "Nome de projeto inválido."}), 400

    now = _utcnow_iso()
    project = SlideProject(
        id=uuid.uuid4().hex,
        name=name.strip()[:120],
        created_at=now,
        updated_at=now,
        settings=_default_project_settings(),
        scenes=[],
    )
    return jsonify({"project": project_to_client(project)})


@app.route("/api/slide-project/list")
@login_required
def slide_project_list():
    """
    Lista projetos gerenciados em PROJECTS_DIR.

    Query params opcionais:
    - q: filtro de texto no nome (case-insensitive)
    - sort: "updated" (padrão, mais recente primeiro) ou "name" (A→Z)
    - limit/offset: paginação (limit=0 ou ausente → todos)
    """
    from slide_project.io import list_projects

    items = list_projects()

    q = (request.args.get("q") or "").strip().lower()
    if q:
        items = [p for p in items if q in (p.get("name") or "").lower()]

    if (request.args.get("sort") or "").strip().lower() == "name":
        items.sort(key=lambda p: (p.get("name") or "").lower())

    total = len(items)
    try:
        limit = max(0, int(request.args.get("limit") or 0))
        offset = max(0, int(request.args.get("offset") or 0))
    except ValueError:
        return jsonify({"error": "limit/offset inválidos."}), 400
    if limit:
        items = items[offset:offset + limit]
    elif offset:
        items = items[offset:]

    return jsonify({"projects": items, "total": total})


@app.route("/api/slide-project/delete", methods=["POST"])
@login_required
def slide_project_delete():
    """
    Remove um projeto gerenciado de forma recuperável: move o diretório
    do projeto para PROJECTS_DIR/.trash/<id>-<timestamp>.

    Não toca em mídias externas (uploads compartilhados, arquivos fora
    do diretório do projeto). A lixeira pode ser esvaziada manualmente;
    project_id é validado contra traversal pela camada de paths.
    """
    from slide_project.io import project_dir_for
    from slide_project.exceptions import ProjectValidationError

    data = request.get_json(silent=True) or {}
    project_id = data.get("project_id")
    try:
        pdir = project_dir_for(project_id)
    except ProjectValidationError:
        return jsonify({"error": "project_id inválido."}), 400

    if not os.path.isdir(pdir):
        return jsonify({"error": "Projeto não encontrado."}), 404

    trash_root = os.path.join(PROJECTS_DIR, ".trash")
    os.makedirs(trash_root, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = os.path.join(trash_root, f"{project_id}-{stamp}")
    n = 1
    while os.path.exists(dest):
        n += 1
        dest = os.path.join(trash_root, f"{project_id}-{stamp}-{n}")

    try:
        shutil.move(pdir, dest)
    except OSError as exc:
        return jsonify({"error": f"Falha ao excluir projeto: {exc}"}), 500

    return jsonify({"ok": True, "project_id": project_id,
                    "trashed_as": os.path.basename(dest)})


@app.route("/api/slide-project/save", methods=["POST"])
@login_required
def slide_project_save():
    """
    Salva o projeto em PROJECTS_DIR/<project_id>/<nome>.asmproj.
    O backend determina o destino — o cliente nunca envia caminho absoluto.
    """
    from slide_project.serializer import project_from_client
    from slide_project.io import save_project

    data = request.get_json(silent=True) or {}
    payload = data.get("project")
    if payload is None:
        return jsonify({"error": "Payload 'project' ausente."}), 400

    try:
        project = project_from_client(payload)
        project.updated_at = _utcnow_iso()
        if not project.created_at:
            project.created_at = project.updated_at
        path = save_project(project)
    except Exception as exc:
        return _project_error_response(exc)

    return jsonify({
        "ok": True,
        "project_id": project.id,
        "filename": os.path.basename(path),
        "updated_at": project.updated_at,
    })


@app.route("/api/slide-project/save-as", methods=["POST"])
@login_required
def slide_project_save_as():
    """
    'Salvar como': cria uma cópia independente com novo project_id e nome.
    Destino sempre dentro de PROJECTS_DIR — filename sanitizado.
    """
    from slide_project.serializer import project_from_client
    from slide_project.io import copy_project_local_assets, save_project

    data = request.get_json(silent=True) or {}
    payload = data.get("project")
    name = data.get("name")
    if payload is None:
        return jsonify({"error": "Payload 'project' ausente."}), 400
    if _project_name_invalid(name):
        return jsonify({"error": "Nome de projeto inválido."}), 400

    from slide_project.serializer import project_to_client, resolve_project_assets

    try:
        project = project_from_client(payload)
        source_id = project.id  # id do projeto de origem, antes do fork
        # Fork: novo id = cópia independente do original
        project.id = uuid.uuid4().hex
        project.name = name.strip()
        now = _utcnow_iso()
        project.created_at = now
        project.updated_at = now
        # Copia assets locais do projeto de origem para o novo projeto,
        # senão B continuaria referenciando PROJECTS_DIR/<origem>/assets.
        copy_project_local_assets(project, source_id)
        path = save_project(project)
        # Devolve o projeto resolvido: o frontend precisa dos novos paths
        # (assets copiados para B/assets) para continuar renderizando.
        resolve_project_assets(project)
    except Exception as exc:
        return _project_error_response(exc)

    return jsonify({
        "ok": True,
        "project": project_to_client(project),
        "filename": os.path.basename(path),
    })


@app.route("/api/slide-project/open", methods=["POST"])
@login_required
def slide_project_open():
    """
    Abre um projeto .asmproj.

    Modo A (gerenciado): JSON {"project_id": "..."} → PROJECTS_DIR/<id>/
    Modo B (externo):    multipart campo "project" → upload do .asmproj

    Assets ausentes não impedem a abertura — retornam flags *_missing.
    """
    from slide_project.io import load_managed_project, load_project
    from slide_project.serializer import project_to_client, resolve_project_assets
    from slide_project.validator import MAX_PROJECT_SIZE_BYTES

    try:
        if request.content_type and "multipart/form-data" in request.content_type:
            f = request.files.get("project")
            if not f or not f.filename:
                return jsonify({"error": "Nenhum arquivo enviado."}), 400
            if not f.filename.lower().endswith(".asmproj"):
                return jsonify({"error": "Extensão inválida: esperado .asmproj"}), 400
            content = f.read(MAX_PROJECT_SIZE_BYTES + 1)
            if len(content) > MAX_PROJECT_SIZE_BYTES:
                return jsonify({"error": "Arquivo excede o tamanho máximo (5 MB)."}), 400
            # Salva upload em diretório temporário próprio para resolver refs
            opened_dir = os.path.join(TEMP_DIR, "opened_projects", uuid.uuid4().hex)
            os.makedirs(opened_dir, exist_ok=True)
            upath = os.path.join(opened_dir, _safe_filename(f.filename))
            with open(upath, "wb") as out:
                out.write(content)
            project = load_project(upath)
        else:
            data = request.get_json(silent=True) or {}
            project_id = data.get("project_id")
            if not project_id:
                return jsonify({"error": "Informe project_id ou envie um arquivo."}), 400
            project = load_managed_project(project_id)

        resolve_project_assets(project)
    except Exception as exc:
        return _project_error_response(exc)

    return jsonify({
        "project": project_to_client(project),
        "missing_assets": _count_missing(project),
    })


@app.route("/api/slide-project/relink", methods=["POST"])
@login_required
def slide_project_relink():
    """
    Localizar/substituir arquivo de uma cena.

    Recebe upload do arquivo substituto (multipart): campos
    scene_id, field ("video"|"audio"), project_id (opcional) e arquivo.
    Se o projeto existir em PROJECTS_DIR, armazena em <proj>/assets/;
    caso contrário, em UPLOADS_DIR. Devolve a referência atualizada —
    o frontend aplica no objeto do projeto (backend é stateless).
    """
    from slide_render.media_probe import probe_media
    from slide_project.io import project_dir_for
    from slide_project.paths import ALLOWED_VIDEO_EXTENSIONS
    from slide_project.exceptions import ProjectValidationError

    scene_id = request.form.get("scene_id", "")
    field = request.form.get("field", "")
    project_id = request.form.get("project_id") or None

    if field == "music":
        # Relink de música é por projeto, não por cena
        pass
    elif not scene_id or len(scene_id) > 64:
        return jsonify({"error": "scene_id inválido."}), 400
    if field not in ("video", "audio", "music"):
        return jsonify({"error": "field deve ser 'video', 'audio' ou 'music'."}), 400

    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "Nenhum arquivo enviado."}), 400

    ext = (f.filename.rsplit(".", 1)[-1] or "").lower()
    if field == "video":
        allowed = ALLOWED_VIDEO_EXTENSIONS
    elif field == "music":
        allowed = _ALLOWED_MUSIC_EXTENSIONS
    else:
        allowed = ALLOWED_AUDIO_EXTENSIONS
    if ext not in allowed:
        return jsonify({"error": f"Extensão não permitida para {field}: {ext}"}), 400

    f.seek(0, os.SEEK_END)
    if f.tell() == 0:
        return jsonify({"error": "Arquivo vazio."}), 400
    f.seek(0)

    # Destino controlado: assets/ do projeto (se gerenciado) ou uploads
    dest_dir = None
    if project_id:
        try:
            pdir = project_dir_for(project_id)
            if os.path.isdir(pdir):
                dest_dir = os.path.join(pdir, "assets")
        except ProjectValidationError:
            return jsonify({"error": "project_id inválido."}), 400
    if dest_dir is None:
        if field == "video":
            dest_dir = UPLOADS_DIR
        elif field == "music":
            dest_dir = os.path.join(UPLOADS_DIR, "slide_music")
        else:
            dest_dir = os.path.join(UPLOADS_DIR, "slide_audio")
    os.makedirs(dest_dir, exist_ok=True)

    path = _save_upload(f, subdir=dest_dir)
    try:
        probe = probe_media(path)
        if field in ("audio", "music") and not probe.get("has_audio"):
            os.remove(path)
            return jsonify({"error": "Arquivo não contém stream de áudio válido."}), 400
    except Exception as exc:
        try:
            os.remove(path)
        except Exception:
            pass
        return jsonify({"error": f"Arquivo de mídia inválido: {exc}"}), 400

    return jsonify({
        "ok": True,
        "scene_id": scene_id,
        "field": field,
        "path": path,
        "filename": _safe_filename(f.filename),
        "duration_sec": probe.get("duration_sec"),
    })


@app.route("/api/slide-project/export/<project_id>")
@login_required
def slide_project_export(project_id):
    """Devolve o .asmproj de um projeto gerenciado como download HTTP."""
    from slide_project.io import find_manifest
    from slide_project.exceptions import ProjectValidationError
    from slide_project.paths import validate_project_id

    try:
        validate_project_id(project_id)
    except ProjectValidationError:
        abort(404)
    manifest = find_manifest(project_id)
    if not manifest:
        abort(404)
    return send_file(
        manifest,
        as_attachment=True,
        download_name=os.path.basename(manifest),
        mimetype="application/json",
    )


# ─────────────────────────────────────────────
# Fluxo "Novo vídeo com IA" (Phase 10C)
# ─────────────────────────────────────────────

def _ai_error(e):
    kind = getattr(e, "kind", "internal")
    status = {"invalid_request": 400, "not_found": 404,
              "expired": 410, "provider_unavailable": 503,
              "cancelled": 409}.get(kind, 500)
    return jsonify({"error": str(e), "kind": kind}), status


@app.route("/api/ai-video/config")
@login_required
def ai_video_config():
    """Opções suportadas do wizard + disponibilidade do provedor."""
    from planner import user_config, vocabulary as V
    styles = [
        {"id": "educational_cartoon_white", "label": "Educativo"},
        {"id": "professional_light", "label": "Profissional"},
        {"id": "dark_tech", "label": "Tecnologia (fundo escuro)"},
    ]
    styles = [s for s in styles if s["id"] in V.THEMES]
    return jsonify({
        "ai_available": ai_video.ai_creation_available(),
        "styles": styles,
        "durations": [
            {"id": 30, "label": "~30 segundos"},
            {"id": 60, "label": "~1 minuto"},
            {"id": 120, "label": "~2 minutos"},
        ],
        "languages": [
            {"id": "pt-BR", "label": "Português (Brasil)"},
            {"id": "pt-PT", "label": "Português (Portugal)"},
            {"id": "en-US", "label": "Inglês (EUA)"},
            {"id": "es-ES", "label": "Espanhol"},
        ],
        "default_voice": ai_video.DEFAULT_TTS_VOICE,
        # nome do modelo é config, não segredo — ajuda o diagnóstico
        # a confirmar a seleção efetiva sem expor a chave.
        "planner_model": ai_video.resolved_model(),
        "provider": ai_video.default_provider(),
        "provider_configured": ai_video.resolve_api_key_present(),
        "key_source": ai_video.key_source(),
        "supported_providers": user_config.status()[
            "supported_providers"],
        "min_scenes": V.MIN_SCENES,
        "max_scenes": V.MAX_SCENES,
    })


@app.route("/api/ai-provider/config", methods=["GET"])
@login_required
def ai_provider_config_get():
    """Status da configuração do provedor de IA — nunca expõe a chave."""
    from planner import user_config
    return jsonify(user_config.status())


@app.route("/api/ai-provider/config", methods=["POST"])
@login_required
def ai_provider_config_post():
    """Salva provider/model e, opcionalmente, a chave (DPAPI local).
    Nenhuma chamada de rede — a chave nunca é validada contra o provedor."""
    from planner import user_config
    data = request.get_json(silent=True) or {}
    try:
        cfg = user_config.save_config(
            provider=data.get("provider"),
            model=data.get("model"))
        key = data.get("api_key")
        if isinstance(key, str) and key.strip():
            user_config.save_key(key)
    except user_config.AIConfigError as e:
        return jsonify({"error": str(e), "kind": "invalid_request"}), 400
    except Exception:
        return jsonify({"error": "Não foi possível salvar a "
                                 "configuração de IA.",
                        "kind": "internal"}), 500
    return jsonify(user_config.status())


@app.route("/api/ai-provider/key", methods=["DELETE"])
@login_required
def ai_provider_key_delete():
    """Remove a credencial persistida localmente. Sem chamada de rede."""
    from planner import user_config
    user_config.clear_key()
    return jsonify(user_config.status())


@app.route("/api/ai-video/plan", methods=["POST"])
@login_required
def ai_video_plan():
    """Enfileira o job de planejamento (storyboard)."""
    data = request.get_json(silent=True) or {}
    topic = (data.get("topic") or "").strip()
    if not topic:
        return jsonify({"error": "Descreva o tema do vídeo.",
                        "kind": "invalid_request"}), 400
    provider = data.get("provider") or ai_video.default_provider()
    if provider not in ai_video.VALID_PROVIDERS:
        return jsonify({"error": "Provedor inválido.",
                        "kind": "invalid_request"}), 400
    if provider in ("auto", "openai") and \
            not ai_video.resolve_api_key_present():
        return jsonify({
            "error": "Configure sua chave da OpenAI nas configurações "
                     "de IA antes de gerar o storyboard.",
            "kind": "provider_unavailable"}), 400
    params = {
        "job_type": "ai_video_plan",
        "topic": topic[:2000],
        "theme": data.get("theme"),
        "language": data.get("language") or "pt-BR",
        "target_duration_s": data.get("target_duration_s"),
        "provider": provider,
        "model": data.get("model"),
        "gen_phase_label": "Planejando vídeo…",
    }
    job_id = job_manager.enqueue("", params)
    return jsonify({"job_id": job_id})


@app.route("/api/ai-video/generate", methods=["POST"])
@login_required
def ai_video_generate():
    """Enfileira a geração completa a partir do storyboard revisado."""
    data = request.get_json(silent=True) or {}
    storyboard_id = data.get("storyboard_id")
    if not storyboard_id:
        return jsonify({"error": "Storyboard ausente — gere novamente.",
                        "kind": "invalid_request"}), 400
    try:
        ai_video.load_storyboard(storyboard_id)  # fail fast 404/410
    except ai_video.AIVideoError as e:
        return _ai_error(e)
    voice = (data.get("tts_voice") or "").strip() or \
        ai_video.DEFAULT_TTS_VOICE
    if not re.fullmatch(r"[\w\-.]{1,60}", voice):
        return jsonify({"error": "Voz inválida.",
                        "kind": "invalid_request"}), 400
    params = {
        "job_type": "ai_video_generate",
        "storyboard_id": storyboard_id,
        "edits": data.get("edits") or {},
        "tts_provider": data.get("tts_provider")
                        or ai_video.DEFAULT_TTS_PROVIDER,
        "tts_voice": voice,
        "captions": bool(data.get("captions", True)),
        "gen_phase_label": "Preparando cenas…",
    }
    job_id = job_manager.enqueue("", params)
    return jsonify({"job_id": job_id})


@app.route("/api/ai-video/cancel/<job_id>", methods=["POST"])
@login_required
def ai_video_cancel(job_id):
    """Cancela job de planejamento ou de geração do fluxo IA."""
    data = job_manager.get_status(job_id)
    if not data:
        return jsonify({"status": "not_found"}), 404
    job_type = (data.get("params") or {}).get("job_type", "")
    if job_type not in ("ai_video_plan", "ai_video_generate"):
        return jsonify({"error": "Tipo de job inválido."}), 400
    cancelled = job_manager.cancel_job(job_id)
    return jsonify({"ok": bool(cancelled), "job_id": job_id})
