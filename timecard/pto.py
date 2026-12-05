"""PTO balances (1.6): a yearly allowance of paid time off, given each January 1 once a person is past the waiting
period (the shop's rule: one week a year after the first year), with nothing carried over.

The hours are set per person (Employee.pto_allowance_hours, on the Employees tab): not everyone gets PTO, and 0
means that person doesn't. Used = the PTO days marked on the Time Card in the workbook's year (Holiday and Sick days
don't count). Left can go below zero: the Time Card still allows it and the balance shows it, so the owner decides.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from .calc import ZERO
from . import calc
from .models import Company, Employee

if TYPE_CHECKING:
    from .storage import TimecardBook


@dataclass
class Balance:
    allowance: Decimal
    used: Decimal
    starts: date | None      # when the person becomes eligible (None = no hire date on file)

    @property
    def left(self) -> Decimal:
        return self.allowance - self.used


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):   # Jan 31 + 1 month -> Feb 28/29
        try:
            return date(year, month, day)
        except ValueError:
            continue
    return date(year, month, 28)


def eligible_from(emp: Employee, company: Company) -> date | None:
    if emp.hire_date is None:
        return None
    return _add_months(emp.hire_date, max(int(company.pto_waiting_months or 0), 0))


def balance(book: "TimecardBook", emp: Employee) -> Balance | None:
    """The person's PTO for the workbook's year, or None when they don't get PTO. The full allowance counts from the
    year their waiting period ends (it's given each January 1 after that)."""
    company = book.company
    if emp.pto_allowance_hours <= 0:
        return None
    year = company.year
    starts = eligible_from(emp, company)
    allowance = calc.money(emp.pto_allowance_hours) if starts is not None and \
        starts <= date(year, 12, 31) else ZERO
    used = sum((calc.leave_hours(e) for (eid, d), e in book.entries.items()
                if eid == emp.employee_id and d.year == year and calc.hours_type(e) == "PTO"), ZERO)
    return Balance(allowance, calc.money(used), starts)


def describe(book: "TimecardBook", emp: Employee) -> str:
    """e.g. "PTO 2026: 40.00 h, used 8.00, left 32.00" ("" when the person doesn't get PTO)."""
    b = balance(book, emp)
    if b is None:
        return ""
    year = book.company.year
    if b.starts is None:
        return f"PTO {year}: add the hire date to work it out"
    if b.starts > date(year, 12, 31):
        return f"PTO starts {b.starts:%m/%d/%Y}" + (f" (used {b.used:.2f} h)" if b.used else "")
    return f"PTO {year}: {b.allowance:.2f} h, used {b.used:.2f}, left {b.left:.2f}"
