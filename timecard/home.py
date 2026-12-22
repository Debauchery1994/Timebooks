"""The Home tab (2.0): the business at a glance. This month's money in and out, what's waiting for review, bills and
payments coming due, and reminders, each with the tab that handles it.

Rules:
- Home shows nothing from an area that's locked by the PIN: the caller passes the areas that are open (`open_areas`,
  the lock keys of the tabs that aren't locked), and each item belongs to one area. Money (sales, costs, profit and
  anything worked out from them, like estimated tax) is the Dashboard's; account balances are Accounts'; who hasn't
  been paid is Pay & Checks'. Items with no amounts and no names (backups, the year-end checklist) are always shown (ACTIONS).
- A feature that's turned off (Company Settings > Features) shows nothing.
- Late first, then by date. "Soon" is within the next DAYS_AHEAD days.
- Each item has a kind and a subject (`key`) so its Open can go straight to the work (1.10, ui/home_tab.py) and it
  can be snoozed. A snooze (kept in the workbook, Company `home_snoozes`; for PC_KINDS in this PC's settings) hides the item until its date, or until the
  item changes (a different amount or due date, or `state`). Snoozed items are counted in the hidden-items note, late ones
  separately, so nothing disappears without a trace.
- Notices about this PC (a drive almost full, the receipt pop-up not working) come in from the window as `notices`
  and show under Reminders; they need no tab.
- Nothing here changes the workbook (`snooze` returns the new setting; the window saves it).
"""
from __future__ import annotations

import calendar
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from . import calc, dashboard, esttax, expenses, money, taxpack, vendor_payments, yearend
from .calc import ZERO

if TYPE_CHECKING:
    from .storage import TimecardBook

DAYS_AHEAD = 30
RECONCILE_AFTER_DAY = 10   # a month's statement is usually in by the 10th of the next month
YEAR_END_FROM = (12, 1)    # the year-end checklist shows from December 1
LATE, SOON, INFO = "late", "soon", "info"
ACTIONS = ("backup", "year_end")   # items that open a window instead of a tab; no figures in them
_ORDER = {LATE: 0, SOON: 1, INFO: 2}


@dataclass
class Item:
    text: str
    tab: str                     # the lock key of the tab that handles it ("expenses", "accounts", ...), or
    #                              "backup" / "year_end" for those windows; "" = none
    level: str = INFO            # LATE | SOON | INFO
    when: date | None = None     # due date (or the date it's about)
    amount: Decimal | None = None
    kind: str = ""               # what it is, for Open and Snooze (1.10): "drafts", "repeat", "vendor_bills", ...
    ref: str = ""                # which one: a recurring / vendor / account ID, a period start, a quarter
    state: str = ""              # what else a snooze must notice changing, when there's no amount or date to go by

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.ref}"

    @property
    def fingerprint(self) -> str:
        """What a snooze remembers: the item comes back when this changes (a larger amount, a new due date, a
        drive gone from low to critical)."""
        return (f"{self.amount if self.amount is not None else ''}|{self.when.isoformat() if self.when else ''}"
                + (f"|{self.state}" if self.state else ""))


@dataclass
class Balance:
    name: str
    amount: Decimal


@dataclass
class Home:
    today: date
    month: dashboard.Money | None = None        # this month so far (None: the Dashboard is locked)
    last_month: dashboard.Money | None = None
    balances: list[Balance] = field(default_factory=list)   # active accounts (empty: Accounts locked or none)
    waiting: list[Item] = field(default_factory=list)       # for review
    coming_due: list[Item] = field(default_factory=list)    # bills, pay and tax with a date
    reminders: list[Item] = field(default_factory=list)     # reconciling, year end, backups, 1099s, this PC
    snoozed: int = 0         # items hidden by a snooze
    snoozed_late: int = 0    # ... of which late

    @property
    def cash(self) -> Decimal:
        return sum((b.amount for b in self.balances), ZERO)

    @property
    def all_items(self) -> list[Item]:
        return self.waiting + self.coming_due + self.reminders

    @property
    def late(self) -> int:
        return sum(1 for i in self.all_items if i.level == LATE)


def _sorted(items: list[Item]) -> list[Item]:
    return sorted(items, key=lambda i: (_ORDER[i.level], i.when or date.max, i.text.lower()))


def _month_range(d: date) -> tuple[date, date]:
    return d.replace(day=1), d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' * (n != 1)}"


def _soon(when: date, today: date) -> str:
    return LATE if when < today else (SOON if when <= today + timedelta(days=DAYS_AHEAD) else INFO)


# --------------------------------------------------------------------------- each area

def _waiting(book: "TimecardBook", open_areas: set[str]) -> list[Item]:
    co = book.company
    out = []
    if co.use_expenses and "expenses" in open_areas:
        drafts = [e for e in book.expenses if e.status == "Draft"]
        if drafts:
            total = sum((e.amount for e in drafts), ZERO)
            oldest = min(e.expense_date for e in drafts)
            out.append(Item(f"{_plural(len(drafts), 'expense')} to review (scanned or repeating), "
                            f"{calc.fmt_money(total)}", "expenses", SOON, oldest, total, kind="drafts"))
    return out


