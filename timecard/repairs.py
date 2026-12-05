"""Repair orders (1.6): each job for a customer, which is also the sale (customers pay at pickup) and where
flat-rate mechanics' book hours come from.

  * book_hours: what a mechanic's flat-rate pay is worked out from (book hours on repair orders dated in the period)
  * sales tax: a % filled in on each sale, charged on its parts and/or labor (0 = not taxed); a new sale starts with
    the Company Settings rate and items - confirm with a tax professional
  * job cost: parts and sublets bought for the job (expenses tagged with the repair order) and, for flat-rate
    mechanics, what their book hours on it paid them

Sales don't change account balances: card and cash takings reach the bank in batches, recorded as deposits under
Money In / Out, so nothing is counted twice.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from .calc import ZERO
from . import calc
from .models import Company, RepairOrder

if TYPE_CHECKING:
    from .storage import TimecardBook

PAID_BY = ("Card", "Cash", "Check", "Other")


def next_ro_id(items: list[RepairOrder]) -> str:
    nums = [int(r.ro_id[1:]) for r in items if r.ro_id[1:].isdigit()]
    return f"J{max(nums, default=0) + 1:04d}"


def tax_on(rate: Decimal, labor: Decimal, parts: Decimal, on_parts: bool, on_labor: bool) -> Decimal:
    """Tax at `rate` % on what this sale is taxed on (parts and/or labor)."""
    base = (parts if on_parts else ZERO) + (labor if on_labor else ZERO)
    return calc.money(base * (rate or ZERO) / 100)


def sales_tax(company: Company, labor: Decimal, parts: Decimal) -> Decimal:
    """Tax at the Company Settings rate and items (the starting point for a new sale)."""
    return tax_on(Decimal(str(company.sales_tax_rate or 0)), labor, parts, company.tax_parts, company.tax_labor)


def default_tax(company: Company) -> tuple[Decimal, bool, bool]:
    """(rate, on parts, on labor) a new repair order starts with."""
    return Decimal(str(company.sales_tax_rate or 0)), company.tax_parts, company.tax_labor


def book_hours(book: "TimecardBook", employee_id: str, start: date, end: date) -> Decimal:
    """The mechanic's book hours on repair orders dated start..end (inclusive)."""
    return calc.money(sum((h for ro in book.repair_orders if start <= ro.ro_date <= end
                           for eid, h in ro.lines if eid == employee_id), ZERO))


def pto_hours(book: "TimecardBook", employee_id: str, start: date, end: date) -> Decimal:
    """PTO hours marked on the Time Card start..end (what a flat-rate worker's negotiated PTO rate pays)."""
    return calc.money(sum((calc.leave_hours(e) for (eid, d), e in book.entries.items()
                           if eid == employee_id and start <= d <= end and calc.hours_type(e) == "PTO"), ZERO))


@dataclass
class JobCost:
    brought_in: Decimal      # labor + parts charged (not the sales tax: that's owed to the state)
    parts_cost: Decimal      # expenses tagged with this repair order
    labor_cost: Decimal      # flat-rate mechanics' book hours on it x their flat rate

    @property
    def profit(self) -> Decimal:
        return self.brought_in - self.parts_cost - self.labor_cost


def job_cost(book: "TimecardBook", ro: RepairOrder) -> JobCost:
    parts = sum((e.amount for e in book.expenses if e.ro_id == ro.ro_id and e.status != "Draft"), ZERO)
    labor = ZERO
    for eid, hrs in ro.lines:
        emp = book.employees.get(eid)
        if emp is not None and calc.is_flat_rate(emp):
            labor += calc.money(hrs * emp.pay_rate)
    return JobCost(ro.labor + ro.parts, calc.money(parts), calc.money(labor))


def customers(book: "TimecardBook") -> list[str]:
    """Customer names already used, for the picker."""
    return sorted({ro.customer for ro in book.repair_orders if ro.customer}, key=str.lower)
