"""Updates you can undo (1.10): the program files an update replaced, kept so Help > Go Back can put them back.

On 12/6 the shop needed a hand-made copy of the whole flash drive to get back to the version that worked. Now Setup
does it: before an update replaces anything, it copies the program files to a "Previous version" folder (installed:
next to the install folder; portable: inside TimeBooks Portable).

Rules:
- Only the program is kept (TimeBooks.exe and its _internal folder), never a workbook, setting, PIN or receipt.
  Only one previous version is kept: the next update replaces it.
- It's skipped when it would leave the drive short of room (diskspace.LOW_FLOOR after the copy); the update still
  goes ahead, and Go Back isn't offered.
- Going back runs from a copy of TimeBooks in the temporary folder (a program can't replace its own files while it
  runs): it waits for TimeBooks to close, moves the current program aside, moves the previous one in (undoing that
  if anything fails), removes what was moved aside and starts TimeBooks again. Only ever the app's own folder and
  its own Previous version folder, never a folder named on the command line that isn't one.
- A workbook saved by the newer version can be opened by the older one but not saved (schema version); the window
  says so and offers the "before update" backup of the workbook.
- Never adds a Windows Defender exclusion, here or anywhere: the owner adds exclusions by hand.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

APP_EXE = "TimeBooks.exe"
PROGRAM_ITEMS = (APP_EXE, "_internal")
PORTABLE_NAME = "Previous version"
INSTALLED_SUFFIX = " Previous version"   # %LOCALAPPDATA%\Programs\TimeBooks Previous version
VERSION_FILE = "version.txt"
GO_BACK_FLAG = "--go-back"
HELPER_PREFIX = "TimeBooks-goback-"
_ASIDE = ".goback-old"


def previous_dir(app_folder: str | Path, portable: bool) -> Path:
    folder = Path(app_folder)
    return folder / PORTABLE_NAME if portable else folder.parent / (folder.name + INSTALLED_SUFFIX)


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def program_size(app_folder: Path) -> int:
    return sum(_size(app_folder / n) for n in PROGRAM_ITEMS if (app_folder / n).exists())


def keep_previous(app_folder: str | Path, portable: bool, version: str = "",
                  free: int | None = None) -> Path | None:
    """Copy the program in `app_folder` to its Previous version folder, replacing the one kept before. None (and
    nothing changed) when there's no program there or not enough room. `free` is for tests."""
    from . import diskspace
    folder = Path(app_folder)
    if not (folder / APP_EXE).is_file():
        return None
    dest = previous_dir(folder, portable)
    need = program_size(folder)
    have = diskspace.free_bytes(folder) if free is None else free
    old = _size(dest) if dest.exists() else 0   # the copy kept before is removed first, so its room counts
    if have is None or have + old - need < diskspace.LOW_FLOOR:
        return None
    if dest.exists():
        shutil.rmtree(dest)
    try:
        dest.mkdir(parents=True)
        (dest / VERSION_FILE).write_text(version or "", encoding="utf-8")
        for name in reversed(PROGRAM_ITEMS):   # the exe last: `available` goes by it, so half a copy never counts
            src = folder / name
            if src.is_dir():
                shutil.copytree(src, dest / name)
            elif src.is_file():
                shutil.copy2(src, dest / name)
    except OSError:   # e.g. the drive filled up or was pulled out: half a program is nothing to go back to
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return dest


