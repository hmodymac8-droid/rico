"""The interface every desktop adapter implements."""
from __future__ import annotations

import re
from pathlib import Path

# Leftovers that don't make up a look and may hold private details: logs, backup copies, caches, editor files.
_JUNK_NAME = re.compile(r"(\.(log|swp|swo|tmp|part|old|orig|rej|pyc)$|\.bak($|[-._])|~$|^#.*#$)")
_JUNK_DIR = {"cache", "Cache", "caches", ".cache", "CachedData", "GPUCache", "__pycache__", "logs", "log"}


def is_junk(rel: str) -> bool:
    parts = rel.split("/")
    return bool(_JUNK_NAME.search(parts[-1])) or any(p in _JUNK_DIR for p in parts[2:])


class Desktop:
    id = "generic"
    name = "Generic"

    @classmethod
    def matches_session(cls, xdg_current_desktop: str) -> bool:
        """True when $XDG_CURRENT_DESKTOP says this desktop is the one running."""
        return False

    @classmethod
    def installed(cls) -> bool:
        return False

    def version(self) -> str:
        """e.g. 'KDE Plasma 6.8.4'; '' when unknown."""
        return ""

    def running(self) -> bool:
        """True while a session of this desktop runs for the current user. A switch is then finished at the next
        login, because a running desktop would overwrite the new settings when it closes."""
        return False

    def replace_units(self) -> list[str]:
        """Settings this desktop owns: every rice decides them. A rice without one of them gets the desktop's
        default (the old file is moved aside, never deleted)."""
        return []

    def capture_units(self) -> tuple[list[str], list[str]]:
        """(replace, add) units that exist now and make up the current look; 'add' are assets such as themes."""
        return [], []

    def skip(self, rel: str) -> bool:
        """True for files inside captured folders that must never go into a rice (caches, Rico's own files...)."""
        return is_junk(rel)

    def install_login_hook(self, command: list[str]) -> Path | None:
        """Make `command` run at the next login, before the desktop starts. Returns the hook file."""
        return None

    def remove_login_hook(self) -> None:
        pass

    def login_hook_path(self) -> Path | None:
        return None

    def describe(self, unit: str) -> str:
        """A plain-language name for a unit ('Icon theme: Papirus'); the path when there is none."""
        return "~/" + unit

    def describe_all(self, units) -> list[str]:
        """Plain names for a list of units, each name once (three GTK files are one 'Look of GTK apps')."""
        return list(dict.fromkeys(self.describe(u) for u in units))

    def service_targets(self) -> list[str]:
        """systemd user targets whose .wants folders hold this desktop's session services."""
        return ["graphical-session.target"]
