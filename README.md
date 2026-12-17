# anti-afk

Keeps your PC from going AFK / idle by pressing a key every so often. The
timing has a percentage **jitter** so it doesn't look robotic.

Written in Python with [pynput](https://pypi.org/project/pynput/), so it runs on
**Windows, macOS and Linux**.

## Install

```bash
pip install -r requirements.txt
```

## Use

Run it with no arguments for a guided setup. Press Enter at any question to keep
the default:

```bash
python anti_afk.py
```

```
Key(s) to press, separated by spaces [shift]:
Delay between presses, in seconds (1-86400) [60]: 45
Jitter, in percent (0-90, 0 = exact timing) [25]:
Only press while you're idle? (y/n) [n]: y
```

Or pass everything on the command line:

```bash
python anti_afk.py -k space -i 60 -j 30          # Space every ~60 s (42-78 s)
python anti_afk.py -k w a s d -i 45 --idle-only  # random WASD key, only when you're idle
python anti_afk.py --dry-run -i 2 -n 3           # show what it would do, press nothing
```

While it runs: **F8** pauses/resumes, **F9** or **Ctrl+C** quits.

| Option | Default | Meaning |
|---|---|---|
| `-k, --keys` | `shift` | Key(s) to press: one character (`w`, `1`) or a name (`space`, `shift`, `ctrl`, `f1`…`f20`, …) |
| `-i, --interval` | `60` | Base delay between presses, in seconds (1–86400) |
| `-j, --jitter` | `25` | Random ± percent on the delay **and** on how long the key is held (0–90) |
| `--hold` | `0.1` | Base time each key is held down, in seconds (0.02–5) |
| `--mode` | `random` | With several keys: `random` or `cycle` |
| `--idle-only` | off | Only press after you've been idle (no keyboard or mouse) for the whole delay |
| `-n, --count` | `0` | Stop after this many presses (0 = forever) |
| `--start-delay` | `3` | Seconds to wait before starting |
| `--pause-key` / `--quit-key` | `f8` / `f9` | Hotkeys; `none` turns one off |
| `--dry-run` | off | Log what would be pressed without pressing |

### Why Shift is the default

Shift is on every keyboard, it's the same on every OS, and it does nothing when
pressed on its own. F15 is a popular choice on Windows and macOS, but most Linux
keyboard layouts don't include it. Keys like Alt, Win/Cmd, Enter, Esc or Tab do
work, but the script warns you because they can open menus or submit things.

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

- **Windows:** works out of the box. Some games with anti-cheat ignore or flag
  simulated input.
- **macOS:** allow your terminal (Terminal, iTerm, VS Code…) under
  *System Settings → Privacy & Security → Accessibility*, or nothing gets pressed.
- **Linux:** needs an X11 session (or apps running under XWayland). Native
  Wayland apps don't see simulated input. Character keys are sent through the
  XTest extension so they count as real input.

## Tests

```bash
python -m unittest discover -s tests
```
