"""Phase 11 — release engineering gates (§48)."""

import json
import os
import re
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GIT_ROOT = os.path.dirname(ROOT)


def _git_ls_files():
    out = subprocess.check_output(
        ["git", "ls-files"], cwd=GIT_ROOT, text=True,
        stdin=subprocess.DEVNULL)
    return set(out.splitlines())


def test_shipped_first_party_assets_tracked():
    """Assets first-party empacotados devem ser tracked (§4/R3C-5)."""
    tracked = _git_ls_files()
    required = [
        "animatedslidesmaker-desktop/static/logo.png",
        "animatedslidesmaker-desktop/static/hands/hand-default-preview.png",
        "animatedslidesmaker-desktop/assets/hands/drawing-hand.png",
        "animatedslidesmaker-desktop/assets/hands/hand-mask.png",
        "animatedslidesmaker-desktop/assets/app.ico",
        "animatedslidesmaker-desktop/assets/icon.ico",
    ]
    missing = [r for r in required if r not in tracked]
    assert not missing, f"shipped assets não tracked: {missing}"


def test_planner_resources_tracked():
    tracked = _git_ls_files()
    for r in ("planner/prompts/planner_v2.txt",
              "planner/schema/storyboard_plan_v1.json"):
        assert f"animatedslidesmaker-desktop/{r}" in tracked


def test_asset_provenance_ledger():
    p = os.path.join(ROOT, "docs", "ASSET_PROVENANCE.md")
    assert os.path.isfile(p)
    txt = open(p, encoding="utf-8").read()
    for needle in ("static/logo.png", "assets/hands/drawing-hand.png",
                   "SHA-256"):
        assert needle in txt


def test_requirements_lock_exact_pins():
    p = os.path.join(ROOT, "requirements-lock.txt")
    assert os.path.isfile(p)
    pins = {}
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        assert ">=" not in line, f"lock contém faixa: {line}"
        m = re.match(r"^([A-Za-z0-9_.-]+)==([0-9][^ ;]*)$", line)
        assert m, f"linha de lock inválida: {line}"
        pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    for dep in ("flask", "moviepy", "pypdfium2", "edge-tts",
                "kokoro-onnx", "onnxruntime", "waitress"):
        assert dep in pins, f"{dep} ausente do lock"


def test_lock_covers_all_requirements():
    """Todo pacote direto de requirements.txt deve aparecer no lock."""
    direct = set()
    for line in open(os.path.join(ROOT, "requirements.txt"),
                     encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#"):
            name = re.split(r"[><=;!\[ ]", line)[0]
            direct.add(name.lower().replace("_", "-"))
    lock = open(os.path.join(ROOT, "requirements-lock.txt"),
                encoding="utf-8").read().lower()
    missing = {d for d in direct
               if re.search(rf"^{re.escape(d)}==", lock, re.M)
               is None}
    assert not missing, f"deps diretas fora do lock: {missing}"


def test_kokoro_manifest_hashes():
    p = os.path.join(ROOT, "packaging", "kokoro", "manifest.json")
    man = json.load(open(p, encoding="utf-8"))
    files = {a["filename"]: a for a in man["model"]["artifacts"]}
    for fn in ("kokoro-v1.0.fp16.onnx", "voices-v1.0.bin"):
        assert fn in files
        assert re.fullmatch(r"[0-9a-f]{64}", files[fn]["sha256"])
        assert files[fn]["bytes"] > 0
        assert files[fn]["required"] is True


def test_scene_engine_commit_pinned():
    p = os.path.join(ROOT, "packaging", "scene_engine", "manifest.json")
    man = json.load(open(p, encoding="utf-8"))
    assert re.fullmatch(r"[0-9a-f]{40}",
                        man["engine"].get("expected_commit", ""))


def test_version_single_source():
    ver = open(os.path.join(ROOT, "VERSION"),
               encoding="utf-8").read().strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", ver)
    settings = open(os.path.join(ROOT, "config", "settings.py"),
                    encoding="utf-8").read()
    assert "VERSION" in settings
    inno = open(os.path.join(ROOT, "inno_setup.iss"),
                encoding="utf-8").read()
    # /DAppVersion passado por build_release.py; fallback #define
    assert "#define AppVersion" in inno or "#ifndef AppVersion" in inno


def test_stage_scene_engine_commit_gate():
    src = open(os.path.join(ROOT, "tools", "stage_scene_engine.py"),
               encoding="utf-8").read()
    assert "expected_commit" in src
    assert "rev-parse" in src


def test_spec_fail_closed_kokoro():
    src = open(os.path.join(ROOT, "build_desktop.spec"),
               encoding="utf-8").read()
    assert "KOKORO_STAGE_ERROR" in src
    assert "manifest.json" in src


def test_inno_no_appdata_deletion():
    """Installer não deve agendar deleção de %APPDATA% (§35)."""
    inno = open(os.path.join(ROOT, "inno_setup.iss"),
                encoding="utf-8").read()
    src = re.search(r"\[UninstallDelete\](.*?)(\[|\Z)", inno, re.S)
    if src:
        assert "{userappdata}" not in src.group(1).lower()


def test_flask_loopback_only():
    src = open(os.path.join(ROOT, "config", "settings.py"),
                    encoding="utf-8").read()
    assert 'FLASK_HOST = "127.0.0.1"' in src
    assert "0.0.0.0" not in src


def test_no_legacy_whiteboard_label_in_home():
    html = open(os.path.join(ROOT, "templates", "home_desktop.html"),
                encoding="utf-8").read()
    assert "ferramenta legada: quadro branco" not in html.lower()


def test_release_manifest_no_secret_keys():
    """O manifest emitido não pode ler ambiente nem conter segredos."""
    src = open(os.path.join(ROOT, "tools", "build_release.py"),
               encoding="utf-8").read()
    block = src.split("manifest = {", 1)[1].split("}\n", 1)[0]
    assert "os.environ" not in block
    assert "getenv" not in block
    for bad in ("api_key", "password", "authorization"):
        assert bad not in block.lower()


def test_license_inventory_schema():
    p = os.path.join(ROOT, "packaging", "licenses", "inventory.json")
    inv = json.load(open(p, encoding="utf-8"))
    statuses = {"ENGINEERING_COMPLETE", "LEGAL_REVIEW_REQUIRED",
                "REMOVE_OR_REVIEW", "NOT_REDISTRIBUTED"}
    for c in inv["components"]:
        assert c["review_status"] in statuses, c["name"]
        assert c["text_source"]
    names = " ".join(c["name"] for c in inv["components"]).lower()
    for required in ("ffmpeg", "kokoro", "espeak", "edge-tts",
                     "chromium", "node"):
        assert required in names
