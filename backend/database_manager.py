"""Compatibility loader for the canonical root failover manager.

Render starts the web process from backend/app.py, which makes this directory
the first import location for a module named database_manager. Execute the
canonical root implementation in this module so the whole process shares one
database-manager state.
"""

from pathlib import Path

_ROOT_MANAGER = Path(__file__).resolve().parents[1] / "database_manager.py"
_code = _ROOT_MANAGER.read_text(encoding="utf-8")
exec(compile(_code, str(_ROOT_MANAGER), "exec"), globals(), globals())
