#!/usr/bin/env python3
"""Build a standalone anti-afk app with PyInstaller.

    pip install -r requirements.txt pyinstaller
    python build.py                     # -> dist/anti-afk.exe (one file)
    python build.py --release v1.0.0    # also -> dist/release/anti-afk-v1.0.0-windows-x64.exe,
                                        #         its .sha256 and LICENSES.txt
    python build.py --onedir            # a folder build instead of one file

Build on the OS you're building for: PyInstaller can't make a Windows .exe
on Linux or macOS. The GitHub Actions Build workflow does this for you.

The license texts of anti-afk and everything bundled with it (Python, pynput,
six, ...) are built into the app (`anti-afk --licenses` prints them) and
written to LICENSES.txt next to the release files. On Windows the .exe also
gets version details (Properties -> Details).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "anti-afk"
AUTHOR = "Seqbins"
DIST = ROOT / "dist"
WORK = ROOT / "build"

# pynput picks its OS backend at runtime, so PyInstaller can't see it.
BACKEND = {"win32": "_win32", "darwin": "_darwin"}.get(sys.platform, "_xorg")
OS_NAME = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
ARCH = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(
    platform.machine().lower(), platform.machine().lower())
EXE = ".exe" if sys.platform == "win32" else ""

LICENSE_FILE = re.compile(r"(LICEN[CS]E|COPYING|NOTICE)", re.IGNORECASE)


# --------------------------------------------------------------------------- #
# licenses
# --------------------------------------------------------------------------- #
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


def license_text() -> str:
    """One text with the license of anti-afk and of everything bundled with it."""
    rule = "=" * 78
    parts = [f"{NAME}\n{(ROOT / 'LICENSE').read_text()}"]

    version = platform.python_version()
    python_license = next((p for p in (Path(sys.base_prefix) / "LICENSE.txt",
                                       Path(sys.base_prefix) / "LICENSE") if p.exists()), None)
    if python_license:
        parts.append(f"Python {version}\n\n{python_license.read_text(errors='replace')}")
        print(f"  license: Python {version} (from {python_license})")
    else:
        parts.append(f"Python {version}\n{sys.copyright}\n\nLicensed under the PSF License "
                     "Agreement: https://docs.python.org/3/license.html\n")
        print(f"  license: Python {version} (notice only, LICENSE.txt not found)")

    for pkg in runtime_packages():
        dist = md.distribution(pkg)
        files = [f for f in (dist.files or []) if LICENSE_FILE.search(f.name)]
        body = "\n\n".join(Path(f.locate()).read_text(errors="replace") for f in files)
        if not body:
            body = f"License: {dist.metadata.get('License') or 'see the project page on PyPI'}\n"
        parts.append(f"{pkg} {dist.version}\n\n{body}")
        print(f"  license: {pkg} {dist.version}")

    intro = (f"{NAME} is MIT-licensed. This app also bundles the software below,\n"
             "each under its own license. pynput is LGPL-3.0: to use a modified\n"
             "pynput, rebuild the app from source with build.py.\n")
    return intro + "".join(f"\n{rule}\n{p.rstrip()}\n" for p in parts)


# --------------------------------------------------------------------------- #
# Windows version details
# --------------------------------------------------------------------------- #
def version_tuple(version: str | None) -> tuple[int, int, int, int]:
    nums = [int(n) for n in re.findall(r"\d+", version or "")][:4]
    return tuple(nums + [0] * (4 - len(nums)))  # type: ignore[return-value]


def write_version_file(path: Path, version: str | None) -> None:
    v = version_tuple(version)
    text = ".".join(map(str, v[:3]))
    path.write_text(f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '{AUTHOR}'),
      StringStruct('FileDescription', 'anti-afk: keeps your PC from going idle'),
      StringStruct('FileVersion', '{text}'),
      StringStruct('InternalName', '{NAME}'),
      StringStruct('LegalCopyright', 'Copyright (c) 2026 {AUTHOR}. MIT License.'),
      StringStruct('OriginalFilename', '{NAME}.exe'),
      StringStruct('ProductName', '{NAME}'),
      StringStruct('ProductVersion', '{text}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")


# --------------------------------------------------------------------------- #
# release files
# --------------------------------------------------------------------------- #
def write_checksum(file: Path) -> None:
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    file.with_name(file.name + ".sha256").write_text(f"{digest}  {file.name}\n")
    print(f"Wrote {file.relative_to(ROOT)}\nSHA-256 {digest}")


def make_release(built: Path, version: str, licenses: Path) -> None:
    out = DIST / "release"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", version).strip("-") or "dev"
    base = f"{NAME}-{safe}-{OS_NAME}-{ARCH}"
    if built.is_dir():
        artifact = Path(shutil.make_archive(str(out / base), "zip",
                                            root_dir=built.parent, base_dir=built.name))
    else:
        artifact = out / f"{base}{EXE}"
        shutil.copy2(built, artifact)
    write_checksum(artifact)
    shutil.copy(licenses, out / "LICENSES.txt")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--release", metavar="VERSION",
                        help="also make named release files in dist/release, e.g. --release v1.0.0")
    parser.add_argument("--onedir", action="store_true", help="build a folder instead of one file")
    args = parser.parse_args()

    for d in (DIST / NAME, DIST / f"{NAME}{EXE}", DIST / "release", WORK):
        if d.is_dir():
            shutil.rmtree(d)
        elif d.exists():
            d.unlink()
    WORK.mkdir(parents=True)

    print("Collecting licenses:")
    licenses = WORK / "LICENSES.txt"
    licenses.write_text(license_text(), encoding="utf-8")

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--console",
        "--onedir" if args.onedir else "--onefile",
        "--name", NAME,
        "--hidden-import", f"pynput.keyboard.{BACKEND}",
        "--hidden-import", f"pynput.mouse.{BACKEND}",
        "--add-data", f"{licenses}{os.pathsep}.",
        "--distpath", str(DIST), "--workpath", str(WORK), "--specpath", str(WORK),
    ]
    if sys.platform == "win32":
        version_file = WORK / "version_info.txt"
        write_version_file(version_file, args.release)
        cmd += ["--version-file", str(version_file)]
    cmd.append(str(ROOT / "anti_afk.py"))
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    built = DIST / NAME if args.onedir else DIST / f"{NAME}{EXE}"
    if args.onedir:
        shutil.copy(ROOT / "README.md", built / "README.md")
        shutil.copy(licenses, built / "LICENSES.txt")
    print(f"Built {built.relative_to(ROOT)}")

    if args.release:
        make_release(built, args.release, licenses)
    return 0


if __name__ == "__main__":
    sys.exit(main())
