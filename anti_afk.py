#!/usr/bin/env python3
"""
anti_afk.py - keep your PC from going AFK / idle.

Presses a key you choose every N seconds while you're away (F15 by default
on Windows, Shift elsewhere). A percentage jitter is applied to both the
delay between presses and how long the key is held, so the timing never
repeats exactly. Works on Windows, macOS and Linux (X11) through pynput.

Examples:
    python anti_afk.py                          # interactive setup (Enter = defaults)
    python anti_afk.py -k space -i 60 -j 30     # space every ~60 s, +/-30 %
    python anti_afk.py -k w a s d -i 45 --always   # press even while you're active
    python anti_afk.py --dry-run -i 2 -n 3      # see what it would do, press nothing
"""

from __future__ import annotations

import argparse
import itertools
import math
import os
import random
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

try:
    from pynput import keyboard, mouse
    _PYNPUT_ERROR: Exception | None = None
except Exception as exc:  # ImportError, or no usable display backend
    keyboard = mouse = None
    _PYNPUT_ERROR = exc


# --------------------------------------------------------------------------- #
# settings and limits
# --------------------------------------------------------------------------- #
# Windows: F15 exists as a key code but no keyboard has it and no app uses it,
# so it counts as activity without ever changing what you type.
# Elsewhere: Shift. Most Linux keymaps lack F15, and on some Macs F15 changes
# the screen brightness. Shift does nothing when pressed on its own.
DEFAULT_KEY = "f15" if sys.platform == "win32" else "shift"

INTERVAL_DEFAULT, INTERVAL_MIN, INTERVAL_MAX = 60.0, 1.0, 86_400.0   # seconds
JITTER_DEFAULT, JITTER_MIN, JITTER_MAX = 25.0, 0.0, 90.0             # percent
HOLD_DEFAULT, HOLD_MIN, HOLD_MAX = 0.10, 0.02, 5.0                   # seconds
START_DEFAULT, START_MIN, START_MAX = 3.0, 0.0, 3_600.0              # seconds
COUNT_MIN, COUNT_MAX = 0, 1_000_000

# Hard floors for jittered values: a timer can never be zero or negative.
MIN_DELAY = 0.5
MIN_HOLD = 0.02

# Special key names that pynput provides on all three platforms.
SPECIAL_KEYS = frozenset(
    {
        "alt", "alt_l", "alt_r", "backspace", "caps_lock", "cmd", "cmd_l", "cmd_r",
        "ctrl", "ctrl_l", "ctrl_r", "delete", "down", "end", "enter", "esc", "home",
        "left", "page_down", "page_up", "right", "shift", "shift_l", "shift_r",
        "space", "tab", "up",
    }
    | {f"f{n}" for n in range(1, 21)}
)

ALIASES = {
    "spacebar": "space", "return": "enter", "control": "ctrl", "escape": "esc",
    "del": "delete", "pgup": "page_up", "pgdn": "page_down", "capslock": "caps_lock",
    "win": "cmd", "windows": "cmd", "super": "cmd", "command": "cmd", "option": "alt",
}

# Keys that work but often do something visible when pressed on their own.
RISKY_KEYS = frozenset({"alt", "alt_l", "alt_r", "cmd", "cmd_l", "cmd_r", "enter", "esc", "tab",
                        "backspace", "delete", "caps_lock"})


# --------------------------------------------------------------------------- #
# validation
# --------------------------------------------------------------------------- #
def parse_number(text: str, name: str, lo: float, hi: float, integer: bool = False) -> float:
    """Parse and range-check a number typed by the user. Raises ValueError."""
    raw = str(text).strip()
    if not raw:
        raise ValueError(f"{name} can't be empty")
    if raw.startswith("-"):
        raise ValueError(f"{name} can't be negative (got {raw})")
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number (got '{raw}')") from None
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number (got '{raw}')")
    if integer:
        if value != int(value):
            raise ValueError(f"{name} must be a whole number (got '{raw}')")
        value = int(value)
    if not lo <= value <= hi:
        raise ValueError(f"{name} must be between {lo:g} and {hi:g} (got {raw})")
    return value


