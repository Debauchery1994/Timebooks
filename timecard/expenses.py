"""Expenses and their receipts: categories, filing receipt files next to the workbook, filters and totals.

Receipt files are never stored inside the .xlsx (it would grow huge and slow to save). They are copied into
`Receipts\\<year>\\<vendor>` next to the workbook and the expense keeps the path relative to the workbook's folder, so
the workbook and its receipts can move together (another folder, a USB drive, a backup). When an expense's vendor,
date or amount is corrected, its receipt is moved and renamed to match (`refile_receipt`).
"""
from __future__ import annotations

import calendar
import dataclasses
import re
import shutil
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from .calc import ZERO, fmt_money
from .models import Expense, Recurring, Trip, next_id

# IRS Schedule C expense lines, so the tax professional can use the totals directly. The owner can add more.
DEFAULT_CATEGORIES = (
    "Advertising", "Car & truck", "Commissions & fees", "Contract labor", "Insurance", "Legal & professional",
    "Office expense", "Rent (equipment)", "Rent (property)", "Repairs & maintenance", "Supplies",
    "Taxes & licenses", "Travel", "Meals", "Utilities", "Other",
)
PAYMENT_METHODS = ("Cash", "Card", "Check", "Bank transfer", "Other")
REPEATS = ("Weekly", "Every 2 weeks", "Monthly", "Quarterly", "Yearly")
_MONTHS_PER = {"Monthly": 1, "Quarterly": 3, "Yearly": 12}
_DAYS_PER = {"Weekly": 7, "Every 2 weeks": 14}
# What happens when a repeating expense comes due (1.10), with the words the window shows for each
RECORD, CHECK, REMIND = "record", "check", "remind"
WHEN_DUE = {RECORD: "Record it for me (autopay or a fixed bill)",
            CHECK: "Add it for me to check (a bill that changes)",
            REMIND: "Remind me only (I pay it by check)"}
PAID_WITHIN_DAYS = 10   # "Remind me only": an expense for the vendor this close to the due date means it was paid
STATUSES = ("Approved", "Draft")   # Draft = scanned, not reviewed yet (1.3.0 part C)
RECEIPTS_FOLDER = "Receipts"
RECEIPT_TYPES = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".heic", ".pdf")


def next_expense_id(expenses: list[Expense]) -> str:
    """'X0001', 'X0002', ... one more than the highest used."""
    return next_id("X", (e.expense_id for e in expenses), 4)


UNKNOWN_VENDOR = "Unknown vendor"   # folder for receipts the reader couldn't name (moved once the vendor is set)


def safe_name(text: str) -> str:
    """Text Windows accepts in a file or folder name."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", text).strip(" .")[:40]


def receipt_name(e: Expense, suffix: str) -> str:
    """'2026-10-24 Home Depot 84.17.jpg' with characters Windows can't use in file names removed."""
    return f"{e.expense_date:%Y-%m-%d} {safe_name(e.vendor) or 'Receipt'} {e.amount:.2f}{suffix.lower()}"


def receipt_folder(e: Expense, workbook: str | Path) -> Path:
    """Receipts\\<year>\\<vendor> next to the workbook."""
    return Path(workbook).parent / RECEIPTS_FOLDER / str(e.expense_date.year) / (safe_name(e.vendor) or UNKNOWN_VENDOR)


def _free_name(folder: Path, name: str) -> Path:
    """folder/name, or 'name (2)', 'name (3)', ... so another receipt is never overwritten."""
    target, n, stem, suffix = folder / name, 2, Path(name).stem, Path(name).suffix
    while target.exists():
        target = folder / f"{stem} ({n}){suffix}"
        n += 1
    return target


def file_receipt(source: str | Path, e: Expense, workbook: str | Path) -> str:
    """Copy `source` into Receipts\\<year>\\<vendor> next to `workbook` and return the path to store on the expense
    (relative to the workbook's folder). Never overwrites another receipt."""
    return copy_receipt(source, receipt_folder(e, workbook), lambda suffix: receipt_name(e, suffix), workbook)


