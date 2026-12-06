"""System snapshots before a switch, with whatever the system has. Rico's own settings backup is always taken as
well, so a system without snapshots is still safe for everything a rice changes in the home folder."""
from __future__ import annotations

import os
from dataclasses import dataclass

from .util import have, run


@dataclass
class Result:
    tool: str               # "snapper", "timeshift" or ""
    made: list[str]         # e.g. ["home #7", "root #21"]
    note: str               # plain-language explanation, shown to the user


def _snapper_configs() -> list[str]:
    r = run(["snapper", "--csvout", "list-configs", "--columns", "config"], timeout=30)
    if r.returncode != 0:
        return []
    lines = [l.strip() for l in r.stdout.splitlines()[1:] if l.strip()]
    return lines


def available() -> str:
    if have("snapper") and _snapper_configs():
        return "snapper"
    if have("timeshift"):
        return "timeshift"
    return ""


def take(description: str, allow_password_prompt: bool = False) -> Result:
    """Snapshot with Snapper (configs the user may use without a password) or Timeshift (needs an admin password,
    asked through pkexec only when `allow_password_prompt`)."""
    if have("snapper"):
        configs = _snapper_configs()
        made = []
        # home first: that's where a rice lives
        for c in sorted(configs, key=lambda c: (c != "home", c)):
            r = run(["snapper", "-c", c, "create", "-d", description, "-c", "number",
                     "--userdata", "rico=yes", "--print-number"], timeout=120)
            if r.returncode == 0 and r.stdout.strip().isdigit():
                made.append(f"{c} #{r.stdout.strip()}")
        if made:
            return Result("snapper", made, "Snapshot taken with Snapper: " + ", ".join(made) + ".")
        if configs:
            return Result("snapper", [], "Snapper is set up, but your user may not make snapshots with it "
                          "(it needs ALLOW_USERS in the Snapper config). Rico's own backup is kept instead.")
    if have("timeshift"):
        if not allow_password_prompt:
            return Result("timeshift", [], "Timeshift needs your password for a snapshot; skipped. Rico's own "
                          "backup is kept. Use --snapshot to be asked for the password.")
        cmd = ["timeshift", "--create", "--comments", description]
        cmd = (["pkexec"] + cmd) if os.geteuid() != 0 else cmd
        r = run(cmd, timeout=1800)
        if r.returncode == 0:
            return Result("timeshift", ["timeshift"], "Snapshot taken with Timeshift.")
        return Result("timeshift", [], "The Timeshift snapshot failed; Rico's own backup is kept.")
    return Result("", [], "No snapshot tool found (Snapper or Timeshift); Rico's own backup of your settings is kept.")