def available(app_folder: str | Path, portable: bool) -> str | None:
    """The version that can be gone back to ("" if it wasn't recorded), or None when there's none."""
    dest = previous_dir(app_folder, portable)
    if not (dest / APP_EXE).is_file():
        return None
    try:
        return (dest / VERSION_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def restore(app_folder: str | Path, portable: bool) -> None:
    """Put the previous version back in `app_folder` (TimeBooks must be closed). The kept copy is moved, not
    copied, so no room is needed; afterwards there's no previous version until the next update. Raises OSError,
    with the program as it was, when it can't be done."""
    folder = Path(app_folder)
    dest = previous_dir(folder, portable)
    if not (dest / APP_EXE).is_file():
        raise OSError("There's no previous version to go back to.")
    aside: list[tuple[Path, Path]] = []
    moved_in: list[Path] = []
    try:
        for name in PROGRAM_ITEMS:
            cur = folder / name
            if cur.exists():
                tmp = folder / (name + _ASIDE)
                if tmp.exists():
                    shutil.rmtree(tmp) if tmp.is_dir() else tmp.unlink()
                cur.rename(tmp)
                aside.append((tmp, cur))
        for name in PROGRAM_ITEMS:
            if (dest / name).exists():
                shutil.move(str(dest / name), str(folder / name))
                moved_in.append(folder / name)
    except OSError:
        for p in moved_in:   # undo: the previous version goes back where it was kept, the current one returns
            try:
                shutil.move(str(p), str(dest / p.name))
            except OSError:
                pass
        for tmp, cur in aside:
            try:
                tmp.rename(cur)
            except OSError:
                pass
        raise
    for tmp, _cur in aside:
        shutil.rmtree(tmp, ignore_errors=True) if tmp.is_dir() else tmp.unlink(missing_ok=True)
    shutil.rmtree(dest, ignore_errors=True)


def stage_helper(app_folder: str | Path, temp: str | Path | None = None) -> Path:
    """A copy of the running program in the temporary folder, to do the going back once TimeBooks has closed. Old
    copies are cleared first. Its TimeBooks.exe."""
    folder = Path(app_folder)
    base = Path(temp or tempfile.gettempdir())
    clear_helpers(base)
    helper = Path(tempfile.mkdtemp(prefix=HELPER_PREFIX, dir=base))
    for name in PROGRAM_ITEMS:
        src = folder / name
        if src.is_dir():
            shutil.copytree(src, helper / name)
        elif src.is_file():
            shutil.copy2(src, helper / name)
    return helper / APP_EXE


def clear_helpers(temp: str | Path | None = None) -> None:
    base = Path(temp or tempfile.gettempdir())
    for old in base.glob(f"{HELPER_PREFIX}*"):
        shutil.rmtree(old, ignore_errors=True)


def check_target(target: str | Path) -> str | None:
    """Why the go-back helper refuses `target` (None: fine). It only acts on a TimeBooks program folder that has a
    Previous version beside it (installed) or inside it (portable)."""
    from . import paths
    t = Path(target)
    if not t.is_absolute() or not (t / APP_EXE).is_file():
        return "That isn't a TimeBooks program folder."
    if available(t, paths.is_portable(t)) is None:
        return "There's no previous version to go back to."
    return None


def go_back_main(args: list[str]) -> int:
    """`TimeBooks.exe --go-back <program folder> [--wait-pid N]`, run from the temporary copy: wait for TimeBooks to
    close, put the previous version back, start it. 0 = done, 1 = it failed (the program is as it was), 2 = refused."""
    from . import paths
    if not args:
        return 2
    target = Path(args[0])
    why = check_target(target)
    if why is not None:
        say(why)
        return 2
    pid = args[args.index("--wait-pid") + 1] if "--wait-pid" in args[:-1] else ""
    if pid.isdigit():
        if not wait_for_exit(int(pid)):
            say("TimeBooks didn't close, so nothing was changed. Close it and choose Go Back again.")
            return 1
    try:
        restore(target, paths.is_portable(target))
    except OSError as exc:
        say(f"TimeBooks couldn't go back to the previous version:\n{exc}\n\nNothing was changed. Close any "
             "window that has TimeBooks files open and try again, or reinstall from the GitHub release.")
        return 1
    try:
        import subprocess
        subprocess.Popen([str(target / APP_EXE)], cwd=str(target), env=own_env())
    except OSError:
        pass
    return 0


def own_env() -> dict[str, str]:
    """The environment for starting another TimeBooks program: PYINSTALLER_RESET_ENVIRONMENT makes it run as its own
    program, not as a child of this one, whose files are moved or deleted when it closes."""
    return {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def say(text: str, title: str = "TimeBooks", error: bool = True) -> None:
    """A message box from a helper with no window of its own (Go Back, and Setup finishing an uninstall)."""
    if sys.platform == "win32":
        import ctypes
        user32 = ctypes.WinDLL("user32")
        user32.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        user32.MessageBoxW.restype = ctypes.c_int
        user32.MessageBoxW(None, text, title, 0x10 if error else 0x40)
    else:
        print(text, file=sys.stderr)


def wait_for_exit(pid: int, timeout_s: float = 120) -> bool:
    """Wait for process `pid` to end (True), or give up after timeout_s (False)."""
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes as w
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes, k32.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    k32.WaitForSingleObject.argtypes, k32.WaitForSingleObject.restype = [w.HANDLE, w.DWORD], w.DWORD
    k32.CloseHandle.argtypes, k32.CloseHandle.restype = [w.HANDLE], w.BOOL
    handle = k32.OpenProcess(0x00100000, False, pid)   # SYNCHRONIZE
    if not handle:
        return True   # already gone
    try:
        return k32.WaitForSingleObject(handle, int(timeout_s * 1000)) == 0
    finally:
        k32.CloseHandle(handle)


def remove_previous(app_folder: str | Path, portable: bool) -> None:
    """Uninstall: the kept copy goes too."""
    dest = previous_dir(app_folder, portable)
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