def copy_receipt(source: str | Path, folder: Path, name, workbook: str | Path) -> str:
    """Copy a picture or PDF into `folder` (under the workbook's folder) as name(suffix), never over another file,
    and return its path relative to the workbook's folder. Used for expense and asset receipts."""
    src = Path(source)
    if src.suffix.lower() not in RECEIPT_TYPES:
        raise ValueError(f"{src.name} isn't a picture or PDF. Attach a photo, a scan or a PDF of the receipt.")
    folder.mkdir(parents=True, exist_ok=True)
    target = _free_name(folder, name(src.suffix))
    shutil.copy2(src, target)
    return str(target.relative_to(Path(workbook).parent))


def refile_receipt(e: Expense, workbook: str | Path) -> str:
    """After the vendor, date or amount of `e` changed: move its receipt to the matching Receipts\\<year>\\<vendor>
    folder and name, and return the new relative path. A receipt outside the workbook's Receipts folder, or a missing
    file, is left where it is (the stored path is returned unchanged)."""
    base = Path(workbook).parent
    current = receipt_path(e, workbook)
    receipts = (base / RECEIPTS_FOLDER).resolve()
    if current is not None and not current.is_file():
        # The file is already where these details say it belongs (a save that moved it but failed before the
        # expense was updated, in 1.3.0): link to it again.
        moved = receipt_folder(e, workbook) / receipt_name(e, current.suffix)
        return str(moved.relative_to(base)) if moved.is_file() else e.receipt_file
    if current is None or receipts not in current.resolve().parents:
        return e.receipt_file
    folder = receipt_folder(e, workbook)
    wanted = receipt_name(e, current.suffix)
    if current.parent.resolve() == folder.resolve() and (current.name == wanted or current.stem.startswith(
            Path(wanted).stem + " (")):
        return e.receipt_file   # already in place
    folder.mkdir(parents=True, exist_ok=True)
    target = _free_name(folder, wanted)
    old_folder = current.parent
    shutil.move(str(current), str(target))
    try:
        if old_folder.resolve() != receipts and not any(old_folder.iterdir()):
            old_folder.rmdir()   # e.g. an emptied "Unknown vendor" folder
    except OSError:
        pass
    return str(target.relative_to(base))


def receipt_path(e: Expense, workbook: str | Path | None) -> Path | None:
    """The receipt file on disk for `e` (None when it has none, or the workbook isn't saved yet)."""
    if not e.receipt_file or workbook is None:
        return None
    p = Path(e.receipt_file)
    return p if p.is_absolute() else Path(workbook).parent / p


SPLIT = "Split"   # the category shown for an expense split across categories (1.5)


def parts(e: Expense) -> list[tuple[str, Decimal]]:
    """(category, amount) for each part of the expense: its splits, or the whole amount in its one category."""
    return list(e.splits) if e.splits else [(e.category or "Other", e.amount)]


def matches(e: Expense, month: int | None = None, category: str = "", vendor: str = "") -> bool:
    """Filter used by the Expenses tab: month 1-12 (None = all), exact category (any part of a split expense),
    vendor contains (any case)."""
    return ((month is None or e.expense_date.month == month)
            and (not category or e.category == category or any(c == category for c, _a in parts(e)))
            and (not vendor or vendor.strip().lower() in e.vendor.lower()))


def totals_by_category(expenses: list[Expense]) -> list[tuple[str, Decimal]]:
    """(category, total amount) largest first; drafts (not reviewed yet) are left out."""
    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for e in expenses:
        if e.status != "Draft":
            for cat, amt in parts(e):
                totals[cat or "Other"] += amt
    return sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))


def _vendor_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def possible_duplicates(e: Expense, items: list[Expense], days: int = 3) -> list[Expense]:
    """Other expenses that look like the same purchase: the same amount within `days` days, and the same or a
    similar vendor (one name contains the other, ignoring case and punctuation), or either has no vendor yet."""
    if e.amount <= 0:
        return []
    mine = _vendor_key(e.vendor)
    out = []
    for o in items:
        if o.expense_id == e.expense_id or o.amount != e.amount:
            continue
        if abs((o.expense_date - e.expense_date).days) > days:
            continue
        theirs = _vendor_key(o.vendor)
        if not mine or not theirs or mine in theirs or theirs in mine:
            out.append(o)
    return out


