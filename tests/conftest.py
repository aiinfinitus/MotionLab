"""Harness offline da suite propria MotionLab.

A implementacao fica em ``motionlab.testing.pytest_plugin`` para que a mesma
politica possa ser carregada nas suites vendorizadas sem editar ``vendor/``.
"""

from motionlab.testing.pytest_plugin import (  # noqa: F401
    offline_network_guard,
    vendor_edge_tts_boundary,
)
