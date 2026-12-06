"""Build TimeBooks: the app (one-folder) and a single-file Setup.exe installer.

Run from the timecard/ directory:  ..\\.venv\\Scripts\\python packaging\\build.py
Output: dist\\TimeBooks-Setup.exe
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "packaging"
BUILD = ROOT / "build"
DIST = ROOT / "dist"


def pyinstaller(*args: str) -> None:
    # --noupx: a packed EXE is one of the things virus scanners flag, so never use UPX even if it's on PATH.
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--noupx",
                    "--workpath", str(BUILD), "--specpath", str(BUILD), *args], check=True, cwd=ROOT)


def version_file(name: str, description: str, original: str) -> Path:
    """A Windows version resource (Properties > Details) for one EXE, from timecard.__version__. An EXE without
    one looks like a throwaway program to Defender and SmartScreen."""
    sys.path.insert(0, str(ROOT))
    from timecard import __version__
    parts = [int(n) for n in __version__.split(".")][:4]
    nums = tuple(parts + [0] * (4 - len(parts)))
    strings = {
        "CompanyName": "TimeBooks",
        "FileDescription": description,
        "FileVersion": __version__,
        "InternalName": name,
        "LegalCopyright": f"Copyright (C) {date.today().year} TimeBooks",
        "OriginalFilename": original,
        "ProductName": "TimeBooks",
        "ProductVersion": __version__,
    }
    entries = ",\n          ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    path = BUILD / f"version-{name}.txt"
    BUILD.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
          {entries}])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")
    return path


def main() -> None:
    shutil.rmtree(DIST, ignore_errors=True)
    icon = str(PKG / "timecard.ico")

    pyinstaller("--name", "TimeBooks", "--windowed", "--onedir", "--icon", icon,
                "--version-file", str(version_file("TimeBooks", "TimeBooks", "TimeBooks.exe")),
                "--add-data", f"{icon};.", "--paths", str(ROOT),
                "--distpath", str(DIST / "app"), str(PKG / "run_timecard.py"))

    payload = BUILD / "payload.zip"
    app_dir = DIST / "app" / "TimeBooks"
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as z:
        for f in app_dir.rglob("*"):
            z.write(f, f.relative_to(app_dir))

    pyinstaller("--name", "TimeBooks-Setup", "--windowed", "--onefile", "--icon", icon,
                "--version-file", str(version_file("TimeBooks-Setup", "TimeBooks Setup",
                                                   "TimeBooks-Setup.exe")),
                "--add-data", f"{payload};.", "--add-data", f"{icon};.", "--paths", str(ROOT),
                "--distpath", str(DIST), str(PKG / "installer.py"))
    print("Built", DIST / "TimeBooks-Setup.exe")


if __name__ == "__main__":
    main()
