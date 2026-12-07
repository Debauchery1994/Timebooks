"""What's set up on this computer (1.10): the setup checklist (Settings > This computer > Setup Checklist…) and the
Home reminder when the receipt pop-up can't work.

The window gathers the facts (`Facts`: settings, Windows' answers, the open workbook's company details) and this
module says what each one means, so the rules can be tested without a window.

Rules:
- Each row is ✓ (ok), ✗ (needs fixing, with the Settings menu step that fixes it) or "?" (Windows couldn't say).
- A row for a feature that's off isn't shown (the receipt rows without Sales, phone clock-in without the time clock,
  bank details without Pay & Checks).
- Nothing here shows money, pay or tax ID numbers, so the checklist needs no PIN; only "filled in" or not.
- The receipt pop-up "isn't working" when it's on but can't do its job: the TimeBooks printer that was set up is gone
  or saves to an old folder, the receipt printer it watches is no longer on this PC, or watching the print queue
  stopped. That's the 12/5 kind of failure (the pop-up silently off), shown on Home while Sales is on and unlocked.
"""
from __future__ import annotations

from dataclasses import dataclass

OK, BAD, UNKNOWN = "ok", "bad", "unknown"


@dataclass
class Facts:
    backup_warning: str = ""              # App.backup_warning() ("" = all well)
    last_backup: str = ""                 # "12/06/2026 04:15 PM", or ""
    sales_on: bool = False
    windows: bool = True                  # the TimeBooks printer can be set up here
    printer_asked: str = ""               # settings timebooks_printer: "done" / "declined" / ""
    printer_state: str = "unknown"        # receipt_printer.setup_state: ok / missing / moved / unknown
    popup_on: bool = False
    receipt_printer: str = ""             # the printer the pop-up watches
    receipt_printer_port: str | None = None   # receipt_watch.printer_port: "" gone, None unknown
    watch_error: str = ""                 # why watching the print queue stopped ("" = it didn't)
    has_pin: bool = False
    has_question: bool = False
    timeclock_on: bool = False            # the Time Card feature
    clock_on: bool = False                # phone clock-in turned on
    clock_address: str = ""               # the address phones use ("" = not running)
    starts_with_windows: bool | None = None   # None: not offered here (run from source)
    update_check: bool = True
    company_name: str = ""
    company_address: str = ""
    payroll_on: bool = False
    bank_filled: bool = False             # bank name, routing and account numbers (only whether they're there)


@dataclass
class Row:
    key: str
    title: str
    state: str          # OK / BAD / UNKNOWN
    detail: str
    fix: str = ""       # the Settings menu step that fixes it (setup_menu keys); "" = none


def popup_problem(f: Facts) -> str:
    """Why the receipt pop-up can't work right now ("" when it's fine, or off on purpose)."""
    if not f.sales_on:
        return ""
    if f.printer_asked == "done" and f.printer_state in ("missing", "moved"):
        return ("The TimeBooks printer " + ("isn't on this PC any more" if f.printer_state == "missing" else
                                          "still saves receipts to its old folder (did the drive letter change?)")
                + ", so receipts printed to it never ask \"Save this sale?\". Settings > Printers > Set Up "
                "TimeBooks Printer Again…")
    if not f.popup_on:
        return ""
    if f.receipt_printer and f.receipt_printer_port == "":
        return (f"The receipt pop-up watches \"{f.receipt_printer}\", which isn't on this PC any more, so receipts "
                "aren't asked about. Settings > Printers > Receipt Pop-up…")
    if f.watch_error:
        return (f"Watching the printer for the receipt pop-up stopped ({f.watch_error.rstrip('.')}). Settings > "
                "Printers > Receipt Pop-up…")
    return ""


def rows(f: Facts) -> list[Row]:
    out = [Row("backup", "Backups", BAD if f.backup_warning else OK,
               f.backup_warning or (f"Last backup {f.last_backup}" if f.last_backup else "Backed up"),
               "backup_settings")]
    if f.sales_on and f.windows:
        state = {"ok": OK, "missing": BAD, "moved": BAD}.get(f.printer_state, UNKNOWN)
        detail = {"ok": "Set up", "missing": "Not set up on this PC",
                  "moved": "Saves to an old folder (the drive letter changed?)"}.get(f.printer_state,
                                                                                    "Windows couldn't say")
        out.append(Row("timebooks_printer", "TimeBooks printer", state, detail, "timebooks_printer"))
    if f.sales_on:
        if not f.popup_on:
            out.append(Row("receipt_popup", "Receipt pop-up", BAD, "Off on this PC", "receipt_popup"))
        else:
            problem = popup_problem(f)
            out.append(Row("receipt_popup", "Receipt pop-up", BAD if problem else OK,
                           problem.split(". Settings")[0] if problem else f"On, watching \"{f.receipt_printer}\"",
                           "receipt_popup"))
    out.append(Row("pin", "PIN", OK if f.has_pin else BAD, "Set" if f.has_pin else "No PIN yet", "change_pin"))
    out.append(Row("question", "Security question", OK if f.has_question else BAD,
                   "Set" if f.has_question else "Not set: a forgotten PIN can't be recovered", "security_question"))
    if f.timeclock_on:
        if f.clock_on and f.clock_address:
            out.append(Row("clock", "Phone clock-in", OK, f"On at {f.clock_address}", "clock_qr"))
        else:
            out.append(Row("clock", "Phone clock-in", BAD, "On, but not running" if f.clock_on else "Off",
                           "clock_qr"))
    if f.starts_with_windows is not None:
        out.append(Row("startup", "Opens when Windows starts", OK if f.starts_with_windows else BAD,
                       "Yes" if f.starts_with_windows else "No", "start_with_windows"))
    out.append(Row("updates", "Checks for updates at startup", OK if f.update_check else BAD,
                   "Yes" if f.update_check else "No", "update_on_start"))
    missing = [w for w, have in (("name", f.company_name), ("address", f.company_address)) if not have]
    if f.payroll_on and not f.bank_filled:
        missing.append("bank details for checks")
    out.append(Row("company", "Company details", BAD if missing else OK,
                   ("Missing: " + ", ".join(missing)) if missing else "Filled in", "company"))
    return out