def _unpaid_people(book: "TimecardBook", start: date, end: date) -> list[str]:
    """Active people (not owners) with hours or a salary in start..end and no check for that period."""
    paid = {r.employee_id for r in book.records_for_period(start, end) if not r.voided}
    worked = {e.employee_id for e in book.entries_for(None, start, end)
              if calc.day_hours(e) > 0 or (e.hours_type or "Worked") != "Worked"}
    out = []
    for emp in book.employees.values():
        if not emp.active or calc.is_owner(emp) or emp.employee_id in paid:
            continue
        salaried = emp.pay_type.strip().lower() == "salary"
        if emp.employee_id in worked or (salaried and not book.company.use_timecards):
            out.append(emp.full_name)
    return sorted(out, key=str.lower)


def _coming_due(book: "TimecardBook", today: date, open_areas: set[str]) -> list[Item]:
    co = book.company
    out = []
    ahead = today + timedelta(days=DAYS_AHEAD)
    if co.use_expenses and "expenses" in open_areas:
        for r in expenses.coming_due(book.recurring, ahead):
            how = {expenses.RECORD: "recorded for you", expenses.CHECK: "added as a draft: check the amount",
                   expenses.REMIND: "record it when it's paid"}.get(r.when_due, "")
            out.append(Item(f"{r.vendor or r.category or 'Repeating expense'} ({r.every.lower()}), "
                            f"{calc.fmt_money(r.amount)}: {how}", "expenses", _soon(r.next_date, today),
                            r.next_date, r.amount, kind="repeat", ref=r.recurring_id))
    if co.use_vendors and "vendors" in open_areas:
        for v in sorted(book.vendors.values(), key=lambda v: v.name.lower()):
            bills = vendor_payments.unpaid_bills(book, v)
            if bills:
                total = sum((e.amount for e in bills), ZERO)
                oldest = bills[0].expense_date
                out.append(Item(f"Pay {v.name} by check: {_plural(len(bills), 'bill')}, {calc.fmt_money(total)}",
                                "vendors", LATE if oldest < today - timedelta(days=DAYS_AHEAD) else SOON, oldest,
                                total, kind="vendor_bills", ref=v.vendor_id))
    if co.use_payroll and "payroll" in open_areas and book.employees:
        start, _end = calc.period_for(today, co)
        prev = calc.period_for(start - timedelta(days=1), co)
        if prev[0].year <= co.year <= prev[1].year:
            people = _unpaid_people(book, *prev)
            if people:
                names = ", ".join(people[:4]) + (f" and {len(people) - 4} more" if len(people) > 4 else "")
                out.append(Item(f"Pay period {prev[0]:%m/%d}-{prev[1]:%m/%d} ended; not paid yet: {names}",
                                "payroll", SOON, prev[1], kind="unpaid_period", ref=prev[0].isoformat()))
    if {"dashboard", "company"} <= open_areas and (co.use_expenses or co.use_sales):
        est = esttax.estimate(book, min(today, date(co.year, 12, 31)))
        for q in est.quarters:
            if q.to_pay > 0 and q.due <= ahead:
                out.append(Item(f"{q.name} estimated tax for {co.year}: about {calc.fmt_money(q.to_pay)}, "
                                f"estimated from the profit so far (Reports > Estimated Tax)", "dashboard", _soon(q.due, today),
                                q.due, q.to_pay, kind="est_tax", ref=q.name))
    return out


