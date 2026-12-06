# Rico — plan

Rico saves, tries, switches and undoes whole Linux desktop setups ("rices") safely, in a few clicks, on any distro and
any desktop. It must be easy for everyone **without** any AI: every normal action is a plain button with a plain
explanation of what will happen.

Decisions so far:

| Topic | Decision |
|---|---|
| Name | **Rico** (command: `rico`) |
| First target | **KDE Plasma 6** (Wayland and X11), tested on Fedora first; the format and adapters are designed for every desktop from day one |
| AI | **Optional add-on, off by default, not in the first version.** The app is complete without it |
| Licence | **GPL-3.0-or-later** |
| Look | **Neutral**: standard Qt / Kirigami, follows whatever theme the user has |

---

## 1. Core ideas

### 1.1 The rice file (`.rice`)
One file per rice: a `tar.zst` archive with a `rice.toml` manifest, a `files/` tree and optional `hooks/` and
`screenshots/`. The same format is used for the user's own saved setups and for shared ones.

```toml
[rice]
name        = "Sirca Glass"
id          = "sirca-glass"            # stable id, [a-z0-9-]
version     = "1.0"
author      = "someone"
description = "Liquid-glass top bar and dock"
screenshots = ["screenshots/desktop.png"]

[target]
desktops = ["kde"]                     # kde | gnome | hyprland | sway | i3 | xfce | cinnamon | mate | generic
session  = ["wayland", "x11"]
min_versions = { kde = "6.0" }

[files]                                 # paths under $HOME captured in files/
include = [".config/kdeglobals", ".config/kwinrc", ".local/share/plasma", "..."]
exclude = [".config/*/cache"]

[needs]                                 # generic names, translated per distro (see 1.3)
packages = ["papirus-icon-theme", "kvantum"]
flatpaks = []
fonts    = ["Inter"]

[system]                                # anything outside $HOME; needs root, always shown and confirmed
files    = []                           # e.g. a KWin plugin; stored under system/
note     = "Installs a KWin effect into /usr/lib64/qt6/plugins (needs sudo)."

[hooks]                                 # run as the user; shown before running
enter = "hooks/enter.sh"                # after the rice is applied   (e.g. sirca-shell-switch on)
exit  = "hooks/exit.sh"                 # before switching away       (e.g. sirca-shell-switch off)

[services]                              # user systemd units the rice brings / starts
user = ["sirca-shell.service"]
```

### 1.2 Desktop adapters
Every desktop works differently, so each gets a small adapter with one interface:
`detect()`, `default_paths()`, `capture()`, `apply()`, `reload()`, `needs_relogin()`, `set_session()`.

| Desktop | Captures | Apply |
|---|---|---|
| **KDE Plasma (v1)** | kdeglobals, kwinrc, kwinrulesrc, plasma-org.kde.plasma.desktop-appletsrc, plasmashellrc, kglobalshortcutsrc, ksplashrc, kscreenlockerrc, color schemes, Plasma styles, look-and-feel, icons, cursors, Konsole, GTK settings, autostart | **Offline**: Plasma writes its settings at logout, so the switch is applied after logout and before Plasma starts (see 2.2) |
| GNOME | dconf dump of the relevant trees, extensions + their state, GTK / shell themes | Live (dconf load, extension enable / disable) |
| Hyprland / Sway / i3 | their config folders, bar, launcher, notification daemon | Live (`hyprctl reload`, `swaymsg reload`, `i3-msg restart`) |
| XFCE / Cinnamon / MATE | xfconf / dconf | Live |
| generic | the paths listed in the manifest | Re-login |

A rice for a **different** desktop also sets the login manager's default session (SDDM, GDM, LightDM), so the user
just logs in and lands in it.

### 1.3 Package adapters
dnf, apt, pacman, zypper, xbps (later: nix, emerge) and Flatpak for everyone. Rices name packages generically; a
mapping table in the repo (`data/packages.toml`) translates them, for example:

