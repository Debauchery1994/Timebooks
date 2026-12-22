"""Free space on the drive the workbook is on (1.10): warn before a flash drive fills up.

On 12/6 the shop's 124 MB flash drive had about 1.8 MB free. Each save writes the workbook again (and a backup copy
of about 160 KB), so saves would soon have failed with nothing on screen to say why.

Rules:
- "Low" is under LOW_FLOOR (50 MB) or under LOW_SAVES saves' worth (the workbook's size x 20), whichever is larger:
  a Reminder on Home and a red line in the status bar.
- "Critical" is under CRITICAL_SAVES (5) saves' worth: TimeBooks says so before a save. A save that runs out of room
  still never leaves a half-written workbook (storage saves to a temporary file and only then replaces it).
- A portable copy names its drive ("The drive D: ..."); an installed copy names the workbook's folder.
- Old copies TimeBooks made next to the workbook (its "TimeBooks Backups" folder) can be cleared when space is short,
  keeping the newest KEEP_NEWEST, and only when the owner says yes.
- Nothing here changes anything by itself; the window asks first.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

MB = 1024 * 1024
LOW_FLOOR = 50 * MB
LOW_SAVES = 20
CRITICAL_SAVES = 5
KEEP_NEWEST = 3
OK, LOW, CRITICAL, UNKNOWN = "ok", "low", "critical", "unknown"


@dataclass(frozen=True)
class Space:
    level: str              # OK / LOW / CRITICAL / UNKNOWN
    free: int               # bytes free (0 when unknown)
    saves_left: int         # about how many saves of this workbook fit (0 when unknown)
    where: str              # "the drive D:" or "the folder C:\...\Workbooks"


def free_bytes(path: str | Path) -> int | None:
    """Bytes free on the drive holding `path` (or its nearest folder that exists); None when Windows can't say."""
    p = Path(path)
    while not p.exists():
        if p.parent == p:
            return None
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def level(free: int, workbook_size: int) -> str:
    size = max(workbook_size, 1)
    if free < size * CRITICAL_SAVES:
        return CRITICAL
    if free < max(LOW_FLOOR, size * LOW_SAVES):
        return LOW
    return OK


def place(path: str | Path, portable: bool) -> str:
    """How the warning names where the workbook is: its drive for a portable copy, its folder for an installed one."""
    p = Path(path)
    if portable:
        drive = os.path.splitdrive(str(p))[0] or str(p.anchor or p)
        return f"the drive {drive}"
    return f"the folder {p.parent if p.suffix else p}"


def check(workbook: str | Path, portable: bool, free: int | None = None) -> Space:
    """The space for saving `workbook` (free may be given, for tests)."""
    wb = Path(workbook)
    where = place(wb, portable)
    free = free_bytes(wb) if free is None else free
    if free is None:
        return Space(UNKNOWN, 0, 0, where)
    try:
        size = wb.stat().st_size
    except OSError:
        size = 200 * 1024   # not saved yet: a small workbook
    size = max(size, 1)
    return Space(level(free, size), free, free // size, where)


def fmt_size(n: int) -> str:
    if n >= 1024 * MB:
        return f"{n / (1024 * MB):.1f} GB"
    if n >= MB:
        return f"{n / MB:.1f} MB"
    return f"{max(n, 0) // 1024} KB"


def warning(space: Space, portable: bool, what: str = "the workbook") -> str:
    """The plain words for a low or critical space ("" when there's room or it can't be told)."""
    if space.level not in (LOW, CRITICAL):
        return ""
    head = f"{space.where[0].upper()}{space.where[1:]} is almost full ({fmt_size(space.free)} free)"
    if portable:
        return f"{head}. Move TimeBooks Portable to a larger drive soon."
    return f"{head}. Make room on that drive soon, or {what} may stop saving."


def before_save(space: Space) -> str:
    """The question before a save when it's critical ("" when it isn't)."""
    if space.level != CRITICAL:
        return ""
    return (f"{space.where[0].upper()}{space.where[1:]} has only {fmt_size(space.free)} free, room for about "
            f"{space.saves_left} more save{'s' if space.saves_left != 1 else ''}. If it runs out the workbook isn't "
            "damaged, but the save fails.\n\nMake room soon (Settings > Backups can clear old copies). Save now?")


def old_copies(workbook: str | Path, keep: int = KEEP_NEWEST, backup_dir: str | Path = "") -> list[Path]:
    """The copies TimeBooks keeps next to the workbook (its "TimeBooks Backups" folder there) beyond the newest
    `keep`, oldest first: what can be cleared when space is short. None when `backup_dir`, the owner's backup folder,
    is that same place: those are the backups themselves."""
    from . import backup
    if backup_dir:
        try:
            if backup.backup_folder(backup_dir, workbook).resolve() == \
                    backup.backup_folder(Path(workbook).parent, workbook).resolve():
                return []
        except OSError:   # can't tell: never remove what may be the only backups
            return []
    copies = backup.list_backups(Path(workbook).parent, workbook)   # newest first
    return list(reversed(copies[keep:]))


def size_of(files: list[Path]) -> int:
    total = 0
    for f in files:
        try:
            total += f.stat().st_size
        except OSError:
            pass
    return total


def remove(files: list[Path]) -> int:
    """Remove the files the owner agreed to clear; how many went. One that can't be removed is left."""
    gone = 0
    for f in files:
        try:
            f.unlink()
            gone += 1
        except OSError:
            pass
    return gone
