"""1.6: PTO balances (yearly allowance after a waiting period, reset each Jan 1)."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from timecard import pto
from timecard.models import Company, Employee, TimeEntry
from timecard.storage import TimecardBook

D = Decimal


def _book() -> TimecardBook:
    b = TimecardBook.new(Company(company_name="Shop", year=2026, pto_hours=8))
    week = D("40")
    b.upsert_employee(Employee("E1", "Sam", "Veteran", hire_date=date(2020, 5, 4), pto_allowance_hours=week))
    b.upsert_employee(Employee("E2", "Ann", "Midyear", hire_date=date(2025, 7, 15), pto_allowance_hours=D("24.5")))
    b.upsert_employee(Employee("E3", "Joe", "New", hire_date=date(2026, 3, 1), pto_allowance_hours=week))
    b.upsert_employee(Employee("E4", "Kim", "Nodate", pto_allowance_hours=week))
    b.upsert_employee(Employee("E5", "Lee", "Nopto", hire_date=date(2020, 5, 4)))   # not everyone gets PTO
    for d in (date(2026, 2, 2), date(2026, 2, 3)):
        b.entries[("E1", d)] = TimeEntry(d, "E1", salary_hours=D("8"), hours_type="PTO")
    b.entries[("E1", date(2026, 4, 6))] = TimeEntry(date(2026, 4, 6), "E1", salary_hours=D("8"), hours_type="Sick")
    b.entries[("E1", date(2025, 12, 29))] = TimeEntry(date(2025, 12, 29), "E1", salary_hours=D("8"), hours_type="PTO")
    return b


class PtoTests(unittest.TestCase):
    def test_balances(self) -> None:
        b = _book()
        sam = pto.balance(b, b.employees["E1"])
        self.assertEqual((sam.allowance, sam.used, sam.left), (D("40.00"), D("16.00"), D("24.00")))   # Sick not PTO
        ann = pto.balance(b, b.employees["E2"])
        self.assertEqual((ann.allowance, ann.starts), (D("24.50"), date(2026, 7, 15)))   # first year ends mid-2026
        joe = pto.balance(b, b.employees["E3"])
        self.assertEqual((joe.allowance, joe.starts), (D("0"), date(2027, 3, 1)))
        self.assertIn("starts 03/01/2027", pto.describe(b, b.employees["E3"]))
        self.assertIn("hire date", pto.describe(b, b.employees["E4"]))
        self.assertEqual(pto.describe(b, b.employees["E1"]), "PTO 2026: 40.00 h, used 16.00, left 24.00")
        self.assertIsNone(pto.balance(b, b.employees["E5"]))     # no hours a year: no PTO, whatever the hire date
        self.assertEqual(pto.describe(b, b.employees["E5"]), "")
        self.assertEqual(pto.eligible_from(Employee("X", "a", "b", hire_date=date(2024, 1, 31)),
                                           Company(pto_waiting_months=1)), date(2024, 2, 29))

    def test_hire_date_and_settings_are_saved(self) -> None:
        b = _book()
        with tempfile.TemporaryDirectory() as d:
            b.save(Path(d) / "b.xlsx")
            again = TimecardBook.load(Path(d) / "b.xlsx")
        self.assertEqual(again.employees["E2"].hire_date, date(2025, 7, 15))
        self.assertEqual(again.company.pto_waiting_months, 12)
        self.assertEqual([again.employees[k].pto_allowance_hours for k in ("E1", "E2", "E5")],
                         [D("40.00"), D("24.50"), D("0.00")])
        self.assertEqual(pto.balance(again, again.employees["E1"]).left, D("24.00"))
