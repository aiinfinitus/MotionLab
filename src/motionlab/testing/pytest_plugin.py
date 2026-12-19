"""Plugin pytest do harness offline MotionLab.

Pode ser carregado explicitamente em suites vendorizadas com
``pytest -p motionlab.testing.pytest_plugin`` sem editar ``vendor/``.
"""

from __future__ import annotations

import pytest

from motionlab.testing.network_guard import NetworkGuard
from motionlab.testing.tts_fixtures import SyntheticTtsBoundary

# Testes legados que alcançavam Edge TTS real antes da F0.2.
VENDOR_EDGE_TEST_MARKERS = (
    "test_render_scene_video_longer_than_audio",
    "test_render_scene_video_shorter_than_audio",
    "test_render_project_two_scenes",
    "test_end_to_end_two_videos_different_durations",
    "test_render_status_download_flow",
    "test_job_dir_cleaned_after_cancel",
)


@pytest.fixture(autouse=True)
def offline_network_guard(request):
    """Bloqueio processual default; loopback explicito permanece permitido."""
    if request.node.get_closest_marker("network_control"):
        yield None
        return
    guard = NetworkGuard().install()
    try:
        yield guard
    finally:
        guard.restore()


@pytest.fixture(autouse=True)
def vendor_edge_tts_boundary(request, monkeypatch):
    """Substitui apenas o boundary TTS nos testes legados identificados.

    O restante do caminho (FFmpeg, probing, fila/endpoints) continua real.
    O patch permanece ativo durante polling do endpoint porque a fixture vive
    ate o fim do teste.
    """
    nodeid = request.node.nodeid.replace("\\", "/")
    if not any(marker in nodeid for marker in VENDOR_EDGE_TEST_MARKERS):
        yield None
        return
    try:
        import engine.audio as engine_audio
        import slide_render.scene_renderer as scene_renderer
    except ImportError:
        yield None
        return
    boundary = SyntheticTtsBoundary()
    monkeypatch.setattr(scene_renderer, "generate_tts_audio", boundary.generate)
    monkeypatch.setattr(engine_audio, "generate_tts_audio", boundary.generate)
    yield boundary
