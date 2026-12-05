"""1.7: the Dashboard's money and people figures."""
from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal

from timecard import calc, dashboard, sales
from timecard.models import Company, Employee, Expense, PayrollRecord, Sale, TimeEntry
from timecard.storage import TimecardBook

D = Decimal


def _book() -> TimecardBook:
    b = TimecardBook.new(Company(company_name="Shop", year=2026, use_sales=True, use_expenses=True))
    b.sales += [Sale("S1", date(2026, 11, 9), "I1", "Ann", D("351.00"), D("337.50"), D("20.25"), "Check"),
                Sale("S2", date(2026, 11, 10), "I2", "Bob", D("100.00"), D("100.00"), D("6.00"), "Card"),
                Sale("S3", date(2026, 3, 2), "I3", "Cy", D("50.00"), D("0"), D("0"), "Cash")]
    b.expenses += [Expense("X1", date(2026, 11, 9), "Parts House", "Supplies", D("75")),
                   Expense("X2", date(2026, 11, 9), "Draft scan", "Supplies", D("999"), status="Draft"),
                   Expense("X3", date(2026, 11, 12), "State", sales.TAX_CATEGORY, D("26.25"))]
    b.payroll += [PayrollRecord(check_number=1001, check_date=date(2026, 11, 13), period_start=date(2026, 11, 2),
                                period_end=date(2026, 11, 8), employee_id="E1", employee_name="A B",
                                gross_pay=D("400.00"), net_pay=D("400.00")),
                  PayrollRecord(check_number=1002, check_date=date(2026, 11, 13), period_start=date(2026, 11, 2),
                                period_end=date(2026, 11, 8), employee_id="E2", employee_name="C D",
                                gross_pay=D("300.00"), net_pay=D("300.00"), voided=True)]
    return b


