"""The Settings menu in the top bar (1.10): every setup step in one place, so nothing has to be hunted for on a tab.

This module holds the menu's contents and its rules; `ui/app.py` draws it and runs each step with the method that
already does that job (the same one the tab's button or the File menu calls). Nothing is moved: the buttons on the
tabs and the File / Help menu items stay where they are.

Rules:
- A step whose feature is off (Company Settings > Features) is left out: Phones without the time clock or Expenses,
  the receipt steps without Sales, Repeating Expenses without Expenses, the alignment test without Pay & Checks.
- A step that needs this PC to be Windows (the TimeBooks printer) or the installed app (open when Windows starts)
  is left out where it can't work.
- A step that needs an open workbook is shown greyed out until one is open.
- A step that belongs to a tab behind the PIN (`tab`, the tab's lock key) never gets round the lock: the window
  asks for the PIN first (App.run_unlocked). Steps with no `tab` show and change nothing a lock protects (backups,
  the PIN itself, this computer's settings).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import Company

# what a step needs before it is shown
FEATURE_SALES, FEATURE_EXPENSES, FEATURE_TIMECARDS, FEATURE_PAYROLL = (
    "use_sales", "use_expenses", "use_timecards", "use_payroll")
NEEDS_WINDOWS = "windows"          # a Windows-only step (receipt_printer.available())
NEEDS_INSTALLED = "installed"      # the installed or portable app, not a run from source (startup_supported())


@dataclass(frozen=True)
class Step:
    key: str                  # what App runs for it (App.SETTINGS_ACTIONS)
    label: str
    tab: str = ""             # lock key of its tab ("" = not behind the PIN; "company" = Company Settings)
    feature: str = ""         # Company switch that must be on ("" = always)
    needs: str = ""           # NEEDS_WINDOWS / NEEDS_INSTALLED / ""
    book: bool = True         # needs an open workbook
    check: bool = False       # a tick box (on / off) rather than a window


GROUPS: tuple[tuple[str, tuple[Step, ...]], ...] = (
    ("Printers", (
        Step("timebooks_printer", "Set Up TimeBooks Printer…", feature=FEATURE_SALES, needs=NEEDS_WINDOWS),
        Step("receipt_popup", "Receipt Pop-up…", tab="sales", feature=FEATURE_SALES),
        Step("alignment_test", "Print Alignment Test", tab="payroll", feature=FEATURE_PAYROLL),
    )),
    ("Backups", (
        Step("backup_now", "Back Up Now"),
        Step("backup_settings", "Backup Settings…", book=False),
        Step("restore", "Restore from Backup…", book=False),
        Step("clear_old_copies", "Clear Old Copies…"),
    )),
    ("Year", (
        Step("new_year", "New Year Workbook…", book=False),
        Step("year_end", "Year-End Checklist…"),
    )),
    ("Security", (
        Step("change_pin", "Change PIN…", book=False),
        Step("security_question", "Change Security Question…", book=False),
        Step("lock_now", "Lock PIN-Protected Tabs Now"),
    )),
    ("Phones", (
        Step("clock_qr", "Clock-in QR Code…", tab="timecard", feature=FEATURE_TIMECARDS),
        Step("phone_photos", "Phone Photos for Receipts…", tab="expenses", feature=FEATURE_EXPENSES),
    )),
    ("Repeating expenses", (
        Step("repeating", "Repeating Expenses…", tab="expenses", feature=FEATURE_EXPENSES),
    )),
    ("This computer", (
        Step("autosave", "Save automatically", book=False, check=True),
        Step("update_on_start", "Check for updates at startup", book=False, check=True),
        Step("start_with_windows", "Open TimeBooks when Windows starts", needs=NEEDS_INSTALLED, book=False,
             check=True),
        Step("output_folder", "Open Output Folder"),
        Step("setup_checklist", "Setup Checklist…", book=False),
        Step("go_back", "Go Back to the Previous Version…", needs=NEEDS_INSTALLED, book=False),
        Step("report", "Report a Problem…", book=False),
    )),
    ("Company", (
        Step("company", "Company Settings…", tab="company"),
    )),
)

FLAT = frozenset({"Repeating expenses", "Company"})   # groups of one step, shown as a plain item, not a submenu


def shown(step: Step, company: Company | None, *, windows: bool, installed: bool) -> bool:
    """Whether the step is in the menu. With no workbook open the features aren't known: feature steps are left
    out then (they'd only be greyed out)."""
    if step.needs == NEEDS_WINDOWS and not windows:
        return False
    if step.needs == NEEDS_INSTALLED and not installed:
        return False
    if step.feature:
        return company is not None and bool(getattr(company, step.feature, False))
    return True


def menu(company: Company | None, *, windows: bool, installed: bool) -> list[tuple[str, list[tuple[Step, bool]]]]:
    """The menu as it should look now: [(group title, [(step, enabled)])]. Groups left empty are dropped.
    `company` is the open workbook's (None: no workbook open)."""
    out = []
    for title, steps in GROUPS:
        rows = [(s, company is not None or not s.book) for s in steps
                if shown(s, company, windows=windows, installed=installed)]
        if rows:
            out.append((title, rows))
    return out


def printer_label(state: str, asked: str) -> str:
    """The TimeBooks printer step's words: set it up, or set it up again when it's there, gone after being set up,
    or moved (a portable drive with a new letter). `state` is receipt_printer.setup_state's answer; `asked` the
    per-PC setting ("done", "declined" or "")."""
    if state in ("ok", "moved") or (state == "missing" and asked == "done"):
        return "Set Up TimeBooks Printer Again…"
    return "Set Up TimeBooks Printer…"
