"""Desktop adapters: each desktop knows which files make up its look and how a switch is applied.

Every adapter has the same small interface (see base.Desktop). Adding a desktop = adding one module here and
registering it in ADAPTERS; nothing else in Rico changes."""
from __future__ import annotations

import os

from ..util import RicoError
from .base import Desktop
from .kde import KDE

ADAPTERS: list[type[Desktop]] = [KDE]
NAMES = {a.id: a.name for a in ADAPTERS}


def by_id(desktop_id: str) -> Desktop:
    for a in ADAPTERS:
        if a.id == desktop_id:
            return a()
    raise RicoError(f"Rico does not support {desktop_id!r} yet.")


def detect() -> Desktop:
    """The desktop in use: from the running session first, then (from a text login) from what is installed."""
    current = os.environ.get("XDG_CURRENT_DESKTOP", "")
    for a in ADAPTERS:
        if a.matches_session(current):
            return a()
    for a in ADAPTERS:
        if a.installed():
            return a()
    supported = ", ".join(a.name for a in ADAPTERS)
    raise RicoError(f"Rico could not find a supported desktop. For now it supports: {supported}. "
                    f"Support for more desktops is planned.")
