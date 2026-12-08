"""Where TimeBooks keeps its settings and workbooks.

Installed mode: settings (PIN, recent files, backup choices, log) in %APPDATA%\\TimeBooks; workbooks in
Documents\\TimeBooks (created automatically; the real Documents folder, even when it is redirected to OneDrive).
Portable mode (a `portable.txt` file next to TimeBooks.exe, e.g. on a USB drive): everything stays on that drive,
in the `Data` folder beside the program, and nothing is written to the computer. Paths on the program's own drive
are remembered relative to the program folder so the copy still works when the drive letter changes.

The app used to be called TimeCard Pro. Its settings folder (%APPDATA%\\TimeCardPro: PIN, recent files, the last
workbook) is copied to the new one the first time it's needed, and folders the owner already has
(Documents\\TimeCard Pro, "TimeCard Pro Output", "TimeCard Pro Backups") keep being used: nothing is moved.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import sys
from pathlib import Path

PORTABLE_MARKER = "portable.txt"
PORTABLE_FOLDER = "TimeBooks Portable"
WORKBOOK_FOLDER = "TimeBooks"   # inside Documents
SETTINGS_FOLDER = "TimeBooks"   # inside %APPDATA%
SETTINGS_ENV = "TIMEBOOKS_SETTINGS_DIR"
# Names from when the app was TimeCard Pro, still honoured so nothing the owner already has goes missing.
OLD_WORKBOOK_FOLDER = "TimeCard Pro"
OLD_SETTINGS_FOLDER = "TimeCardPro"
_REL_PREFIX = "portable:"
_migrated = False


_app_dir: Path | None = None


def app_dir() -> Path:
    """Folder holding TimeBooks.exe (frozen) or the project root (running from source). Worked out once: it never
    changes while TimeBooks runs. Only the folder is resolved, never the exe file itself: on 12/7 an autosave failed
    with "[Errno 22] Invalid argument: '...\\TimeBooks.exe'" while Windows Defender held that file (1.10)."""
    global _app_dir
    if _app_dir is None:
        if getattr(sys, "frozen", False):
            folder = Path(sys.executable).parent
            try:
                _app_dir = folder.resolve()
            except OSError:
                _app_dir = folder.absolute()
        else:
            _app_dir = Path(__file__).resolve().parent.parent
    return _app_dir


def is_portable(base: Path | None = None) -> bool:
    return ((base or app_dir()) / PORTABLE_MARKER).is_file()


def portable_data_dir(base: Path | None = None) -> Path:
    return (base or app_dir()) / "Data"


def settings_dir() -> Path:
    override = os.environ.get(SETTINGS_ENV)
    if override:
        return Path(override)
    if is_portable():
        return portable_data_dir() / "Settings"
    return installed_settings_dir()


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home())


def installed_settings_dir(migrate: bool = True) -> Path:
    """%APPDATA%\\TimeBooks. With `migrate`, first copies %APPDATA%\\TimeCardPro into it if this computer still
    has only that (once per run). Setup passes migrate=False until the owner actually installs."""
    global _migrated
    new = _appdata() / SETTINGS_FOLDER
    if migrate and not _migrated:
        _migrated = True
        migrate_settings(_appdata() / OLD_SETTINGS_FOLDER, new)
    return new


def receipt_inbox_dir() -> Path:
    """Where the "Receipts (TimeBooks)" printer saves each receipt for TimeBooks to read (1.8): the drive's
    Data\\Invoices when portable, else Invoices beside the settings (%APPDATA%\\TimeBooks\\Invoices)."""
    override = os.environ.get(SETTINGS_ENV)
    if override:
        return Path(override) / "Invoices"
    if is_portable():
        return portable_data_dir() / "Invoices"
    return installed_settings_dir() / "Invoices"


def current_settings_dir() -> Path:
    """Where this computer's installed settings are right now, without copying anything: %APPDATA%\\TimeBooks, or the
    TimeCard Pro folder while only that one has a PIN (Setup reads it to keep the PIN and find the workbook)."""
    new, old = _appdata() / SETTINGS_FOLDER, _appdata() / OLD_SETTINGS_FOLDER
    return old if not (new / "pin.json").exists() and (old / "pin.json").exists() else new


def migrate_settings(old: Path, new: Path) -> bool:
    """Copy the TimeCard Pro settings folder (PIN, recent files, backup choices, log) into the TimeBooks one until it
    has a PIN. Never replaces a file already there, and the old folder is left as it was. The copy goes to a temporary
    folder first and pin.json is moved in last, so an interrupted copy is simply finished next time. True if copied."""
    if not (old / "pin.json").exists() or (new / "pin.json").exists():
        return False
    log = logging.getLogger("timecard")
    tmp = new.with_name(new.name + ".copying")
    try:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(old, tmp)
        new.mkdir(parents=True, exist_ok=True)
        for f in sorted(tmp.iterdir(), key=lambda f: f.name == "pin.json"):   # pin.json last
            if not (new / f.name).exists():
                os.replace(f, new / f.name)
        shutil.rmtree(tmp, ignore_errors=True)
    except OSError as exc:
        log.warning("Could not copy settings from %s to %s: %s", old, new, exc)
        return False
    log.info("Copied settings from %s to %s (renamed to TimeBooks)", old, new)
    return True


def kept_folder(parent: Path, name: str, old_name: str) -> Path:
    """parent/name, unless only the folder with the old (TimeCard Pro) name exists there: then keep using that one."""
    new, old = parent / name, parent / old_name
    return old if old.is_dir() and not new.exists() else new


FOLDERID_DOCUMENTS = "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"
FOLDERID_DOWNLOADS = "{374DE290-123F-4565-9164-39C4925E467B}"


def windows_known_folder(folder_id: str) -> Path | None:
    """One of the user's folders from Windows by its FOLDERID (it may be redirected, e.g. to OneDrive), or None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        u = uuid.UUID(folder_id)
        guid = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) != 0:
            return None
        try:
            return Path(out.value) if out.value else None
        finally:
            ctypes.windll.ole32.CoTaskMemFree(out)
    except (OSError, AttributeError, ValueError):
        return None


