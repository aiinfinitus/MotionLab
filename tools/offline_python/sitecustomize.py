"""sitecustomize do harness offline para processos Python filhos.

Este arquivo so atua quando MOTIONLAB_OFFLINE_NETWORK=1. Ele fica fora do
runtime normal e entra no PYTHONPATH apenas pelo harness de testes.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

if os.environ.get("MOTIONLAB_OFFLINE_NETWORK") == "1":
    root = Path(__file__).resolve().parents[2]
    src = str(root / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from motionlab.testing.network_guard import NetworkGuard

    _MOTIONLAB_NETWORK_GUARD = NetworkGuard().install()
