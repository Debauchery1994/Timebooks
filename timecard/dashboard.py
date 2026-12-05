"""Dashboard (1.7): money in and out over time, and who worked, for the Dashboard tab.

Money, for a day, week, month or the workbook's year:
  * revenue = sales before tax (Sales tab); the sales tax collected is the state's money, so it's shown apart
  * expenses = approved expenses (drafts don't count), less what was paid to the state for sales tax
  * payroll = gross pay on the checks written (voided checks don't count), by check date. Paychecks aren't expenses,
    so nothing is counted twice; vendor checks are already expenses
  * profit = revenue - expenses - payroll (cash basis, like the rest of the books)

People, for the same range: days and hours worked, paid time off, and missed days (Sick, Unpaid leave, No call no
show). Hours are calc.day_hours, as pay and the Year Log count them. Full weeks (1.7, owner): a workweek (Company
Settings' week start) is full when the person worked at least their Employee.full_week_hours (36 unless changed) in
it. Counted over the whole workweeks that touch the range and are over (this week counts once it ends), and only
weeks with something on the person's time card, so weeks before they started don't count against them.

The chart's bars: Year -> its 12 months, Month -> its days, Week -> its 7 days, Day -> the 14 days up to that day.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from .calc import ZERO
from . import calc, sales

if TYPE_CHECKING:
    from .storage import TimecardBook

RANGES = ("Day", "Week", "Month", "Year")
DAY_VIEW_DAYS = 14
MISSED_TYPES = ("Sick", calc.UNPAID_LEAVE, calc.NO_SHOW)


@dataclass
class Money:
    """Money in and out over start..end."""
    start: date
    end: date
    label: str = ""
    revenue: Decimal = ZERO
    expenses: Decimal = ZERO
    payroll: Decimal = ZERO
    sales_tax: Decimal = ZERO
    sales_count: int = 0

    @property
    def costs(self) -> Decimal:
        return self.expenses + self.payroll

    @property
    def profit(self) -> Decimal:
        return self.revenue - self.costs


@dataclass
class PersonDays:
    employee_id: str
    name: str
    days_worked: int = 0
    hours: Decimal = ZERO
    time_off_days: int = 0                                    # PTO / Holiday
    missed: dict[str, int] = field(default_factory=dict)      # Sick / Unpaid leave / No call no show -> days
    full_week_hours: Decimal = Decimal("36")
    weeks: int = 0                  # finished workweeks with time card days
    full_weeks: int = 0             # ... of them with at least full_week_hours worked
    week_hours: Decimal = ZERO      # hours worked in those weeks (for the average)

    @property
    def missed_days(self) -> int:
        return sum(self.missed.values())

    @property
    def avg_week_hours(self) -> Decimal:
        return calc.money(self.week_hours / self.weeks) if self.weeks else ZERO

    @property
    def full_pct(self) -> int:
        return round(100 * self.full_weeks / self.weeks) if self.weeks else 0


def anchor_date(book: "TimecardBook") -> date:
    """Where the dashboard starts: today when it's in the workbook's year, else Dec 31."""
    return sales.default_sale_date(book.company.year)


def range_for(kind: str, anchor: date, book: "TimecardBook") -> tuple[date, date]:
    """The day, week (per Company Settings' week start), month or year holding `anchor`, kept inside the
    workbook's year."""
    year = book.company.year
    if kind == "Day":
        start = end = anchor
    elif kind == "Week":
        start = calc.week_start_for(anchor, book.company.week_start)
        end = start + timedelta(days=6)
    elif kind == "Month":
        start = anchor.replace(day=1)
        end = anchor.replace(day=calendar.monthrange(anchor.year, anchor.month)[1])
    else:
        start, end = date(year, 1, 1), date(year, 12, 31)
    return max(start, date(year, 1, 1)), min(end, date(year, 12, 31))


def step(kind: str, anchor: date, n: int, book: "TimecardBook") -> date:
    """`anchor` moved by n days / weeks / months (a year can't move: one workbook is one year), kept in the year."""
    if kind == "Day":
        d = anchor + timedelta(days=n)
    elif kind == "Week":
        d = anchor + timedelta(weeks=n)
    elif kind == "Month":
        m = anchor.month - 1 + n
        y, m = anchor.year + m // 12, m % 12 + 1
        d = date(y, m, min(anchor.day, calendar.monthrange(y, m)[1]))
    else:
        d = anchor
    year = book.company.year
    return min(max(d, date(year, 1, 1)), date(year, 12, 31))


def range_label(kind: str, start: date, end: date) -> str:
    if kind == "Day":
        return f"{start:%A %m/%d/%Y}"
    if kind == "Week":
        return f"Week of {start:%m/%d} - {end:%m/%d/%Y}"
    if kind == "Month":
        return f"{start:%B %Y}"
    return str(start.year)


def money_between(book: "TimecardBook", start: date, end: date, label: str = "") -> Money:
    m = Money(start, end, label)
    for s in book.sales:
        if start <= s.sale_date <= end:
            m.revenue += s.amount
            m.sales_tax += s.sales_tax
            m.sales_count += 1
    for e in book.expenses:
        if e.status != "Draft" and start <= e.expense_date <= end:
            m.expenses += e.amount - sales.tax_paid(e)
    for r in book.payroll:
        if not r.voided and start <= r.check_date <= end:
            m.payroll += r.gross_pay
    return m


def bars(book: "TimecardBook", kind: str, anchor: date) -> list[Money]:
    """The chart's bars for the range (see the module docstring)."""
    start, end = range_for(kind, anchor, book)
    if kind == "Year":
        return [money_between(book, date(start.year, mo, 1),
                              date(start.year, mo, calendar.monthrange(start.year, mo)[1]), calendar.month_abbr[mo])
                for mo in range(1, 13)]
    if kind == "Day":
        start = max(end - timedelta(days=DAY_VIEW_DAYS - 1), date(book.company.year, 1, 1))
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return [money_between(book, d, d, f"{d:%a} {d.day}" if kind == "Week" else str(d.day)) for d in days]


def workweeks(book: "TimecardBook", start: date, end: date, today: date | None = None) -> list[tuple[date, date]]:
    """The whole workweeks touching start..end that are over by `today`."""
    today = today or date.today()
    ws = calc.week_start_for(start, book.company.week_start)
    out = []
    while ws <= end:
        we = ws + timedelta(days=6)
        if we < today:
            out.append((ws, we))
        ws += timedelta(days=7)
    return out


def people(book: "TimecardBook", start: date, end: date, include_former: bool = False,
           today: date | None = None) -> list[PersonDays]:
    """Days and hours worked, time off, missed days and full weeks per person in start..end (owners don't clock in:
    left out)."""
    rows: dict[str, PersonDays] = {}
    for emp in sorted(book.employees.values(), key=lambda e: e.display_name.lower()):
        if calc.is_owner(emp) or not (emp.active or include_former):
            continue
        rows[emp.employee_id] = PersonDays(emp.employee_id, emp.display_name, full_week_hours=emp.full_week_hours)
    weeks = workweeks(book, start, end, today)
    if weeks:
        first, last = weeks[0][0], weeks[-1][1]
        by_week: dict[tuple[str, date], list] = {}
        for (eid, d), e in book.entries.items():
            if eid in rows and first <= d <= last:
                ws = calc.week_start_for(d, book.company.week_start)
                by_week.setdefault((eid, ws), []).append(e)
        for (eid, _ws), entries in by_week.items():
            row = rows[eid]
            hours = sum((calc.day_hours(e) for e in entries), ZERO)
            row.weeks += 1
            row.week_hours += hours
            row.full_weeks += hours >= row.full_week_hours
    for (eid, d), e in book.entries.items():
        row = rows.get(eid)
        if row is None or not start <= d <= end:
            continue
        kind = calc.hours_type(e)
        worked = calc.day_hours(e)
        if worked > 0:
            row.days_worked += 1
            row.hours += worked
        if kind in ("PTO", "Holiday"):
            row.time_off_days += 1
        elif kind in MISSED_TYPES:
            row.missed[kind] = row.missed.get(kind, 0) + 1
    return list(rows.values())