class MoneyTests(unittest.TestCase):
    def test_week(self):
        b = _book()
        start, end = dashboard.range_for("Week", date(2026, 11, 11), b)
        self.assertEqual((start, end), (date(2026, 11, 9), date(2026, 11, 15)))   # Monday week start
        m = dashboard.money_between(b, start, end)
        # revenue before tax; draft and sales-tax payment left out of expenses; voided check left out of payroll
        self.assertEqual((m.revenue, m.sales_tax, m.sales_count), (D("451.00"), D("26.25"), 2))
        self.assertEqual((m.expenses, m.payroll, m.profit), (D("75"), D("400.00"), D("-24.00")))

    def test_year_bars_are_months_and_add_up(self):
        b = _book()
        bars = dashboard.bars(b, "Year", date(2026, 11, 11))
        self.assertEqual([x.label for x in bars][:3], ["Jan", "Feb", "Mar"])
        self.assertEqual(len(bars), 12)
        year = dashboard.money_between(b, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(sum((x.revenue for x in bars), D(0)), year.revenue)
        self.assertEqual(sum((x.profit for x in bars), D(0)), year.profit)

    def test_month_week_and_day_bars(self):
        b = _book()
        self.assertEqual(len(dashboard.bars(b, "Month", date(2026, 11, 11))), 30)
        week = dashboard.bars(b, "Week", date(2026, 11, 11))
        self.assertEqual([x.label for x in week][:2], ["Mon 9", "Tue 10"])
        day = dashboard.bars(b, "Day", date(2026, 11, 11))
        self.assertEqual((len(day), day[-1].start), (14, date(2026, 11, 11)))
        self.assertEqual(len(dashboard.bars(b, "Day", date(2026, 1, 3))), 3)   # never before Jan 1

    def test_stepping_stays_in_the_year(self):
        b = _book()
        self.assertEqual(dashboard.step("Month", date(2026, 1, 31), 1, b), date(2026, 2, 28))
        self.assertEqual(dashboard.step("Month", date(2026, 12, 15), 1, b), date(2026, 12, 31))
        self.assertEqual(dashboard.step("Day", date(2026, 1, 1), -1, b), date(2026, 1, 1))
        self.assertEqual(dashboard.range_for("Week", date(2026, 1, 1), b)[0], date(2026, 1, 1))   # week cut at Jan 1


class PeopleTests(unittest.TestCase):
    def test_days_hours_and_missed_days(self):
        from datetime import time
        b = _book()
        b.employees["E1"] = Employee("E1", "Ann", "Lee")
        b.employees["E9"] = Employee("E9", "Old", "Hand", active=False)
        b.employees["E0"] = Employee("E0", "Owen", "Er", pay_type="Owner")
        for d, kw in ((2, dict(in1=time(8), out1=time(16, 30))), (3, dict(in1=time(8), out1=time(12))),
                      (4, dict(hours_type="PTO", salary_hours=D("8"))), (5, dict(hours_type="Sick")),
                      (6, dict(hours_type=calc.NO_SHOW)), (9, dict(hours_type=calc.UNPAID_LEAVE)),
                      (10, dict(hours_type="Closed"))):
            b.set_entry(TimeEntry(date(2026, 11, d), "E1", **kw))
        rows = dashboard.people(b, date(2026, 11, 1), date(2026, 11, 30))
        self.assertEqual([r.employee_id for r in rows], ["E1"])   # former and owners left out
        r = rows[0]
        self.assertEqual((r.days_worked, r.hours, r.time_off_days, r.missed_days), (2, D("12.50"), 1, 3))
        self.assertEqual(r.missed, {"Sick": 1, calc.NO_SHOW: 1, calc.UNPAID_LEAVE: 1})
        self.assertEqual(len(dashboard.people(b, date(2026, 11, 1), date(2026, 11, 30), include_former=True)), 2)


class FullWeekTests(unittest.TestCase):
    def test_full_weeks_and_average(self):
        from datetime import time, timedelta
        b = _book()
        b.employees["E1"] = Employee("E1", "Ann", "Lee")                                  # full week = 36 (default)
        b.employees["E2"] = Employee("E2", "Bo", "Ray", full_week_hours=D("30"))
        # week of 11/2: 5 x 8h = 40; week of 11/9: 4 x 8h = 32; week of 11/16: 1 x 8h (still going "today")
        for d in [2, 3, 4, 5, 6, 9, 10, 11, 12, 16]:
            for eid in ("E1", "E2"):
                b.set_entry(TimeEntry(date(2026, 11, d), eid, in1=time(8), out1=time(16)))
        today = date(2026, 11, 17)
        self.assertEqual(dashboard.workweeks(b, date(2026, 11, 1), date(2026, 11, 30), today),
                         [(date(2026, 10, 26), date(2026, 11, 1)), (date(2026, 11, 2), date(2026, 11, 8)),
                          (date(2026, 11, 9), date(2026, 11, 15))])
        rows = {r.employee_id: r for r in dashboard.people(b, date(2026, 11, 1), date(2026, 11, 30), today=today)}
        ann, bo = rows["E1"], rows["E2"]
        # the week of 10/26 has nothing on the time card: not counted; this week isn't over: not counted
        self.assertEqual((ann.weeks, ann.full_weeks, ann.full_pct, ann.avg_week_hours), (2, 1, 50, D("36.00")))
        self.assertEqual((bo.weeks, bo.full_weeks, bo.full_pct), (2, 2, 100))      # 32 >= 30
        self.assertEqual(ann.hours, D("80.00"))                                      # days in range still count

    def test_full_week_hours_round_trip_and_default(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            b = TimecardBook.new(Company(year=2026))
            b.employees["E1"] = Employee("E1", "Ann", "Lee", full_week_hours=D("32.5"))
            b.employees["E2"] = Employee("E2", "Bo", "Ray")
            b.save(Path(d) / "b.xlsx")
            got = TimecardBook.load(Path(d) / "b.xlsx").employees
            self.assertEqual((got["E1"].full_week_hours, got["E2"].full_week_hours), (D("32.50"), D("36.00")))


if __name__ == "__main__":
    unittest.main()
