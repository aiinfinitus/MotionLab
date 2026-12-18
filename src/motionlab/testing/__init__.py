"""Infraestrutura de testes offline do MotionLab.

Nao e runtime do produto: existe para tornar a homologacao local verificavel
sem depender de provedores externos.
"""

from .network_guard import NetworkGuard, OfflineNetworkError

__all__ = ["NetworkGuard", "OfflineNetworkError"]
