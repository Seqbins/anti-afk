# anti-afk

Keeps your PC from going AFK / idle by pressing a key while you're away. The
timing has a percentage **jitter** so it doesn't look robotic.

- Only presses while you're idle (default), so it never interferes with your typing.
- Randomized delays and key-hold times.
- Every setting is validated; timers can never be zero or negative.
- Windows, macOS and Linux (X11). Python 3.9+, or the ready-made Windows `.exe`.

## Windows: download the app

1. Download `anti-afk-<version>-windows-x64.exe` from the
   [Releases](../../releases) page. It's a single file; nothing to install or unzip.
2. Double-click it and answer the setup questions. Press Enter at any question
   to keep the default.

The app is not code-signed, so Windows SmartScreen may say *"Windows protected
your PC"*. Click **More info → Run anyway**. Some antivirus tools also flag apps
that send key presses. To check your download, run `Get-FileHash .\anti-afk-*.exe`
in PowerShell and compare it with the SHA-256 shown next to the file on the
release page. Or build it yourself from source (see [Building the .exe](#building-the-exe)).

## Run from source

```bash
pip install -r requirements.txt
python anti_afk.py
```

```
Anti-AFK setup. Press Enter to keep the default in [brackets].

Key(s) to press, separated by spaces [f15]:
Delay between presses, in seconds (1-86400) [60]: 45
Jitter, in percent (0-90, 0 = exact timing) [25]:
Only press while you're idle? (y/n) [y]:
```

Or pass everything on the command line (same options for `anti-afk.exe`):

```bash
python anti_afk.py -k space -i 60 -j 30        # Space every ~60 s (42-78 s) while you're idle
python anti_afk.py -k w a s d -i 45 --always   # random WASD key, even while you're active
python anti_afk.py --dry-run -i 2 -n 3         # show what it would do, press nothing
```

While it runs: **F8** pauses/resumes, **F9** or **Ctrl+C** quits.

| Option | Default | Meaning |
|---|---|---|
| `-k, --keys` | `f15` on Windows, `shift` elsewhere | Key(s) to press: one character (`w`, `1`) or a name (`space`, `shift`, `ctrl`, `f1`…`f20`, …) |
| `-i, --interval` | `60` | Base delay between presses, in seconds (1–86400) |
| `-j, --jitter` | `25` | Random ± percent on the delay **and** on how long the key is held (0–90) |
| `--hold` | `0.1` | Base time each key is held down, in seconds (0.02–5) |
| `--mode` | `random` | With several keys: `random` or `cycle` |
| `--always` | off | Press on schedule even while you're using the PC |
| `-n, --count` | `0` | Stop after this many presses (0 = forever) |
| `--start-delay` | `3` | Seconds to wait before starting |
| `--pause-key` / `--quit-key` | `f8` / `f9` | Hotkeys; `none` turns one off |
| `--dry-run` | off | Log what would be pressed without pressing |

### Idle-only mode (default)

The delay only counts down while you're not using the keyboard or mouse. Any
input restarts it, so a key is pressed only after you've been away for the
whole delay. It can't interrupt your typing or turn a click into a Shift-click.
Use `--always` to press on a fixed schedule instead.

### Default key

- **Windows: F15.** Windows has an F15 key code but almost no keyboard has the
  key, and apps don't use it. It counts as activity without changing anything
  you do. The Windows app *Caffeine* uses the same trick.
- **macOS and Linux: Shift.** Most Linux keyboard layouts lack F15, and on some
  Macs F15 changes the screen brightness. Shift does nothing when pressed on its own.

Keys like Alt, Win/Cmd, Enter, Esc or Tab work, but the script warns you,
because they can open menus or submit things.

### How the jitter works

With `-i 60 -j 25`, each delay is somewhere between 45 and 75 seconds. Values
come from a triangular distribution centred on 60, so most delays are close to
60 and only a few are near the edges, which looks more like a person than a
flat random spread. The key hold time is jittered the same way.

### Input validation

Every value is checked, both on the command line and in the guided setup (which
asks again until the answer is valid):

- Numbers must be real, finite numbers inside the ranges above. Negative values,
  text, `nan`/`inf` and empty answers are rejected. `--count` must be a whole number.
- Keys must be one printable character or a known key name. Duplicates are dropped.
- The pause and quit hotkeys must be different, and can't also be keys to press.
- On Linux, F-keys missing from your keyboard layout are rejected before starting.
- **No negative timers:** jitter is capped at 90 %, and every jittered delay
  and hold time is floored at a positive minimum (0.5 s and 20 ms).

If a key fails to press while running, it's skipped from then on and the others
keep going. The script stops only if none are left.

## Platform notes

- **Windows:** key presses go through `SendInput`, like a real keyboard, so they
  reset the idle timer behind sleep, screen lock and "Away" status.
  - **Run as administrator** if the window you're in runs as administrator
    (some games, launchers and installers). Otherwise Windows blocks the presses.
  - The F8/F9 hotkeys also reach the window you're in.
  - Input from tools that simulate keys (some remote-control or keyboard-sharing
    apps) counts as "not you", so idle-only mode may press while you use them.
- **macOS:** allow your terminal (Terminal, iTerm, VS Code…) under
  *System Settings → Privacy & Security* in **Accessibility**, and also in
  **Input Monitoring** for the hotkeys and idle detection. On Mac laptops F8 and
  F9 are media keys, so press **Fn+F8 / Fn+F9**, or choose other hotkeys.
- **Linux:** needs an X11 session (or apps running under XWayland); native
  Wayland apps don't see simulated input. Character keys are sent through the
  XTest extension so they count as real input.
- **Games:** many games accept the presses, but some (especially with
  anti-cheat) ignore or flag simulated input.

Key pressing has been tested on Linux (X11). The tests and the Windows build
also run on Windows and macOS in GitHub Actions, but key pressing hasn't been
hand-tested on those yet.

## Use responsibly

Some games, employers and online services don't allow tools that keep you
looking active. Check their rules before using it.

## Building the .exe

Run this on Windows (PyInstaller can't make a Windows `.exe` on another OS):

```bash
pip install -r requirements.txt pyinstaller
python build.py --release v1.0.0
```

This makes `dist/anti-afk.exe`, plus release copies in `dist/release/`:
`anti-afk-v1.0.0-windows-x64.exe` and `LICENSES.txt`. The `.exe`'s SHA-256
hash is shown in the build's output (no `.sha256` file is created).
The `.exe` also shows its version under *Properties → Details*.

The single-file `.exe` unpacks itself to a temporary folder each time it
starts, so it takes a second longer to start than a folder build, and antivirus
tools flag it slightly more often. If that's a problem, `python build.py --onedir`
builds a folder with `anti-afk.exe` and its files instead.

Every push to GitHub also builds and tests the app on Windows with the
[Build workflow](.github/workflows/build.yml). Download it from the run's
**Artifacts** section to try it. To publish a release, push a version tag, and
the `.exe` and `LICENSES.txt` are attached to the release:

```bash
git tag v1.0.0
git push origin v1.0.0
```

## Tests

```bash
python -m unittest discover -s tests
```

## License

[MIT](LICENSE) © 2026 Seqbins.

The Windows app also includes [pynput](https://github.com/moses-palmer/pynput)
(LGPL-3.0), [six](https://github.com/benjaminp/six) (MIT) and the Python
runtime (PSF License). Their license texts are built into the app
(`anti-afk.exe --licenses` shows them) and are in `LICENSES.txt` on each release.
To use a modified pynput, as its LGPL license allows, rebuild the app from
source with `build.py`.
