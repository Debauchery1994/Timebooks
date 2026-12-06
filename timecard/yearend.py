"""The year-end checklist (1.6): what's left to finish the workbook's year, in order, each with whether it's done.

  1. Reconcile every account through December 31
  2. Close the books through December 31
  3. Export the annual statements and 1099 totals for the tax professional
  4. Make next year's workbook (carries accounts, uncleared checks, vendors, cash advances and equipment)
  5. Back up

Statuses come from the workbook and from what the app remembers (last backup, statements exported); nothing here
changes anything.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from . import money, paths

if TYPE_CHECKING:
    from .storage import TimecardBook


@dataclass
class Step:
    key: str        # reconcile | close | statements | next_year | backup
    title: str
    done: bool
    detail: str


def next_year_file(book: "TimecardBook") -> Path | None:
    """Where next year's workbook would be (same folder, the usual name), if this workbook has been saved."""
    if book.path is None:
        return None
    return Path(book.path).parent / paths.workbook_filename(book.company.company_name, book.company.year + 1)


def steps(book: "TimecardBook", last_backup_iso: str = "", statements_exported: str = "") -> list[Step]:
    year = book.company.year
    dec31 = date(year, 12, 31)
    out: list[Step] = []

    behind = []
    for a in sorted((a for a in book.accounts.values() if a.active), key=lambda a: a.name.lower()):
        last = money.last_reconciliation(book, a.account_id)
        if last is None or last.statement_date < dec31:
            behind.append(f"{a.name}: " + (f"through {last.statement_date:%m/%d}" if last else "not reconciled"))
    out.append(Step("reconcile", "Reconcile every account through December 31", not behind and bool(book.accounts),
                    "; ".join(behind) if behind else ("All accounts are reconciled." if book.accounts
                                                      else "No accounts yet (Accounts tab > Edit Accounts).")))

    closed = money.closed_through(book)
    out.append(Step("close", "Close the books through December 31", closed is not None and closed >= dec31,
                    f"Closed through {closed:%m/%d/%Y}." if closed else "The books are open."))

    out.append(Step("statements", "Export annual statements and 1099 totals for your tax professional",
                    bool(statements_exported),
                    f"Exported {statements_exported}." if statements_exported
                    else "Employees tab > Export Annual Statements (includes vendor 1099 totals)."))

    nxt = next_year_file(book)
    exists = nxt is not None and nxt.is_file()
    out.append(Step("next_year", f"Make the {year + 1} workbook", exists,
                    f"{nxt.name} is ready." if exists else "File > New Year Workbook, with \"carry over\" ticked: "
                    "accounts, uncleared checks, vendors, cash advances and equipment come along."))

    try:
        last = datetime.fromisoformat(last_backup_iso) if last_backup_iso else None
    except ValueError:
        last = None
    after = last is not None and last.date() >= dec31
    out.append(Step("backup", "Back up after the year is finished", after,
                    f"Last backup {last:%m/%d/%Y %I:%M %p}." if last else "No backup yet."))
    return out
