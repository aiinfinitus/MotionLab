"""
Testes de integração para endpoints de Vídeos de Slides.

Usa Flask test_client, portanto não inicia servidor real.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app_desktop import app
from local_render.job_queue import JobStatus
from utils.ffmpeg_resolver import get_ffmpeg_path


def _generate_video(path: str, duration: float, width: int = 640, height: int = 360):
    """Gera um vídeo MP4 de teste com FFmpeg."""
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i", f"testsrc=duration={duration}:size={width}x{height}:rate=30:decimals=2",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-t", str(duration),
        path,
    ]
    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture failed: {proc.stderr.decode()}")
    return path


class TestSlideVideoEndpoints(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_endpoint_test_")
        cls.client = app.test_client()
        app.testing = True

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_page_videos_de_slides(self):
        resp = self.client.get("/videos_de_slides")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Vídeos de Slides", resp.get_data(as_text=True))

    def test_import_videos(self):
        video_path = os.path.join(self.tmp, "slide-1.mp4")
        _generate_video(video_path, 2.0)

        data = {
            "videos": (io.BytesIO(open(video_path, "rb").read()), "slide-1.mp4"),
        }
        resp = self.client.post(
            "/api/slide-video/import",
            content_type="multipart/form-data",
            data=data,
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertIn("scenes", payload)
        self.assertEqual(len(payload["scenes"]), 1)
        self.assertEqual(payload["scenes"][0]["order"], 1)

    def test_render_status_download_flow(self):
        # Gera vídeo temporário
        video_path = os.path.join(self.tmp, "slide-1.mp4")
        _generate_video(video_path, 2.0)

        # Importa
        data = {"videos": (io.BytesIO(open(video_path, "rb").read()), "slide-1.mp4")}
        resp = self.client.post(
            "/api/slide-video/import",
            content_type="multipart/form-data",
            data=data,
        )
        scenes = resp.get_json()["scenes"]

        # Renderiza
        payload = {
            "scenes": [
                {
                    "id": scenes[0]["id"],
                    "path": scenes[0]["path"],
                    "narration_text": "Teste de narração.",
                    "narration_voice": "pt-BR-FranciscaNeural",
                }
            ],
            "settings": {},
            "bg_music": "none",
        }
        resp = self.client.post(
            "/api/slide-video/render",
            content_type="application/json",
            data=json.dumps(payload),
        )
        self.assertEqual(resp.status_code, 200)
        job_id = resp.get_json()["job_id"]
        self.assertTrue(job_id)

        # Aguarda job concluir (timeout 120s)
        import time
        for _ in range(120):
            resp = self.client.get(f"/api/slide-video/status/{job_id}")
            status = resp.get_json()
            if status.get("status") == JobStatus.COMPLETED:
                break
            if status.get("status") == JobStatus.FAILED:
                self.fail(f"Job falhou: {status.get('error')}")
            time.sleep(1)
        else:
            self.fail("Timeout aguardando job concluir")

        self.assertEqual(status["status"], JobStatus.COMPLETED)
        self.assertTrue(status["result"]["video_path"])
        self.assertTrue(os.path.exists(status["result"]["video_path"]))

        # Download
        resp = self.client.get(f"/api/slide-video/download/{job_id}")
        self.assertEqual(resp.status_code, 200)

    def test_import_audio(self):
        audio_path = os.path.join(self.tmp, "narration.wav")
        subprocess.run([
            get_ffmpeg_path(), "-y", "-f", "lavfi", "-i", "sine=frequency=500:duration=2.0",
            "-ar", "44100", "-ac", "2", audio_path,
        ], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

        data = {
            "audio": (io.BytesIO(open(audio_path, "rb").read()), "narration.wav"),
        }
        resp = self.client.post(
            "/api/slide-video/import-audio",
            content_type="multipart/form-data",
            data=data,
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertIn("audio_id", payload)
        self.assertTrue(os.path.exists(payload["path"]))

    def test_import_audio_empty_file(self):
        data = {
            "audio": (io.BytesIO(b""), "empty.wav"),
        }
        resp = self.client.post(
            "/api/slide-video/import-audio",
            content_type="multipart/form-data",
            data=data,
        )
        self.assertEqual(resp.status_code, 400)

    def test_import_audio_invalid_extension(self):
        data = {
            "audio": (io.BytesIO(b"not audio"), "malware.exe"),
        }
        resp = self.client.post(
            "/api/slide-video/import-audio",
            content_type="multipart/form-data",
            data=data,
        )
        self.assertEqual(resp.status_code, 400)

    def test_render_rejects_invalid_settings(self):
        video_path = os.path.join(self.tmp, "slide-1.mp4")
        _generate_video(video_path, 2.0)

        data = {"videos": (io.BytesIO(open(video_path, "rb").read()), "slide-1.mp4")}
        resp = self.client.post(
            "/api/slide-video/import",
            content_type="multipart/form-data",
            data=data,
        )
        scenes = resp.get_json()["scenes"]

        payload = {
            "scenes": [{
                "id": scenes[0]["id"],
                "path": scenes[0]["path"],
                "narration_text": "Teste.",
                "narration_voice": "pt-BR-FranciscaNeural",
            }],
            "settings": {"width": 99999},
            "bg_music": "none",
        }
        resp = self.client.post(
            "/api/slide-video/render",
            content_type="application/json",
            data=json.dumps(payload),
        )
        self.assertEqual(resp.status_code, 400)

    def test_render_rejects_invalid_music(self):
        video_path = os.path.join(self.tmp, "slide-1.mp4")
        _generate_video(video_path, 2.0)

        data = {"videos": (io.BytesIO(open(video_path, "rb").read()), "slide-1.mp4")}
        resp = self.client.post(
            "/api/slide-video/import",
            content_type="multipart/form-data",
            data=data,
        )
        scenes = resp.get_json()["scenes"]

        payload = {
            "scenes": [{
                "id": scenes[0]["id"],
                "path": scenes[0]["path"],
                "narration_text": "Teste.",
                "narration_voice": "pt-BR-FranciscaNeural",
            }],
            "settings": {},
            "bg_music": "../../etc/passwd",
        }
        resp = self.client.post(
            "/api/slide-video/render",
            content_type="application/json",
            data=json.dumps(payload),
        )
        self.assertEqual(resp.status_code, 400)

    def test_render_rejects_path_traversal(self):
        payload = {
            "scenes": [{
                "id": "s1",
                "path": "../../etc/passwd",
                "narration_text": "Teste.",
                "narration_voice": "pt-BR-FranciscaNeural",
            }],
            "settings": {},
            "bg_music": "none",
        }
        resp = self.client.post(
            "/api/slide-video/render",
            content_type="application/json",
            data=json.dumps(payload),
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
