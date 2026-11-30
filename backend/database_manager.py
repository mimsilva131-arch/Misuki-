"""Compatibility wrapper for the canonical database failover manager.

The application has one failover state per Render process/environment.
Keeping the implementation in the repository root prevents the web backend
and Discord bot from maintaining two independent failover states.
"""

from database_manager import *  # noqa: F401,F403
