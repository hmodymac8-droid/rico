# Rico

Save, try, switch and undo whole Linux desktop setups ("rices") safely.

- **Save** your current desktop as a rice before trying anything.
- **Switch** between rices: Rico shows exactly what will change first.
- **Undo** any switch: your setup is saved before every switch (plus a system snapshot where available), so nothing is ever lost.
- **Share** a rice as a single `.rice` file.

```
./install.sh
rico save "My setup"
rico switch other-rice      # shows what changes, then asks
rico undo                   # back to before
```

See **[docs/USING.md](docs/USING.md)** for the guide.

**Status:** KDE Plasma 6, with a command line (`rico`) and a window (`rico gui`, or *Rico* in your app launcher). More desktops follow; see [PLAN.md](PLAN.md).
Requires Python 3.11+, and zstd (built into Python 3.14+). The window also needs PySide6.

Run the tests: `PYTHONPATH=.:tests python3 -m unittest discover -s tests`

Licence: GPL-3.0-or-later.