def validate_key(name: str) -> str:
    """Return a normalised key name, or raise ValueError if it isn't usable."""
    raw = str(name)
    if raw == " ":
        return "space"
    raw = raw.strip()
    if not raw:
        raise ValueError("key can't be empty")
    if len(raw) == 1:
        if not raw.isprintable():
            raise ValueError(f"'{raw!r}' isn't a printable key")
        return raw.lower()  # 'W' means the W key, not Shift+W
    low = ALIASES.get(raw.lower(), raw.lower())
    if low not in SPECIAL_KEYS:
        raise ValueError(
            f"unknown key '{raw}'. Use one character (a, w, 1 ...) or one of: "
            + ", ".join(sorted(k for k in SPECIAL_KEYS if not k[1:].isdigit()))
            + ", f1-f20"
        )
    return low


def validate_keys(names: list[str]) -> list[str]:
    keys: list[str] = []
    for n in names:
        k = validate_key(n)
        if k not in keys:  # drop duplicates
            keys.append(k)
    if not keys:
        raise ValueError("give at least one key")
    return keys


def validate_hotkey(name: str) -> str | None:
    if str(name).strip().lower() == "none":
        return None
    return validate_key(name)


def check_combination(keys: list[str], pause: str | None, quit_: str | None) -> None:
    if pause is not None and pause == quit_:
        raise ValueError(f"pause and quit hotkeys must be different (both are '{pause}')")
    for hk, label in ((pause, "pause"), (quit_, "quit")):
        if hk is not None and hk in keys:
            raise ValueError(f"'{hk}' is the {label} hotkey, so it can't also be a key to press")


# --------------------------------------------------------------------------- #
# timing
# --------------------------------------------------------------------------- #
def jittered(base: float, pct: float, floor: float) -> float:
    """Return `base` +/- up to `pct` percent, never below `floor` (> 0).

    Uses a triangular distribution peaked at `base`: most values land near the
    base and the extremes are rare, which looks more human than a flat spread.
    """
    base = max(base, floor)
    pct = min(max(pct, 0.0), JITTER_MAX)
    if pct == 0:
        return base
    spread = base * pct / 100.0
    return max(floor, random.triangular(base - spread, base + spread, base))


def log(msg: str, quiet: bool = False) -> None:
    if not quiet:
        print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


# --------------------------------------------------------------------------- #
# core
# --------------------------------------------------------------------------- #
class XTestKeys:
    """Linux/X11 only: press character keys through the XTest extension.

    pynput sends character keys on X11 as synthetic window events. Many apps
    ignore those, and they don't reset the system idle timer, which defeats
    the point. XTest input is treated exactly like a real keyboard.
    """

    def __init__(self):
        from Xlib import X, display
        from Xlib.ext import xtest
        self._X, self._xtest = X, xtest
        self.display = display.Display()
        if not self.display.has_extension("XTEST"):
            raise RuntimeError("XTEST extension not available")

    def has_keysym(self, name: str) -> bool:
        from Xlib import XK
        keysym = XK.string_to_keysym(name)
        return bool(keysym) and bool(self.display.keysym_to_keycode(keysym))

    def keycode(self, char: str) -> int | None:
        """Keycode for an unshifted ASCII character, or None."""
        if len(char) != 1 or not 32 < ord(char) < 127:
            return None
        keysym = ord(char)  # Latin-1 keysyms equal their code point
        kc = self.display.keysym_to_keycode(keysym)
        if kc and self.display.keycode_to_keysym(kc, 0) == keysym:
            return kc
        return None

    def send(self, keycode: int, down: bool) -> None:
        self._xtest.fake_input(self.display, self._X.KeyPress if down else self._X.KeyRelease, keycode)
        self.display.sync()


