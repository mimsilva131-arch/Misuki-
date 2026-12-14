"""Compatibility wrapper for the shared website theme state manager.

The canonical implementation lives in backend.theme_manager so the Discord bot
and Flask website always validate the exact same set of themes.
"""

from backend.theme_manager import SUPPORTED_THEMES, get_theme, set_theme

__all__ = ["SUPPORTED_THEMES", "get_theme", "set_theme"]
