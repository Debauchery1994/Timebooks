"""Receipts printed to the TimeBooks printer (1.8): the files in the receipt inbox and what happens to each.

The "Receipts (TimeBooks)" printer (set up once per PC, see receipt_printer.py) is Windows' own Microsoft Print to
PDF, saving to a fixed file instead of asking where. So each receipt printed to it lands as `incoming.pdf` in the
inbox folder (paths.receipt_inbox_dir), and TimeBooks:

  1. takes it: renames it "waiting <stamp>.pdf", so the next receipt can't overwrite it
  2. prints it on the real receipt printer, then renames it "printed <stamp>.pdf"
  3. asks "Save this sale?", filled in from it, and deletes it once the pop-up is closed

Rules:
  * `incoming.pdf` is taken only once it has stopped growing and Windows has let go of it (the rename succeeds)
  * the state is in the file's name, so a receipt left over when TimeBooks closed carries on where it stopped the
    next time it opens: a "waiting" one is printed (it never reached paper), a "printed" one is only asked about
  * a receipt is printed once: it becomes "printed" only after the printer took it
  * "kept <stamp>.pdf" is a receipt that couldn't be saved (the wrong year's workbook was open): left for the owner,
    never picked up again
  * oldest first: the stamp sorts by time
  * every step is logged with the file's name in quotes (1.10): captured "waiting <stamp>.pdf" (size), sent to the
    receipt printer (job), pop-up shown, filled from (file, text or OCR), saved as sale / skipped / closed without
    saving, moved to Done / Skipped; and failures with the reason (still being written after STILL_WRITING_SECONDS,
    didn't print). On 12/7 "...: waiting <stamp>.pdf" was misread as "stuck": "waiting" is part of the file's name
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

INCOMING = "incoming.pdf"
WAITING, PRINTED, KEPT = "waiting", "printed", "kept"
STILL_WRITING_SECONDS = 30   # incoming.pdf still growing (or held by Windows) this long: say so in the log


class Inbox:
    """The receipt inbox folder. Not thread-safe: the app uses it from Tk's thread only."""

    def __init__(self, folder: str | os.PathLike):
        self.folder = Path(folder)
        self._last_size: int | None = None   # incoming.pdf's size at the last look (it must stop growing)
        self._first_seen: float | None = None   # when this incoming.pdf was first seen (time.monotonic())
        self._warned = False

    @property
    def incoming(self) -> Path:
        return self.folder / INCOMING

    def take_incoming(self) -> Path | None:
        """The receipt just printed to the TimeBooks printer, renamed "waiting ..."; None while there isn't one or
        Windows is still writing it (call again a moment later)."""
        try:
            size = self.incoming.stat().st_size
        except FileNotFoundError:
            self._last_size = self._first_seen = None
            self._warned = False
            return None
        except OSError:
            return None
        now = time.monotonic()
        if self._first_seen is None:
            self._first_seen = now
        if size == 0 or size != self._last_size:
            self._last_size = size
            self._still_writing(now, size)
            return None
        dest = self._new_name(WAITING)
        try:
            os.rename(self.incoming, dest)
        except OSError:   # still open in the spooler
            self._still_writing(now, size)
            return None
        self._last_size = self._first_seen = None
        self._warned = False
        log.info('Receipt captured "%s" (%s bytes) from the TimeBooks printer', dest.name, size)
        return dest

    def _still_writing(self, now: float, size: int) -> None:
        if not self._warned and self._first_seen is not None and now - self._first_seen >= STILL_WRITING_SECONDS:
            self._warned = True
            log.warning('Receipt "%s" still being written after %d seconds (%s bytes so far)', INCOMING,
                        STILL_WRITING_SECONDS, size)

    def files(self, state: str) -> list[Path]:
        """The inbox's receipts in one state, oldest first."""
        try:
            return sorted(p for p in self.folder.iterdir()
                          if p.is_file() and p.suffix.lower() == ".pdf" and p.name.startswith(state + " "))
        except OSError:
            return []

    @staticmethod
    def mark(path: Path, state: str) -> Path | None:
        """Rename a receipt to a new state, keeping its stamp; None when it can't be renamed."""
        stamp = path.name.split(" ", 1)[1] if " " in path.name else path.name
        dest = path.with_name(f"{state} {stamp}")
        try:
            os.rename(path, dest)
        except OSError:
            log.warning('Could not rename receipt "%s" to "%s"', path.name, dest.name, exc_info=True)
            return None
        log.info('Receipt "%s" is now "%s"', path.name, dest.name)
        return dest

    @staticmethod
    def remove(path: Path) -> bool:
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return True
        except OSError:
            log.warning("Could not delete the receipt %s", path, exc_info=True)
            return False

    def _new_name(self, state: str) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest, n = self.folder / f"{state} {stamp}.pdf", 1
        while dest.exists():
            n += 1
            dest = self.folder / f"{state} {stamp}-{n}.pdf"
        return dest
