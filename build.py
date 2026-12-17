#!/usr/bin/env python3
"""Build a standalone anti-afk app with PyInstaller.

    pip install -r requirements.txt pyinstaller
    python build.py                 # -> dist/anti-afk/  (anti-afk.exe on Windows)
    python build.py --zip v1.0.0    # also -> dist/anti-afk-v1.0.0-windows-x64.zip (+ .sha256)

Build on the OS you're building for: PyInstaller can't make a Windows .exe
on Linux or macOS. The GitHub Actions release workflow does this for you.

It builds a folder (--onedir) rather than a single file. That tends to set off
fewer antivirus false positives, starts faster, and keeps pynput (LGPL-3.0) as
separate, replaceable files. License texts of everything bundled are copied
into the folder's `licenses` directory.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "anti-afk"
DIST = ROOT / "dist"
WORK = ROOT / "build"

# pynput picks its OS backend at runtime, so PyInstaller can't see it.
BACKEND = {"win32": "_win32", "darwin": "_darwin"}.get(sys.platform, "_xorg")
OS_NAME = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
ARCH = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(
    platform.machine().lower(), platform.machine().lower())

LICENSE_FILE = re.compile(r"(LICEN[CS]E|COPYING|NOTICE)", re.IGNORECASE)


def runtime_packages(root: str = "pynput") -> list[str]:
    """`root` and everything it needs on this platform (installed packages only)."""
    from packaging.requirements import Requirement  # installed with PyInstaller

    seen: list[str] = []
    todo = [root]
    while todo:
        name = todo.pop()
        if name.lower() in (s.lower() for s in seen):
            continue
        try:
            requires = md.requires(name) or []
        except md.PackageNotFoundError:
            continue
        seen.append(name)
        for line in requires:
            req = Requirement(line)
            if req.marker is None or req.marker.evaluate({"extra": ""}):
                todo.append(req.name)
    return seen


def copy_licenses(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "LICENSE", dest / "anti-afk-LICENSE.txt")

    version = platform.python_version()
    python_license = next((p for p in (Path(sys.base_prefix) / "LICENSE.txt",
                                       Path(sys.base_prefix) / "LICENSE") if p.exists()), None)
    if python_license:
        shutil.copy(python_license, dest / "python-LICENSE.txt")
        print(f"  license: Python {version} (from {python_license})")
    else:
        (dest / "python-LICENSE.txt").write_text(
            f"Python {version}\n{sys.copyright}\n\n"
            "Licensed under the PSF License Agreement: "
            "https://docs.python.org/3/license.html\n")
        print(f"  license: Python {version} (notice only, LICENSE.txt not found)")

    for pkg in runtime_packages():
        dist = md.distribution(pkg)
        files = [f for f in (dist.files or []) if LICENSE_FILE.search(f.name)]
        if files:
            for f in files:
                shutil.copy(f.locate(), dest / f"{pkg}-{f.name}")
        else:
            lic = dist.metadata.get("License") or "see the project's page on PyPI"
            (dest / f"{pkg}-LICENSE.txt").write_text(f"{pkg} {dist.version}: {lic}\n")
        print(f"  license: {pkg} {dist.version}")


def make_zip(folder: Path, version: str) -> None:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", version).strip("-") or "dev"
    base = DIST / f"{NAME}-{safe}-{OS_NAME}-{ARCH}"
    archive = Path(shutil.make_archive(str(base), "zip", root_dir=folder.parent, base_dir=folder.name))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n")
    print(f"Wrote {archive.name}\nSHA-256 {digest}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--zip", metavar="VERSION", help="also zip the build, e.g. --zip v1.0.0")
    args = parser.parse_args()

    for d in (DIST / NAME, WORK):
        shutil.rmtree(d, ignore_errors=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--console",
        "--name", NAME,
        "--hidden-import", f"pynput.keyboard.{BACKEND}",
        "--hidden-import", f"pynput.mouse.{BACKEND}",
        "--distpath", str(DIST), "--workpath", str(WORK), "--specpath", str(WORK),
        str(ROOT / "anti_afk.py"),
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    folder = DIST / NAME
    shutil.copy(ROOT / "README.md", folder / "README.md")
    print("Collecting licenses:")
    copy_licenses(folder / "licenses")
    print(f"Built {folder}")

    if args.zip:
        make_zip(folder, args.zip)
    return 0


if __name__ == "__main__":
    sys.exit(main())
