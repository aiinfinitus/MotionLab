"""Biblioteca de ilustracao procedural: o visual do app, desenhado por codigo."""

from .tokens import CANVAS, THEMES, canvas, theme
from .render import render_html, render_scene

__all__ = ["CANVAS", "THEMES", "canvas", "theme", "render_scene", "render_html"]
