#!/usr/bin/env python3
"""Diagnostico local de ambiente MotionLab.

Nao instala nada e nao acessa rede. O resultado alimenta o manifesto de
ambiente da homologacao.
"""

from __future__ import annotations

import argparse
import ctypes
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _run(command: list[str], timeout: int = 8) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "error": type(exc).__name__}
    return {
        "available": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def _first_line_version(result: dict[str, Any]) -> str | None:
    if not result.get("available"):
        return None
    text = result.get("stdout") or result.get("stderr") or ""
    return text.splitlines()[0] if text else None


def _memory_bytes() -> int | None:
    if os.name != "nt":
        return None
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
        return None
    return int(status.ullTotalPhys)


def _python_packages() -> dict[str, str | None]:
    names = [
        "pytest", "iniconfig", "packaging", "pluggy", "pygments", "colorama",
        "flask", "opencv-python", "numpy", "pillow", "edge-tts", "kokoro-onnx",
        "onnxruntime", "soundfile", "moviepy", "requests", "cryptography",
    ]
    out: dict[str, str | None] = {}
    for name in names:
        try:
            out[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            out[name] = None
    return out


def _chromium_candidates() -> dict[str, Any]:
    path_candidates = []
    for exe in ("chrome", "chromium", "chromium-browser", "chrome-headless-shell"):
        found = shutil.which(exe)
        if found:
            path_candidates.append(found)
    rooted = [
        ROOT / "vendor" / "asm_shell" / "packaging" / "scene_engine" / "runtime",
        ROOT / "vendor" / "scene_engine" / "node_modules" / "playwright-core" / ".local-browsers",
    ]
    filesystem_candidates = []
    for root in rooted:
        if root.exists():
            for pattern in ("chrome.exe", "chromium.exe", "chrome-headless-shell.exe", "headless_shell.exe"):
                filesystem_candidates.extend(str(p) for p in root.rglob(pattern))
    return {
        "path_candidates": sorted(set(path_candidates)),
        "filesystem_candidates": sorted(set(filesystem_candidates)),
        "available": bool(path_candidates or filesystem_candidates),
    }


def collect() -> dict[str, Any]:
    python_exe = Path(sys.executable)
    node_result = _run(["node", "--version"])
    npm_command = "npm.cmd" if os.name == "nt" else "npm"
    npm_result = _run([npm_command, "--version"])
    ffmpeg_result = _run(["ffmpeg", "-version"])
    ffprobe_result = _run(["ffprobe", "-version"])
    chromium = _chromium_candidates()

    playwright_version = None
    package_json = ROOT / "vendor" / "scene_engine" / "node_modules" / "playwright" / "package.json"
    if package_json.exists():
        try:
            playwright_version = json.loads(package_json.read_text(encoding="utf-8")).get("version")
        except (OSError, json.JSONDecodeError):
            pass

    return {
        "generated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "host": {
            "os": platform.platform(),
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "memory_bytes": _memory_bytes(),
        },
        "python": {
            "executable": str(python_exe),
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "in_virtualenv": sys.prefix != sys.base_prefix,
            "prefix": sys.prefix,
            "base_prefix": sys.base_prefix,
            "packages": _python_packages(),
        },
        "node": {
            "path": shutil.which("node"),
            "version": (node_result.get("stdout") or "").strip() or None,
            "available": bool(node_result.get("available")),
        },
        "npm": {
            "path": shutil.which("npm") or shutil.which("npm.cmd"),
            "version": (npm_result.get("stdout") or "").strip() or None,
            "available": bool(npm_result.get("available")),
        },
        "ffmpeg": {
            "path": shutil.which("ffmpeg"),
            "first_line": _first_line_version(ffmpeg_result),
            "available": bool(ffmpeg_result.get("available")),
        },
        "ffprobe": {
            "path": shutil.which("ffprobe"),
            "first_line": _first_line_version(ffprobe_result),
            "available": bool(ffprobe_result.get("available")),
        },
        "chromium": chromium,
        "playwright": {
            "package_version": playwright_version,
            "package_present": playwright_version is not None,
            "browser_download_policy": "skipped/not provisioned in F0.2",
        },
        "repository": {
            "root": str(ROOT),
            "environment_lock": str(ROOT / "environment.lock.json"),
            "requirements_dev": str(ROOT / "requirements-dev.txt"),
            "node_lock": str(ROOT / "vendor" / "scene_engine" / "package-lock.json"),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnostico de ambiente MotionLab")
    parser.add_argument("--output", type=Path, help="grava JSON em arquivo")
    args = parser.parse_args()
    data = collect()
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