```toml
[papirus-icon-theme]
dnf = "papirus-icon-theme"; apt = "papirus-icon-theme"; pacman = "papirus-icon-theme"; zypper = "papirus-icon-theme"
```

A package that can't be found on the user's distro is reported plainly before anything changes, never halfway.

### 1.4 Safety layer (nothing is ever lost)
- **Snapshot before every switch**, through a snapshot adapter: Snapper → plain btrfs → Timeshift → fallback (a
  `.rice` of the current setup, which is always taken anyway).
- **The current setup is saved first**, automatically, as "Before <new rice> — <date>".
- **Preview before anything happens**: files changed / added / removed, packages to install, whether sudo is needed,
  whether a re-login is needed. In plain language.
- **Leftovers are moved aside, not deleted**: autostart entries, startup scripts and similar items that belong to the
  old rice go to a dated folder, so nothing of the old rice keeps running.
- **Undo last switch** and a **history** of every switch, each one restorable.
- **Untrusted scripts are never run silently**: hooks and install scripts are shown before they run; anything needing
  root asks separately.
- A **transaction log** (`~/.local/state/rico/`) so an interrupted switch can be completed or rolled back.

### 1.5 Importing (later phases)
- KDE Store global themes; **Konsave** `.knsv` profiles (easy move for existing users).
- **Dotfiles repositories**: detect the desktop and the files, propose a manifest, the user reviews it.
- **Rices that come with an `install.sh`**: run once inside a snapshot with the changes recorded, producing a clean
  `.rice` that switches later without running the script again.

### 1.6 Try before switching (later phase)
- **Preview window**: the rice's desktop in a nested session (Hyprland / Sway / KWin `--windowed`).
- **Test user**: a throw-away account to try a rice in full isolation.

---

## 2. KDE first: the details

### 2.1 What "a KDE rice" contains
Settings files (list in 1.2), the user's own themes under `~/.local/share` (plasma, color-schemes, icons, aurorae,
kstyle, konsole, wallpapers, fonts), the autostart folder, user systemd units the rice uses, and the panel layout.
Not captured: documents, browser profiles, game libraries, caches, search indexes, wallet data.

### 2.2 Switching on KDE
1. User clicks **Switch** → preview → confirm.
2. Rico saves the current setup (`.rice`) and takes a snapshot.
3. Packages and system files (if any) are installed now, with one sudo prompt.
4. The switch is **staged**: written to `~/.local/state/rico/pending/`.
5. User logs out (Rico offers the button).
6. At the next login, a Plasma pre-start hook (`~/.config/plasma-workspace/env/rico-apply.sh`, run before Plasma
   starts) applies the staged files, runs the exit hook of the old rice and the enter hook of the new one, then removes
   itself. If anything fails, it restores the saved setup and tells the user at login.
7. Emergency path from a text login: `rico undo`.

### 2.3 Tested on (VMs)
Fedora KDE, Kubuntu, KDE neon, Arch + Plasma, openSUSE Tumbleweed; Wayland and X11; Plasma 6.x versions in use.

---

## 3. The app

### 3.1 GUI (neutral)
- **Home**: gallery of rices as screenshot cards; each card: **Switch**, **Preview** (later), **Share**, **Delete**.
- Three big actions: **Save my current setup**, **Undo last switch**, **Get rices** (later).
- **First start wizard**: detects distro, desktop, session, snapshot support; explains in a few sentences what Rico
  will and won't do; saves the current setup as the first rice.
- **Built-in guides** with pictures: "Your first switch", "Getting back if something breaks", "Sharing your rice".
- Every confirmation says what will happen in plain words; no jargon without an explanation.

### 3.2 CLI (same core)
```
rico save [name]        rico list            rico show <rice>
rico switch <rice>      rico undo            rico history
rico export <rice>      rico import <file>   rico doctor   (checks the system and explains problems)
```

### 3.3 Technology
- **Core + CLI: Python 3** (on every distro, good at system work, easy to contribute to). Few dependencies:
  `tomllib` (stdlib), `zstandard` (or the `zstd` command).
