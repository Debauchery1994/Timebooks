"""1.6: flat-rate workers (paid book hours on repair orders), PTO at a negotiated rate, repair orders, sales tax."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date, time
from decimal import Decimal
from pathlib import Path

from timecard import calc, repairs
from timecard.models import Company, Employee, Expense, RepairOrder, TimeEntry
from timecard.storage import TimecardBook

D = Decimal
WEEK = (date(2026, 10, 26), date(2026, 11, 1))


def _book() -> TimecardBook:
    b = TimecardBook.new(Company(company_name="Shop", year=2026, overtime_enabled=True, sales_tax_rate=7.0,
                                 pto_paid=True, sick_paid=True))
    b.upsert_employee(Employee("E1", "Mo", "Flat", pay_type="Flat rate", pay_rate=D("30"), pto_rate=D("20")))
    b.upsert_employee(Employee("E2", "Hal", "Hourly", pay_rate=D("25")))
    for i, d in enumerate((date(2026, 10, 26), date(2026, 10, 27), date(2026, 10, 28), date(2026, 10, 29),
                           date(2026, 10, 30), date(2026, 10, 31))):
        for eid in ("E1", "E2"):
            b.entries[(eid, d)] = TimeEntry(d, eid, time(7), time(16))          # 9 clock hours a day, 54 a week
    b.entries[("E1", date(2026, 10, 30))] = TimeEntry(date(2026, 10, 30), "E1", salary_hours=D("8"), hours_type="PTO")
    b.entries[("E1", date(2026, 10, 31))] = TimeEntry(date(2026, 10, 31), "E1", salary_hours=D("8"), hours_type="Sick")
    b.repair_orders += [
        RepairOrder("J0001", date(2026, 10, 27), "1001", "Ann Lee", "2014 Civic", D("300"), D("120"),
                    lines=[("E1", D("2.5")), ("E2", D("1.0"))]),
        RepairOrder("J0002", date(2026, 10, 29), "1002", "Bob Ray", "2019 F-150", D("900"), D("450"),
                    lines=[("E1", D("7.5"))]),
        RepairOrder("J0003", date(2026, 11, 3), "1003", "Cy Ng", "2010 Camry", D("150"), D("0"),
                    lines=[("E1", D("1.5"))]),                                # next week: not this check
    ]
    return b


def _check(b: TimecardBook, eid: str):
    emp = b.employees[eid]
    entries = b.entries_for(eid, *WEEK)
    return calc.compute_payroll(emp, calc.summarize_hours(entries, b.company, *WEEK), b.company, check_number=1,
                                check_date=WEEK[1], period_start=WEEK[0], period_end=WEEK[1],
                                book_hours=repairs.book_hours(b, eid, *WEEK) if calc.is_flat_rate(emp) else D("0"),
                                pto_hours=repairs.pto_hours(b, eid, *WEEK) if calc.is_flat_rate(emp) else D("0"))


class FlatRatePayTests(unittest.TestCase):
    def test_flat_rate_paid_for_book_hours_and_negotiated_pto_only(self) -> None:
        b = _book()
        self.assertEqual(repairs.book_hours(b, "E1", *WEEK), D("10.00"))     # 2.5 + 7.5; J0003 is next week
        r = _check(b, "E1")
        # 10 book hours x 30 = 300; 8 PTO hours x 20 = 160; the sick day, clock hours and overtime pay nothing
        self.assertEqual((r.regular_pay, r.overtime_pay, r.leave_pay, r.gross_pay), (D("300.00"), D("0.00"),
                                                                                    D("160.00"), D("460.00")))
        self.assertEqual((r.regular_hours, r.overtime_hours, r.leave_hours), (D("10.00"), D("0.00"), D("8.00")))
        b.employees["E1"].pto_rate = D("0")                                   # no PTO rate agreed: unpaid
        self.assertEqual(_check(b, "E1").gross_pay, D("300.00"))

    def test_hourly_pay_is_unchanged(self) -> None:
        r = _check(_book(), "E2")
        # 54 clock hours: 40 regular x 25 + 14 overtime x 37.50 = 1000 + 525
        self.assertEqual((r.regular_pay, r.overtime_pay, r.gross_pay), (D("1000.00"), D("525.00"), D("1525.00")))

    def test_job_cost_sales_tax_and_saving(self) -> None:
        b = _book()
        self.assertEqual(repairs.sales_tax(b.company, D("300"), D("120")), D("8.40"))   # parts only, 7%
        b.company.tax_labor = True
        self.assertEqual(repairs.sales_tax(b.company, D("300"), D("120")), D("29.40"))
        b.expenses.append(Expense("X0001", date(2026, 10, 27), "Napa", "Parts", D("70"), ro_id="J0001"))
        jc = repairs.job_cost(b, b.repair_orders[0])
        # brought in 420; parts 70; Mo's 2.5 book hours x 30 = 75 (Hal is hourly: paid by the clock, not per job)
        self.assertEqual((jc.brought_in, jc.parts_cost, jc.labor_cost, jc.profit),
                         (D("420"), D("70.00"), D("75.00"), D("275.00")))
        with tempfile.TemporaryDirectory() as d:
            b.save(Path(d) / "b.xlsx")
            again = TimecardBook.load(Path(d) / "b.xlsx")
        mo = again.employees["E1"]
        self.assertEqual((mo.pay_type, mo.pay_rate, mo.pto_rate), ("Flat rate", D("30.00"), D("20.00")))
        ro = again.repair_orders[0]
        self.assertEqual((ro.ro_number, ro.customer, ro.labor, ro.lines), ("1001", "Ann Lee", D("300.00"),
                                                                           [("E1", D("2.50")), ("E2", D("1.00"))]))
        self.assertEqual(again.expenses[0].ro_id, "J0001")
        self.assertEqual(repairs.customers(again), ["Ann Lee", "Bob Ray", "Cy Ng"])

    def test_book_hours_on_a_repair_order_keep_a_person_from_being_deleted(self) -> None:
        b = _book()
        self.assertEqual(b.employee_records("E1")["repair orders"], 3)
        with self.assertRaises(ValueError):
            b.remove_employee("E1")

    def test_each_sale_has_its_own_tax_percent(self) -> None:
        b = _book()
        self.assertEqual(repairs.default_tax(b.company), (D("7.0"), True, False))
        self.assertEqual(repairs.tax_on(D("6.25"), D("300"), D("120"), True, True), D("26.25"))   # 6.25% of 420
        self.assertEqual(repairs.tax_on(D("6.25"), D("300"), D("120"), False, True), D("18.75"))  # labor only
        self.assertEqual(repairs.tax_on(D("0"), D("300"), D("120"), True, True), D("0.00"))       # not taxed
        ro = b.repair_orders[1]
        ro.tax_rate, ro.tax_parts, ro.tax_labor, ro.sales_tax = D("6.25"), False, True, D("56.25")
        with tempfile.TemporaryDirectory() as d:
            b.save(Path(d) / "b.xlsx")
            again = TimecardBook.load(Path(d) / "b.xlsx").repair_orders
        self.assertEqual((again[1].tax_rate, again[1].tax_parts, again[1].tax_labor, again[1].sales_tax),
                         (D("6.25"), False, True, D("56.25")))
        self.assertEqual((again[0].tax_rate, again[0].tax_parts, again[0].tax_labor), (D("0"), True, False))
