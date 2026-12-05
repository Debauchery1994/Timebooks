"""1.7: Unpaid leave and No call no show day types, and the salaried unpaid-day rule (owner, 2026-12-04)."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path

from timecard import calc
from timecard.models import Company, Employee, HoursSummary, TimeEntry
from timecard.storage import TimecardBook

D = Decimal
MON = date(2026, 11, 2)   # a Monday


def _days(kind: str, first: date, n: int, eid: str = "E1") -> list[TimeEntry]:
    return [TimeEntry(first + timedelta(days=i), eid, hours_type=kind) for i in range(n)]


class DayTypeTests(unittest.TestCase):
    def test_new_types_are_zero_hour_days(self):
        for kind in (calc.UNPAID_LEAVE, calc.NO_SHOW):
            e = TimeEntry(MON, "E1", in1=time(8), out1=time(17), hours_type=kind)
            self.assertEqual((calc.hours_type(e), calc.entry_hours(e), calc.day_hours(e), calc.leave_hours(e)),
                             (kind, D("0"), D("0"), D("0")))
            self.assertTrue(calc.is_zero_day(e))
            self.assertFalse(calc.is_leave(e))
            self.assertFalse(calc.is_closed(e))

    def test_time_off_counts_only_typed_hours(self):
        # a Sick day with clock times left on it pays nothing unless hours are typed in (1.7)
        e = TimeEntry(MON, "E1", in1=time(8), out1=time(16), hours_type="Sick")
        self.assertEqual((calc.leave_hours(e), calc.day_hours(e)), (D("0"), D("0")))
        e.salary_hours = D("4")
        self.assertEqual(calc.leave_hours(e), D("4.00"))
        c = Company(year=2026, sick_paid=True)
        h = calc.summarize_hours([TimeEntry(MON, "E1", in1=time(8), out1=time(16), hours_type="Sick")], c, MON,
                                 MON + timedelta(days=6))
        self.assertEqual((h.regular, h.paid_leave), (D("0"), D("0")))

    def test_they_round_trip_through_the_workbook(self):
        with tempfile.TemporaryDirectory() as d:
            b = TimecardBook.new(Company(year=2026))
            b.employees["E1"] = Employee("E1", "A", "B")
            b.set_entry(TimeEntry(MON, "E1", hours_type=calc.NO_SHOW))
            b.set_entry(TimeEntry(MON + timedelta(days=1), "E1", hours_type=calc.UNPAID_LEAVE))
            b.save(Path(d) / "b.xlsx")
            got = TimecardBook.load(Path(d) / "b.xlsx").entries_for("E1", MON, MON + timedelta(days=1))
            self.assertEqual([calc.hours_type(e) for e in got], [calc.NO_SHOW, calc.UNPAID_LEAVE])


class UnpaidDaysTests(unittest.TestCase):
    WEEK = (MON, MON + timedelta(days=6))

    def test_each_unpaid_working_day_counts(self):
        for n in range(6):
            self.assertEqual(calc.unpaid_salary_days(_days(calc.UNPAID_LEAVE, MON, n), *self.WEEK), (n, 5))

    def test_weekends_dont_count(self):
        sat = MON + timedelta(days=5)
        self.assertEqual(calc.unpaid_salary_days(_days(calc.UNPAID_LEAVE, sat, 2), *self.WEEK), (0, 5))

    def test_no_call_no_show_and_other_days_off_dont_count(self):
        days = _days(calc.NO_SHOW, MON, 2) + [TimeEntry(MON + timedelta(days=2), "E1", hours_type="PTO"),
                                             TimeEntry(MON + timedelta(days=3), "E1", hours_type="Sick")]
        self.assertEqual(calc.unpaid_salary_days(days, *self.WEEK), (0, 5))

    def test_only_days_in_the_period(self):
        # biweekly: 3 unpaid days in the period, 2 more after it
        days = _days(calc.UNPAID_LEAVE, MON + timedelta(days=9), 5)   # Wed 11/11 .. Sun 11/15 (Thu/Fri/Sat/Sun)
        self.assertEqual(calc.unpaid_salary_days(days, MON, MON + timedelta(days=13)), (3, 10))
        self.assertEqual(calc.unpaid_salary_days(days, MON, MON + timedelta(days=10)), (2, 9))


class SalaryCheckTests(unittest.TestCase):
    def _check(self, unpaid):
        c = Company(year=2026, pay_period="Biweekly")
        emp = Employee("E1", "A", "B", pay_type="Salary", pay_rate=2000.0, salary_basis="Per Period")
        return calc.compute_payroll(emp, HoursSummary(), c, check_number=1, check_date=MON, period_start=MON,
                                    period_end=MON + timedelta(days=13), unpaid_days=unpaid)

    def test_salary_loses_the_unpaid_share(self):
        self.assertEqual(self._check((0, 10)).gross_pay, D("2000.00"))
        self.assertEqual(self._check((1, 10)).gross_pay, D("1800.00"))
        self.assertEqual(self._check((5, 10)).gross_pay, D("1000.00"))
        self.assertEqual(self._check((3, 14)).gross_pay, D("1571.43"))   # 2000 x 11/14, to the cent
        self.assertEqual(self._check((10, 10)).gross_pay, D("0.00"))

    def test_weekly_four_of_five_unpaid_pays_a_fifth(self):
        self.assertEqual(self._check((4, 5)).gross_pay, D("400.00"))

    def test_hourly_pay_ignores_it(self):
        c = Company(year=2026)
        emp = Employee("E1", "A", "B", pay_type="Hourly", pay_rate=20.0)
        r = calc.compute_payroll(emp, HoursSummary(regular=D("10")), c, check_number=1, check_date=MON,
                                 period_start=MON, period_end=MON + timedelta(days=6), unpaid_days=(5, 5))
        self.assertEqual(r.gross_pay, D("200.00"))


if __name__ == "__main__":
    unittest.main()