- **GUI: Qt 6 / QML with Kirigami** through PySide6: native on KDE, fine everywhere else, follows the user's theme.
- **Packaging**: native packages (rpm via COPR, deb, AUR) and an AppImage. Not Flatpak: Rico needs full access to the
  user's files, the package manager and the session.
- **Tests**: unit tests for the format and adapters; VM-based integration tests per distro / desktop (later in CI).

### 3.4 Repository layout (planned)
```
rico/
  rico/            core: format, safety, history, adapters (desktops/, packages/, snapshots/)
  rico/cli.py      command line
  gui/             Qt / QML app
  data/            package name mapping, KDE path lists
  hooks/           the Plasma pre-start apply hook
  docs/            user guides
  tests/
```

---

## 4. Optional AI add-on (not in v1)
Rico is complete without it. If added later, it is **off by default** and only offered where buttons can't help:
- **Is this safe?** Reads a rice's hooks / install script and explains risks (sudo, downloads, deleting files).
- **Something broke**: reads the relevant logs after a switch and suggests a fix (shown as a button the user presses).
- **Convert dotfiles**: turns an arbitrary dotfiles repository into a reviewed `.rice`.

It can read, never act on its own. Providers: local (Ollama / llama.cpp: private, offline, free) or cloud with the
user's own key; the user chooses on first use, with a plain explanation of the difference.

---

## 5. Phases
1. **Core + CLI for KDE**: `.rice` format, save / switch / undo / history, KDE adapter with offline apply, snapshot
   adapters (Snapper, btrfs, Timeshift, fallback), package adapters (dnf, apt, pacman). Tested on Fedora, then
   Kubuntu and Arch.
2. **GUI**: gallery, first-start wizard, preview of changes, guides.
3. **Sharing and importing**: export / import, Konsave, KDE Store global themes, dotfiles import.
4. **More desktops**: GNOME, Hyprland, Sway, XFCE, Cinnamon; package-name mapping grows.
5. **Try before switching**: nested preview, test user.
6. **Optional AI add-on**.

## 6. Risks and how they're handled
| Risk | Handling |
|---|---|
| Rices that need conflicting system packages | Shown in the preview; snapshot before; undo |
| Desktops behaving differently across versions | Per-desktop adapters with version checks; VM test matrix |
| Plasma overwriting settings at logout | Offline apply at the next login (2.2) |
| Badly written install scripts | Never run silently; run inside a snapshot when importing |
| Users without btrfs | Fallback: Rico's own config backup is always taken |
| Partial switch (power loss, crash) | Transaction log; resume or roll back at next start |

## 7. Phase 1 status (2026-12-06)
Done: `.rice` format (strict, safe extraction), KDE capture (settings, used icon / cursor / GTK themes with their
inherited and linked themes, referenced wallpapers, session services), save / list / show / switch / undo / cancel /
status / repair / history / export / import / delete / doctor, offline apply through a Plasma env script with rollback,
Snapper snapshots, package checks (dnf, apt, pacman, zypper, xbps) and Flatpaks, automatic backups, tests.

Known limits, next steps:
- (done) Unchanged parts of a rice are recognised by a quick fingerprint and never unpacked: a preview takes ~1 s.
- Automatic backups store every theme again. Next: share identical units between rice files.
- `system.requires` is only checked, never installed.
- Tested on Fedora 45 / Plasma 6.8 so far; Kubuntu and Arch VMs still to do.

## 8. Phase 2 status (2026-12-06)
Done: the Rico window (PySide6 + Qt Quick, KDE's control style when installed, otherwise Fusion; it follows the active
theme): gallery with screenshots, first-start welcome, save / update with extra folders, switch preview in plain words
(KDE settings files get plain names), undo, cancel / log out banner, details, import / export / delete, help,
automatic backups toggle, app launcher entry. Backend tested offscreen.

Still to do from phase 2: built-in guides with pictures, a first-start check of the system (snapshots, etc.) shown in
the window (`rico doctor` has it), translations.
