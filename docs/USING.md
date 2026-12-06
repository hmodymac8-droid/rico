# Using Rico

Rico keeps whole desktop setups ("rices") so you can switch between them and always come back.
Right now it works with **KDE Plasma 6**. Other desktops come later.

## Install

```
git clone https://github.com/hmodymac8-droid/rico
cd rico
./install.sh
```

This installs Rico for your user only, so no password is needed. To remove Rico: `./install.sh --uninstall`. Your saved rices are kept.

## The Rico window

Open **Rico** from your app launcher, or type `rico gui`.

- **Save current setup** keeps how your desktop looks now. Later you can update it, or save it as a new rice. Rico takes a screenshot for the card.
- **Switch** on a card shows what will change, in plain words, and asks before doing anything.
- **Undo last switch** goes back to how things were before the last switch.
- **Import…** adds a `.rice` file someone shared. The **⋮** menu on a card shares (exports) or deletes it.
- **Show automatic backups** lists the setups Rico saved before each switch. You can switch back to any of them.

The window needs PySide6: `python3-pyside6` on Fedora, `python3-pyside6.qtquick` on Debian / Ubuntu, `pyside6` on Arch. The `rico` command works without it.

## The basics (command line)

| You want to… | Type |
|---|---|
| Save how your desktop looks now | `rico save "My setup"` |
| Update the rice you're using after tweaking it | `rico save` |
| See your rices | `rico list` |
| See what a rice contains | `rico show my-setup` |
| Switch to a rice | `rico switch my-setup` |
| See what a switch would change, without doing it | `rico switch my-setup --dry-run` |
| Go back to how things were before the last switch | `rico undo` |
| Change your mind before logging out | `rico cancel` |
| Check that everything is fine | `rico doctor` |

## How a switch works

1. **Rico shows you what will change** and asks before doing anything.
2. **Rico saves your current setup** as an automatic backup, so it can always come back. If your system has Snapper, it also takes a snapshot.
3. **You log out and back in.** Plasma saves its settings when it closes, so Rico applies the new rice at the next login, before Plasma starts. That way Plasma can't overwrite it.
4. After you log in, a notification confirms the switch.

Nothing is ever deleted. Files a switch replaces are first put aside, and they come back when you switch back or run `rico undo`.

## Rices with their own programs (bars, docks, …)

Some rices come with a program of their own: a custom bar, a dock, a widget engine. Tell Rico which folders belong to it with `--add`, so they go away and come back with the rice:

```
rico save "Glass" --add ~/.config/my-bar --add ~/.local/share/my-bar
```

**Background services:** Rico detects them by itself, from the services your desktop session starts out of your home folder. You can also name them with `--service my-bar.service`. They're turned on with the rice and off when you leave it.

**Scripts:** if a rice needs a command to run when you switch to it or away from it, add `--enter-hook "command"` or `--exit-hook "command"`. Rico always shows a rice's scripts before running them.

## Sharing

```
rico export my-setup ~/Desktop       # creates ~/Desktop/my-setup.rice
rico import my-setup.rice            # on another computer
```

A `.rice` file holds settings and themes from the home folder only. When it's imported, Rico checks every file inside: nothing can be written outside your home folder.

## If something goes wrong

- **The desktop looks broken after a switch:** run `rico undo`, then log out and back in.
- **You can't reach the desktop at all:** press **Ctrl+Alt+F3**, log in, run `rico undo`, then reboot. With no desktop running, Rico applies the undo immediately.
- **A switch was interrupted** (crash, power loss): `rico status` says so, and `rico repair` puts your previous setup back.
- **Older states:** `rico list --all` shows the automatic backups, and you can `rico switch` to any of them. With Snapper, your system snapshots are also there.