def to_pynput(name: str):
    if len(name) == 1:
        return keyboard.KeyCode.from_char(name)
    key = getattr(keyboard.Key, name, None)
    if key is None:
        raise ValueError(f"key '{name}' isn't available on this system")
    return key


class AntiAfk:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.dry = args.dry_run
        self.labels: list[str] = args.keys
        self.keys = [None] * len(self.labels) if self.dry else [to_pynput(k) for k in self.labels]
        self._cycle = itertools.cycle(range(len(self.labels)))

        self.pause_key = None if self.dry or args.pause_key is None else to_pynput(args.pause_key)
        self.quit_key = None if self.dry or args.quit_key is None else to_pynput(args.quit_key)

        self.stop = threading.Event()
        self.paused = threading.Event()
        self.lock = threading.Lock()
        self.last_user_input = time.monotonic()
        self._injecting = None       # key we are pressing ourselves right now
        self._inject_until = 0.0     # ignore matching key events until then
        self._held = None            # key currently held down (for safe release)

        self.controller = None if self.dry else keyboard.Controller()
        self.listeners: list = []
        self.presses = 0
        self.broken: set[int] = set()  # indexes of keys that failed to press

        # On Linux, send character keys through XTest (see XTestKeys), and make
        # sure F-keys exist in the layout (many Linux keymaps stop at F12).
        self.xtest = None
        self.xkeycodes: list[int | None] = [None] * len(self.labels)
        if not self.dry and sys.platform.startswith("linux"):
            try:
                self.xtest = XTestKeys()
            except Exception:
                self.xtest = None
        if self.xtest is not None:
            hotkeys = [k for k in (args.pause_key, args.quit_key) if k]
            for k in self.labels + hotkeys:
                if k[0] == "f" and k[1:].isdigit() and not self.xtest.has_keysym(k.upper()):
                    raise ValueError(f"{k.upper()} isn't in this system's keyboard layout. "
                                     f"Pick another key (e.g. {DEFAULT_KEY}) or hotkey ('none').")
            self.xkeycodes = [self.xtest.keycode(k) for k in self.labels]
        if not self.dry and sys.platform.startswith("linux") and any(len(k) == 1 for k in self.labels):
            missing = [k for k, kc in zip(self.labels, self.xkeycodes) if len(k) == 1 and kc is None]
            if missing:
                log(f"Warning: {', '.join(missing)} can't be sent as real input on this system; "
                    "apps may ignore it. Special keys such as shift or space are more reliable.",
                    args.quiet)

    # ---- input listeners -------------------------------------------------- #
    def _mark_user(self, key=None, injected: bool = False) -> None:
        if injected:  # pressed by a program (most likely us), not by the user
            return
        with self.lock:
            own = (key is not None and self._injecting is not None
                   and key == self._injecting and time.monotonic() < self._inject_until)
            if not own:
                self.last_user_input = time.monotonic()

    # pynput >= 1.8 passes `injected` because these callbacks accept it.
    def _on_key_press(self, key, injected: bool = False):
        if self.quit_key is not None and key == self.quit_key:
            log("Quit hotkey pressed.", self.args.quiet)
            self.stop.set()
            return False
        if self.pause_key is not None and key == self.pause_key:
            if self.paused.is_set():
                self.paused.clear()
                log("Resumed.", self.args.quiet)
            else:
                self.paused.set()
                log("Paused. Press the pause hotkey again to resume.", self.args.quiet)
            return None
        self._mark_user(key, injected)
        return None

    def _on_key_release(self, key, injected: bool = False):
        self._mark_user(key, injected)

    def _on_mouse(self, *_):
        self._mark_user()

    def start_listeners(self) -> None:
        if self.dry:
            return
        kb = keyboard.Listener(on_press=self._on_key_press, on_release=self._on_key_release)
        kb.daemon = True
        kb.start()
        self.listeners.append(kb)
        if self.args.idle_only:
            ms = mouse.Listener(on_move=self._on_mouse, on_click=self._on_mouse,
                                on_scroll=self._on_mouse)
            ms.daemon = True
            ms.start()
            self.listeners.append(ms)

    def stop_listeners(self) -> None:
        for listener in self.listeners:
            try:
                listener.stop()
            except Exception:
                pass

    # ---- pressing --------------------------------------------------------- #
    def press_once(self) -> None:
        usable = [i for i in range(len(self.labels)) if i not in self.broken]
        if self.args.mode == "cycle":
            idx = next(self._cycle)
            while idx in self.broken:
                idx = next(self._cycle)
        else:
            idx = random.choice(usable)
        label, key, xkc = self.labels[idx], self.keys[idx], self.xkeycodes[idx]
        hold = jittered(self.args.hold, self.args.jitter, floor=MIN_HOLD)
        if self.dry:
            self.presses += 1
            log(f"Press #{self.presses}: {label.upper()} held {hold * 1000:.0f} ms "
                "(dry run, nothing pressed)", self.args.quiet)
            return
        with self.lock:
            self._injecting = key
            self._inject_until = time.monotonic() + hold + 0.3
        try:
            if xkc is not None:
                self.xtest.send(xkc, True)
                self._held = ("x", xkc)
            else:
                self.controller.press(key)
                self._held = ("p", key)
        except Exception as exc:
            self._held = None
            self.broken.add(idx)
            log(f"Couldn't press {label.upper()} ({type(exc).__name__}: {exc}). "
                "Skipping this key from now on.", self.args.quiet)
            try:  # the old controller may be stuck after an error
                self.controller = keyboard.Controller()
            except Exception:
                pass
            if len(self.broken) == len(self.labels):
                log(f"No usable keys left, stopping. Try another key with -k (e.g. -k {DEFAULT_KEY}).",
                    self.args.quiet)
                self.stop.set()
            return
        self.presses += 1
        log(f"Press #{self.presses}: {label.upper()} held {hold * 1000:.0f} ms", self.args.quiet)
        try:
            self.stop.wait(hold)
        finally:
            self.release_held()

    def release_held(self) -> None:
        if self._held is None:
            return
        kind, obj = self._held
        self._held = None
        try:
            if kind == "x":
                self.xtest.send(obj, False)
            elif self.controller is not None:
                self.controller.release(obj)
        except Exception:
            pass

    # ---- waiting ---------------------------------------------------------- #
    def _wait(self, delay: float) -> bool:
        """Count down `delay` seconds. In idle-only mode, any real input restarts
        the countdown. Returns False if we were told to stop."""
        start = time.monotonic()
        was_paused = False
        while not self.stop.is_set():
            if self.paused.is_set():
                was_paused = True
                self.stop.wait(0.2)
                continue
            if was_paused:  # restart the countdown after resuming
                start, was_paused = time.monotonic(), False
            ref = start
            if self.args.idle_only:
                with self.lock:
                    ref = max(start, self.last_user_input)
            remaining = delay - (time.monotonic() - ref)
            if remaining <= 0:
                return True
            self.stop.wait(min(remaining, 0.2))  # always a positive timeout
        return False

    def run(self) -> None:
        a = self.args
        log(f"Keys: {', '.join(k.upper() for k in self.labels)}  |  mode: {a.mode}", a.quiet)
        low_end = max(MIN_DELAY, a.interval * (1 - a.jitter / 100))
        high_end = a.interval * (1 + a.jitter / 100)
        log(f"Delay: {a.interval:g} s +/-{a.jitter:g}% ({low_end:.1f}-{high_end:.1f} s)  |  "
            f"hold: {a.hold * 1000:.0f} ms +/-{a.jitter:g}%"
            + ("  |  only when idle" if a.idle_only else ""), a.quiet)
        hotkeys = []
        if self.pause_key is not None:
            hotkeys.append(f"{a.pause_key.upper()} = pause/resume")
        if self.quit_key is not None:
            hotkeys.append(f"{a.quit_key.upper()} = quit")
        hotkeys.append("Ctrl+C = quit")
        log("Hotkeys: " + ", ".join(hotkeys), a.quiet)

        if a.start_delay > 0:
            log(f"Starting in {a.start_delay:g} s.", a.quiet)
            if self.stop.wait(a.start_delay):
                return

        self.start_listeners()
        while not self.stop.is_set():
            delay = jittered(a.interval, a.jitter, floor=MIN_DELAY)
            log(f"Next press in {delay:.1f} s", a.quiet)
            if not self._wait(delay):
                break
            self.press_once()
            if a.count and self.presses >= a.count:
                log(f"Done: {self.presses} press(es).", a.quiet)
                break


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _arg(fn, *args, **kwargs):
    """Wrap a validator so argparse shows its message on bad input."""
    def convert(text):
        try:
            return fn(text, *args, **kwargs)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from None
    return convert


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Press a key at jittered intervals so your PC doesn't go AFK.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("-k", "--keys", nargs="+", metavar="KEY",
                   help=f"key(s) to press, e.g. space, w, f15, shift (default here: {DEFAULT_KEY})")
    p.add_argument("-i", "--interval", type=_arg(parse_number, "interval", INTERVAL_MIN, INTERVAL_MAX),
                   default=None, help=f"base delay between presses in seconds "
                   f"({INTERVAL_MIN:g}-{INTERVAL_MAX:g}, default: {INTERVAL_DEFAULT:g})")
    p.add_argument("-j", "--jitter", type=_arg(parse_number, "jitter", JITTER_MIN, JITTER_MAX),
                   default=None, help=f"random +/- percent on delay and hold "
                   f"({JITTER_MIN:g}-{JITTER_MAX:g}, default: {JITTER_DEFAULT:g})")
    p.add_argument("--hold", type=_arg(parse_number, "hold", HOLD_MIN, HOLD_MAX),
                   default=HOLD_DEFAULT, help="base time each key is held down, in seconds")
    p.add_argument("--mode", choices=["random", "cycle"], default="random",
                   help="how to pick among several keys")
    p.add_argument("--always", action="store_true",
                   help="press on schedule even while you're using the PC "
                   "(by default it only presses after you've been idle for the whole delay)")
    p.add_argument("-n", "--count", type=_arg(parse_number, "count", COUNT_MIN, COUNT_MAX, integer=True),
                   default=0, help="stop after this many presses (0 = run forever)")
    p.add_argument("--start-delay", type=_arg(parse_number, "start delay", START_MIN, START_MAX),
                   default=START_DEFAULT, help="seconds to wait before starting")
    p.add_argument("--pause-key", type=_arg(validate_hotkey), default="f8",
                   help="hotkey to pause/resume ('none' to disable)")
    p.add_argument("--quit-key", type=_arg(validate_hotkey), default="f9",
                   help="hotkey to quit ('none' to disable)")
    p.add_argument("--dry-run", action="store_true", help="show what would be pressed, press nothing")
    p.add_argument("-q", "--quiet", action="store_true", help="no log output")
    p.add_argument("--licenses", action="store_true",
                   help="show the licenses of this app and the software bundled with it")
    return p