def windows_documents() -> Path | None:
    """The user's real Documents folder from Windows, or None."""
    return windows_known_folder(FOLDERID_DOCUMENTS)


def downloads_dir() -> Path:
    """The user's Downloads folder (where Edge saves a PDF by default)."""
    return windows_known_folder(FOLDERID_DOWNLOADS) or Path.home() / "Downloads"


def default_workbook_dir(base: Path | None = None, portable: bool | None = None) -> Path:
    """The drive's Data\\Workbooks for a portable copy, else Documents\\TimeBooks, or the Documents\\TimeCard Pro
    folder the owner already has (not created here).
    `base` is the program folder (default: this program's); `portable` overrides detecting it from the marker."""
    if is_portable(base) if portable is None else portable:
        return portable_data_dir(base) / "Workbooks"
    return kept_folder(windows_documents() or Path.home() / "Documents", WORKBOOK_FOLDER, OLD_WORKBOOK_FOLDER)


def documents_dir(base: Path | None = None) -> Path:
    """Default folder for workbooks (see default_workbook_dir), created if missing."""
    d = default_workbook_dir(base)
    try:
        d.mkdir(parents=True, exist_ok=True)
        return d
    except OSError:
        return d.parent if d.parent.is_dir() else Path.home()


def workbook_filename(company_name: str, year: int) -> str:
    """'<Company> Timecards <year>.xlsx' with characters Windows can't use in file names replaced."""
    name = re.sub(r'[<>:"/\\|?*]+', "-", f"{company_name.strip()} Timecards {year}").strip(" .")
    return f"{name or 'Timecards'}.xlsx"


def _same_drive(a: Path, b: Path) -> bool:
    return os.path.splitdrive(str(a))[0].lower() == os.path.splitdrive(str(b))[0].lower()


def store_path(path: str | Path, base: Path | None = None) -> str:
    """Path text to save in settings: relative to the program folder (`base`, default this program's) when
    portable and on the same drive."""
    if not path:
        return ""
    p = Path(path)
    base = base or app_dir()
    if is_portable(base) and p.is_absolute() and _same_drive(p, base):
        return _REL_PREFIX + os.path.relpath(p, base)
    return str(p)


def resolve_path(text: str, base: Path | None = None) -> str:
    """Inverse of store_path."""
    if text and text.startswith(_REL_PREFIX):
        return str(((base or app_dir()) / text[len(_REL_PREFIX):]).resolve())
    return text or ""
