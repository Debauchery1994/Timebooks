"""Drive the real TimeBooks window in a check script, safely (used by the timebooks-ui-checker agent).

A check script starts with `import ui_harness as h` (with tests/ on sys.path) BEFORE anything from timecard.ui:
importing this module points the settings folder and %APPDATA% at a fresh temp folder, so a check never reads or
writes the owner's settings, PIN or workbooks (CODING_STANDARDS 4.6).

    import ui_harness as h
    wb = h.workbook(use_sales=True)                       # a temp workbook for this year
    app = h.launch(wb, scale=200)                         # 1366x728 window, Company tab offers switched off
    h.answer(sales_tab.SaleDialog, lambda d: d.ok())      # when that dialog opens, press OK the way a person does
    h.reply("askyesno", True)                             # Windows message boxes answer themselves (and are logged)
    app.sales_tab.add(); h.pump(app, 1)
    h.shot(app, "sales-200.png")                          # a picture of the window (or of a dialog: h.shot(dlg, ...))
    h.close(app)

Dialogs are driven through their own ok() / cancel() (CODING_STANDARDS 6), never by reading widgets after show().
Everything runs in this one process; a script started with a timeout is stopped by its own process ID.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Callable

TMP = Path(tempfile.mkdtemp(prefix="tb-uicheck-"))
os.environ["TIMEBOOKS_SETTINGS_DIR"] = str(TMP / "settings")
os.environ["APPDATA"] = str(TMP / "appdata")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from timecard.models import Company  # noqa: E402 - after the settings folder is pointed at TMP
from timecard.storage import TimecardBook  # noqa: E402

asked: list[tuple[str, str, str]] = []   # (kind, title, message) of every message box shown
_originals: dict = {}                    # dialog class -> its own show(), before answer() wrapped it
_replies: dict[str, list] = {}


def workbook(name: str = "Shop.xlsx", book: TimecardBook | None = None, **company) -> Path:
    """Save `book` (or a new one for this year, Company fields from `company`) to a temp file; its path."""
    company.setdefault("year", date.today().year)
    b = book or TimecardBook.new(Company(**company))
    path = TMP / name
    b.save(path)
    return path


def launch(wb: Path | None = None, scale: int = 100, size: str = "1366x728", theme: str = "Light"):
    """The real App, at a text size, in a window of `size`, with `wb` open. The first-open offers (TimeBooks
    printer, setup checklist, update check) are switched off so they don't pop up in the middle of a check."""
    from timecard.ui import app as appmod
    _patch_messageboxes()
    app = appmod.App(load_last=False)
    app._offer_timebooks_printer = lambda: None
    app._offer_setup_checklist = lambda: None
    app.geometry(f"{size}+0+0")
    app.set_appearance(theme=theme, scale=scale)
    if wb is not None:
        app.open_path(wb, confirmed=True)
    pump(app, 0.5)
    return app


def pump(app, seconds: float = 0.5) -> None:
    """Let the window draw and its timers run for a while."""
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        time.sleep(0.03)


def answer(dialog_class, act: Callable, delay_ms: int = 400) -> list:
    """Each time a dialog of this class opens, call act(dialog) once it's drawn (e.g. fill a field, then
    d.ok()). If it's still open after act (OK was refused), it's cancelled so the check can't hang. Returns the list
    of dialogs seen."""
    seen: list = []
    orig = _originals.setdefault(dialog_class, dialog_class.show)   # calling answer() again replaces, never stacks

    def show(self):
        def go():
            seen.append(self)
            act(self)
            try:
                if self.winfo_exists():
                    print(f"[ui_harness] {dialog_class.__name__} still open after act(): cancelled")
                    self.cancel()
            except Exception:  # noqa: BLE001 - the window may be gone already
                pass
        self.after(delay_ms, go)
        return orig(self)

    dialog_class.show = show
    return seen


def reply(kind: str, *answers) -> None:
    """Answers for Windows message boxes, in order: reply("askyesno", True, False). Without one, ask* boxes
    answer True / OK and show* boxes just close. Every box is logged in `asked`."""
    _replies.setdefault(kind, []).extend(answers)


def _patch_messageboxes() -> None:
    from tkinter import messagebox

    def make(kind: str):
        def box(title=None, message=None, **_kw):
            asked.append((kind, title or "", message or ""))
            print(f"[ui_harness] {kind}: {title}: {(message or '').splitlines()[0] if message else ''}")
            queue = _replies.get(kind) or []
            return queue.pop(0) if queue else (True if kind.startswith("ask") else "ok")
        return box

    for kind in ("askyesno", "askyesnocancel", "askokcancel", "askretrycancel", "showinfo", "showwarning",
                 "showerror"):
        setattr(messagebox, kind, make(kind))


def shot(widget, name: str) -> Path:
    """A PNG of a window or dialog as it looks on screen, saved in the temp folder; its path."""
    from PIL import ImageGrab
    widget.update()
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    path = TMP / name
    ImageGrab.grab((x, y, x + widget.winfo_width(), y + widget.winfo_height())).save(path)
    print(f"[ui_harness] screenshot {path}")
    return path


def fits(widget) -> bool:
    """Whether the whole window or dialog is on the screen (its bottom buttons included)."""
    widget.update()
    return (widget.winfo_rootx() + widget.winfo_width() <= widget.winfo_screenwidth()
            and widget.winfo_rooty() + widget.winfo_height() <= widget.winfo_screenheight())


def close(app) -> None:
    """Close without the "save changes?" question (the workbook is a temp copy)."""
    app._dirty = False
    try:
        for job in app.tk.call("after", "info"):   # timers that would fire after the window is gone
            app.after_cancel(job)
        app.destroy()
    except Exception:  # noqa: BLE001
        pass