def license_text() -> str:
    """Licenses built into the app by build.py, or this project's LICENSE."""
    here = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    for name in ("LICENSES.txt", "LICENSE"):
        if (here / name).exists():
            return (here / name).read_text(encoding="utf-8", errors="replace")
    return "anti-afk is MIT-licensed: https://github.com/Seqbins/anti-afk/blob/main/LICENSE\n"


def ask(prompt: str, default: str, validate):
    """Prompt until the answer passes `validate`. Empty input = default."""
    while True:
        try:
            text = input(f"{prompt} [{default}]: ").strip()
        except EOFError:
            text = ""
        try:
            return validate(text or default)
        except ValueError as exc:
            print(f"  ! {exc}. Try again.")


def interactive_setup(args: argparse.Namespace) -> None:
    print("Anti-AFK setup. Press Enter to keep the default in [brackets].\n")
    args.keys = ask("Key(s) to press, separated by spaces", DEFAULT_KEY,
                    lambda t: validate_keys(t.split()))
    if args.interval is None:
        args.interval = ask(f"Delay between presses, in seconds ({INTERVAL_MIN:g}-{INTERVAL_MAX:g})",
                            f"{INTERVAL_DEFAULT:g}",
                            lambda t: parse_number(t, "delay", INTERVAL_MIN, INTERVAL_MAX))
    if args.jitter is None:
        args.jitter = ask(f"Jitter, in percent ({JITTER_MIN:g}-{JITTER_MAX:g}, 0 = exact timing)",
                          f"{JITTER_DEFAULT:g}",
                          lambda t: parse_number(t, "jitter", JITTER_MIN, JITTER_MAX))
    if not args.always:
        args.always = not ask("Only press while you're idle? (y/n)", "y", _yes_no)
    print()