def vendors(expenses: list[Expense]) -> list[str]:
    """Vendor names already used, for typing suggestions (most used first)."""
    count: dict[str, int] = defaultdict(int)
    for e in expenses:
        if e.vendor.strip():
            count[e.vendor.strip()] += 1
    return sorted(count, key=lambda v: (-count[v], v.lower()))


def last_category_for(expenses: list[Expense], vendor: str) -> str:
    """The category used last time for this vendor (so the next expense from them suggests it), or ''."""
    same = [e for e in expenses if e.vendor.strip().lower() == vendor.strip().lower() and e.category
            and e.category != SPLIT]
    return max(same, key=lambda e: (e.expense_date, e.expense_id)).category if same else ""


# ---- recurring expenses (1.3.0; rebuilt in 1.10)
#
# Rules:
# - One rule for what comes due and how it's added: due_drafts. Each period is added at most once, dated its own due
#   date, also when catching up after the workbook wasn't opened for a while.
# - "record": added as an approved expense, with the account it's paid from. "check": added as a Draft to approve
#   (how every repeat worked before 1.10). "remind": nothing is added; it stays due (on Home) until an expense for
#   that vendor is recorded, from PAID_WITHIN_DAYS before the due date until that long before the next one (so a late
#   payment counts, and none counts twice), then moves to the next date.
# - Nothing is ever added in a closed month: one due then is added on the first open day after the books' close,
#   with a note in its memo saying when it was due. If the whole year is closed, it isn't added.
# - One workbook is one year: a bill due before the workbook's year is last year's workbook's to add, so here it only
#   moves on (a new year's workbook made in December carries December's bills over). A reminder still shows.
# - Changing or deleting a repeating expense changes the future only; expenses already added are never touched, and
#   a deleted one's ID is never given to a new one (past expenses still carry it).