def _reminders(book: "TimecardBook", today: date, open_areas: set[str], backup_warning: str,
               last_backup_iso: str, statements_exported: str) -> list[Item]:
    co = book.company
    out = []
    if backup_warning:
        out.append(Item(f"Backups: {backup_warning}. Settings > Backups.", "backup", LATE, kind="backup",
                        state=re.sub(r"\d+", "#", backup_warning)))   # not each day "8 days ago" becomes "9"
    if "accounts" in open_areas:
        # last month's statement, once it's usually in (the 10th), within the workbook's year
        last_month_end = today.replace(day=1) - timedelta(days=1)
        due = min(last_month_end if today.day > RECONCILE_AFTER_DAY else
                  last_month_end.replace(day=1) - timedelta(days=1), date(co.year, 12, 31))
        if due.year == co.year:
            for a in sorted((a for a in book.accounts.values() if a.active), key=lambda a: a.name.lower()):
                last = money.last_reconciliation(book, a.account_id)
                if last is None or last.statement_date < due:
                    since = f"last through {last.statement_date:%m/%d/%Y}" if last else "never reconciled"
                    out.append(Item(f"Reconcile {a.name} through {due:%m/%d/%Y} ({since})", "accounts", SOON, due,
                                    kind="reconcile", ref=a.account_id))
    year_end = date(co.year, *YEAR_END_FROM)
    if today >= year_end:
        steps = yearend.steps(book, last_backup_iso, statements_exported)
        left = [s for s in steps if not s.done]
        if left:
            out.append(Item(f"Year-end checklist for {co.year}: {_plural(len(left), 'step')} left "
                            f"({left[0].title[:1].lower() + left[0].title[1:]} next). File > Year-End Checklist.", "year_end",
                            LATE if today.year > co.year else SOON, date(co.year, 12, 31), kind="year_end"))
    due_1099 = taxpack.form_1099_due(co.year)
    if year_end <= today <= due_1099 and ("employees" in open_areas or "vendors" in open_areas):
        people = taxpack.recipients_1099(book, contractors="employees" in open_areas,
                                         vendors="vendors" in open_areas)
        over = [p for p in people if p.at_or_over]
        if over:
            no_w9 = [p.name for p in over if not p.w9_on_file]
            out.append(Item(f"1099-NECs for {co.year}: {_plural(len(over), 'person')} at or over the threshold"
                            + (f"; no W-9 yet from {', '.join(no_w9)}" if no_w9 else "")
                            + ". Reports > 1099 Reference Sheet.", "dashboard" if "dashboard" in open_areas else "",
                            _soon(due_1099, today), due_1099, kind="1099",
                            state=f"{len(over)}/{len(no_w9)}"))
    return out


def build(book: "TimecardBook", open_areas: set[str], today: date | None = None, backup_warning: str = "",
          last_backup_iso: str = "", statements_exported: str = "", notices: list[Item] | None = None,
          pc_snoozes: str = "") -> Home:
    """Home for `today` (default: the real today). `open_areas` = the lock keys of the tabs that aren't locked;
    `notices` = Reminders about this PC from the window (pc_notice); `pc_snoozes` = the snoozes of PC_KINDS, from this
    PC's settings."""
    today = today or date.today()
    co = book.company
    h = Home(today)
    if "dashboard" in open_areas:
        anchor = min(max(today, date(co.year, 1, 1)), date(co.year, 12, 31))
        start, end = _month_range(anchor)
        h.month = dashboard.money_between(book, start, min(end, anchor), f"{start:%B %Y}")
        if start.month > 1:
            ls, le = _month_range(start - timedelta(days=1))
            h.last_month = dashboard.money_between(book, ls, le, f"{ls:%B %Y}")
    if co.use_expenses and "accounts" in open_areas:
        h.balances = [Balance(a.name, money.balance(book, a.account_id))
                      for a in sorted(book.accounts.values(), key=lambda a: a.name.lower()) if a.active]
    snoozes = {**{k: v for k, v in read_snoozes(co.home_snoozes).items() if k.split(":")[0] not in PC_KINDS},
               **read_snoozes(pc_snoozes)}
    for name, items in (("waiting", _waiting(book, open_areas)), ("coming_due", _coming_due(book, today, open_areas)),
                        ("reminders", _reminders(book, today, open_areas, backup_warning, last_backup_iso,
                                                 statements_exported) + list(notices or []))):
        shown = []
        for it in items:
            if is_snoozed(it, snoozes, today):
                h.snoozed += 1
                h.snoozed_late += it.level == LATE
            else:
                shown.append(it)
        setattr(h, name, _sorted(shown))
    return h


# --------------------------------------------------------------------------- this PC, and snoozes (1.10)

PC_KINDS = ("backup", "disk", "popup")   # about this PC, not the business: their snoozes stay in its settings


def pc_notice(text: str, kind: str, late: bool = True, state: str = "") -> Item:
    """A Reminder about this PC (the drive almost full, the receipt pop-up not working): no tab, no figures. `state`:
    a snoozed one comes back when it changes."""
    return Item(text, "", LATE if late else SOON, kind=kind, state=state)


SNOOZE_CHOICES = (("1 day", 1), ("1 week", 7))


def read_snoozes(text: str) -> dict[str, dict]:
    """Company.home_snoozes: {item key: {"until": ISO date, "fp": fingerprint}}. Anything unreadable is no snooze."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(data, dict) \
        else {}


def is_snoozed(it: Item, snoozes: dict[str, dict], today: date) -> bool:
    s = snoozes.get(it.key)
    if not s or not it.kind:
        return False
    try:
        until = date.fromisoformat(str(s.get("until", "")))
    except ValueError:
        return False
    return today < until and s.get("fp") == it.fingerprint


def snooze(text: str, it: Item, until: date, today: date) -> str:
    """The new Company.home_snoozes with `it` hidden until `until` (ended ones dropped)."""
    data = {k: v for k, v in read_snoozes(text).items() if str(v.get("until", "")) > today.isoformat()}
    data[it.key] = {"until": until.isoformat(), "fp": it.fingerprint}
    return json.dumps(data, sort_keys=True)