def _yes_no(text: str) -> bool:
    t = text.strip().lower()
    if t in ("y", "yes"):
        return True
    if t in ("n", "no"):
        return False
    raise ValueError("answer y or n")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.licenses:
        try:  # never fail on a character the console can't show
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass
        print(license_text())
        return 0

    try:
        if args.keys is None and sys.stdin.isatty():
            interactive_setup(args)
        elif args.keys is None:
            args.keys = [DEFAULT_KEY]
        else:
            args.keys = validate_keys(args.keys)
        if args.interval is None:
            args.interval = INTERVAL_DEFAULT
        if args.jitter is None:
            args.jitter = JITTER_DEFAULT
        args.idle_only = not args.always
        check_combination(args.keys, args.pause_key, args.quit_key)
    except ValueError as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 130

    risky = [k for k in args.keys if k in RISKY_KEYS]
    if risky and not args.quiet:
        print(f"Note: {', '.join(k.upper() for k in risky)} can do things when pressed on its own "
              f"(open menus, submit, close). {DEFAULT_KEY.upper()} is the safest choice.\n")

    if not args.dry_run and keyboard is None:
        print(f"Could not load pynput: {_PYNPUT_ERROR}\n"
              "Install it with:  pip install -r requirements.txt\n"
              "On Linux it needs an X11 session. On macOS, give your terminal "
              "Accessibility permission.", file=sys.stderr)
        return 1

    try:
        app = AntiAfk(args)
    except ValueError as exc:
        parser.error(str(exc))

    try:
        app.run()
    except KeyboardInterrupt:
        print()
        log("Stopped (Ctrl+C).", args.quiet)
    finally:
        app.stop.set()
        app.release_held()
        app.stop_listeners()
    return 0


def _started_by_double_click() -> bool:
    """True for the Windows .exe opened from Explorer, whose console window
    would otherwise close before you can read the last message."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False
    try:
        import ctypes
        count = ctypes.windll.kernel32.GetConsoleProcessList((ctypes.c_uint * 8)(), 8)
    except Exception:
        return False
    # A one-file PyInstaller build runs as two processes; a folder build as one.
    bundle = os.path.abspath(getattr(sys, "_MEIPASS", ""))
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    own = 1 if bundle.startswith(exe_dir) else 2
    return 0 < count <= own


def _entry() -> int:
    pause = _started_by_double_click()
    try:
        code = main()
    except SystemExit as exc:  # argparse errors and --help
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    except Exception:
        import traceback
        traceback.print_exc()
        code = 1
    if pause:
        try:
            input("\nPress Enter to close this window...")
        except (EOFError, KeyboardInterrupt):
            pass
    return code


if __name__ == "__main__":
    sys.exit(_entry())
