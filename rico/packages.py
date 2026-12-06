"""Package managers. Rices name packages generically; data/packages.toml translates names that differ between
distributions. A package missing from the table is assumed to have the same name everywhere."""
from __future__ import annotations

import tomllib
from importlib import resources

from .util import have, run

# (id, command that must exist, how to check one package, how to install, distro family in plain words)
MANAGERS = [
    ("dnf", "dnf", ["rpm", "-q", "--whatprovides"], ["dnf", "install", "-y"], "Fedora"),
    ("apt", "apt-get", ["dpkg-query", "-W", "-f=${Status}"], ["apt-get", "install", "-y"], "Debian / Ubuntu"),
    ("pacman", "pacman", ["pacman", "-Qq"], ["pacman", "-S", "--needed", "--noconfirm"], "Arch"),
    ("zypper", "zypper", ["rpm", "-q", "--whatprovides"], ["zypper", "--non-interactive", "install"], "openSUSE"),
    ("xbps", "xbps-install", ["xbps-query"], ["xbps-install", "-y"], "Void"),
]


class PackageManager:
    def __init__(self, ident, check, install, family):
        self.id, self._check, self._install, self.family = ident, check, install, family

    def translate(self, generic: str) -> str | None:
        """The distro's name for a generic package name; None when the package doesn't exist on this distro."""
        entry = _table().get(generic)
        if entry is None:
            return generic
        name = entry.get(self.id, generic)
        return name or None             # "" in the table = not available on this distro

    def installed(self, name: str) -> bool:
        r = run(self._check + [name], timeout=30)
        if self.id == "apt":
            return r.returncode == 0 and "install ok installed" in r.stdout
        return r.returncode == 0

    def install_command(self, names: list[str]) -> list[str]:
        return ["sudo"] + self._install + names


def detect() -> PackageManager | None:
    for ident, cmd, check, install, family in MANAGERS:
        if have(cmd) and have(check[0]):
            return PackageManager(ident, check, install, family)
    return None


def missing(generic: list[str]) -> tuple[list[str], list[str]]:
    """(distro package names to install, generic names that don't exist on this distro)."""
    pm = detect()
    if pm is None or not generic:
        return [], list(generic) if pm is None else []
    todo, unavailable = [], []
    for g in generic:
        n = pm.translate(g)
        if n is None:
            unavailable.append(g)
        elif not pm.installed(n):
            todo.append(n)
    return todo, unavailable


def missing_flatpaks(ids: list[str]) -> list[str]:
    if not ids:
        return []
    if not have("flatpak"):
        return list(ids)
    return [i for i in ids if run(["flatpak", "info", i], timeout=30).returncode != 0]


_TABLE = None


def _table() -> dict:
    global _TABLE
    if _TABLE is None:
        try:
            _TABLE = tomllib.loads(resources.files("rico.data").joinpath("packages.toml").read_text())
        except (OSError, tomllib.TOMLDecodeError, ModuleNotFoundError):
            _TABLE = {}
    return _TABLE