def add_period(d: date, every: str, anchor_day: int | None = None) -> date:
    """The next due date: a week or two on, or one month / quarter / year on keeping the original day of the month
    where it exists (the 31st becomes the last day of shorter months, then goes back to the 31st)."""
    if every in _DAYS_PER:
        return d + timedelta(days=_DAYS_PER[every])
    months = _MONTHS_PER.get(every, 1)
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    day = min(anchor_day or d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def next_recurring_id(items: list[Recurring], existing: list[Expense] = ()) -> str:
    """A new ID, never one a deleted repeating expense had (its past expenses still carry it)."""
    return next_id("R", [r.recurring_id for r in items] + [e.recurring_id for e in existing if e.recurring_id], 3)


def recurring_from(e: Expense, every: str, recurring_id: str, when_due: str = CHECK) -> Recurring:
    """Make `e` repeat: the next one is due one period after it."""
    category = max(parts(e), key=lambda p: p[1])[0] if e.splits else e.category   # a split: its biggest part
    return Recurring(recurring_id=recurring_id, vendor=e.vendor, category=category, amount=e.amount,
                     payment_method=e.payment_method, memo=e.memo, every=every,
                     next_date=add_period(e.expense_date, every), active=True, day=e.expense_date.day,
                     when_due=when_due if when_due in WHEN_DUE else CHECK, account_id=e.account_id)


def recurring_for_vendor(vendor: str, existing: list[Expense], recurring_id: str, today: date) -> Recurring:
    """"Make this repeat…" on a vendor: filled in from their latest expense (category, amount, how it was paid and
    from which account), due on that day of the month from today on (never the months gone by since), or a month from today when there's
    none."""
    same = [e for e in existing if e.vendor.strip().lower() == vendor.strip().lower()]
    if same:
        last = max(same, key=lambda e: (e.expense_date, e.expense_id))
        rec = recurring_from(last, "Monthly", recurring_id)
        rec.vendor = vendor
        restart(rec, today)
        return rec
    nxt = add_period(today, "Monthly")
    return Recurring(recurring_id=recurring_id, vendor=vendor, next_date=nxt, day=today.day)


def paid_near(r: Recurring, due: date, existing: list[Expense]) -> bool:
    """An expense for the vendor from PAID_WITHIN_DAYS before `due` until that long before the next due date: a "Remind
    me only" bill was paid, on time or late. The next bill's days start where this one's end, so one payment never
    counts for two bills. (A weekly or two-weekly one looks less than half a period ahead.)"""
    name = r.vendor.strip().lower()
    within = min(PAID_WITHIN_DAYS, (_DAYS_PER.get(r.every, 31) - 1) // 2)
    first = due - timedelta(days=within)
    end = add_period(due, r.every, r.day or due.day) - timedelta(days=within)   # the next bill's first day
    return any(e.vendor.strip().lower() == name and first <= e.expense_date < end for e in existing)


def _posting_date(due: date, closed_through: date | None) -> date | None:
    """The day an expense due on `due` is added: its due date, or the first open day after the books' close. None
    when that falls in another year (the whole year is closed)."""
    if closed_through is None or due > closed_through:
        return due
    day = closed_through + timedelta(days=1)
    return day if day.year == due.year else None


_WAS_DUE = re.compile(r"\(due (\d{2})/(\d{2})/(\d{4}); that month was closed\)")


def _due_date(e: Expense) -> date:
    """The due date an added expense is for: its own date, or the one in its note when that month was closed."""
    m = _WAS_DUE.search(e.memo)
    try:
        return date(int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else e.expense_date
    except ValueError:
        return e.expense_date


def due_drafts(items: list[Recurring], existing: list[Expense], today: date,
               closed_through: date | None = None, year: int | None = None) -> list[Expense]:
    """The expenses to add for every repeating expense due on or before `today`, moving each one's next date on (see
    the rules above). The caller adds them to the workbook; `existing` is only read. `year`: the workbook's year."""
    out: list[Expense] = []
    taken = {(e.recurring_id, _due_date(e)) for e in existing if e.recurring_id}
    for r in items:
        if not r.active or r.next_date is None:
            continue
        anchor = r.day or r.next_date.day
        while r.next_date <= today:
            due = r.next_date
            if r.when_due == REMIND:
                if not paid_near(r, due, list(existing) + out):
                    break   # still to pay: it stays due on Home
            elif year is None or due.year >= year:
                post = _posting_date(due, closed_through)
                if post is not None and (r.recurring_id, due) not in taken:
                    memo = r.memo if post == due else (
                        f"{r.memo} (due {due:%m/%d/%Y}; that month was closed)".strip())
                    record = r.when_due == RECORD
                    out.append(Expense(expense_id=next_expense_id(list(existing) + out), expense_date=post,
                                       vendor=r.vendor, category=r.category, amount=r.amount,
                                       payment_method=r.payment_method, memo=memo,
                                       status="Approved" if record else "Draft", recurring_id=r.recurring_id,
                                       account_id=r.account_id, created=today.isoformat()))
            r.next_date = add_period(due, r.every, anchor)
    return out


def added_at_once(r: Recurring, existing: list[Expense], today: date, closed_through: date | None = None,
                  year: int | None = None) -> list[Expense]:
    """What due_drafts would add right now for `r` as typed on the form; `r` itself isn't moved on. More than one
    means past periods: the form asks before saving it."""
    return due_drafts([dataclasses.replace(r)], existing, today, closed_through, year)


def added_message(added: list[Expense], private: bool = False) -> str:
    """The status-bar line after repeating expenses were added: what was recorded and what waits to be checked.
    `private` (Expenses is locked by the PIN): only that it happened, no names or amounts."""
    if private:
        return (f"{len(added)} repeating expense{'s' if len(added) != 1 else ''} came due and "
                f"{'were' if len(added) != 1 else 'was'} added (Expenses tab).")
    recorded = [e for e in added if e.status != "Draft"]
    drafts = len(added) - len(recorded)
    said = []
    if recorded:
        names = ", ".join(f"{e.vendor} {fmt_money(e.amount)}" for e in recorded[:3])
        more = f" and {len(recorded) - 3} more" if len(recorded) > 3 else ""
        said.append(f"recorded {names}{more}")
    if drafts:
        said.append(f"added {drafts} draft{'s' if drafts != 1 else ''} to check")
    return "Repeating expenses came due: " + "; ".join(said) + " (Expenses tab)."


def coming_due(items: list[Recurring], until: date) -> list[Recurring]:
    """The active repeating expenses next due on or before `until`, soonest first (Home's Coming due). A "Remind
    me only" one that wasn't paid stays at its due date, so it shows as late."""
    due = [r for r in items if r.active and r.next_date is not None and r.next_date <= until]
    return sorted(due, key=lambda r: (r.next_date, r.vendor.lower()))


def restart(r: Recurring, today: date) -> None:
    """Restart a stopped one: the next one is due from today on, not every period missed while it was stopped."""
    r.active = True
    while r.next_date is None or r.next_date < today:
        r.next_date = add_period(r.next_date or today, r.every, r.day or None)


def skip_next(r: Recurring) -> None:
    """Skip its next time: due one period later, nothing added for the skipped one."""
    if r.active and r.next_date is not None:
        r.next_date = add_period(r.next_date, r.every, r.day or None)


def due_on_day(next_date: date, every: str, day: int) -> tuple[date, int]:
    """The edit form's "day it's due" for a monthly / quarterly / yearly one: (next due date moved to that day in its
    month, the day kept for later months; 31 = the last day of shorter months). Weekly ones keep their date and have
    no day of the month (0)."""
    if every in _DAYS_PER:
        return next_date, 0
    day = min(max(day, 1), 31)
    return date(next_date.year, next_date.month, min(day, calendar.monthrange(next_date.year, next_date.month)[1])), day


def typed_due(next_date: date, every: str, day_text: str, was: Recurring) -> tuple[date, int]:
    """(next due date, day of the month) from the form, where both show filled in. The date typed is the date it's
    due: the day only moves it when the day itself was changed. `was`: the repeating expense the form opened with."""
    shown = was.day or (was.next_date.day if was.next_date else 0)
    if day_text and int(day_text) != shown:
        return due_on_day(next_date, every, int(day_text))
    return due_on_day(next_date, every, shown if shown and next_date == was.next_date else next_date.day)


def check_recurring(r: Recurring) -> str | None:
    """What's wrong with a repeating expense typed on the form (None: nothing)."""
    if not r.vendor.strip():
        return "Type who it's paid to."
    if r.amount < 0:
        return "The amount can't be below zero."
    if r.every not in REPEATS:
        return "Choose how often it repeats."
    if r.next_date is None:
        return "Type the date it's next due."
    if r.when_due not in WHEN_DUE:
        return "Choose what happens when it comes due."
    return None


def delete_recurring(items: list[Recurring], recurring_id: str) -> Recurring | None:
    """Take a repeating expense off the list. Expenses it already added stay as they are."""
    gone = next((r for r in items if r.recurring_id == recurring_id), None)
    if gone is not None:
        items.remove(gone)
    return gone


# ---- mileage and accounts

def next_trip_id(trips: list[Trip]) -> str:
    return next_id("T", (t.trip_id for t in trips), 4)


def account_totals(trips: list[Trip], items: list[Expense], year: int) -> dict[str, tuple[Decimal, Decimal, Decimal]]:
    """Per person ("" = the business): (miles, mileage amount, expenses on their account) in `year`; drafts left out."""
    out: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO])
    for t in trips:
        if t.trip_date.year == year:
            out[t.person_id][0] += t.miles
            out[t.person_id][1] += t.amount
    for e in items:
        if e.expense_date.year == year and e.status != "Draft" and e.person_id:
            out[e.person_id][2] += e.amount
    return {k: (v[0], v[1], v[2]) for k, v in out.items()}

