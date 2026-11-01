"""1.6: the year-end checklist's steps and statuses."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from timecard import money, paths, yearend
from timecard.models import Account, Company
from timecard.storage import TimecardBook


class YearEndTests(unittest.TestCase):
    def test_steps_follow_the_workbook(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            b = TimecardBook.new(Company(company_name="Shop", year=2026))
            b.accounts["A01"] = Account("A01", "Checking", opening_balance=Decimal("100"))
            b.save(Path(d) / paths.workbook_filename("Shop", 2026))
            steps = {s.key: s for s in yearend.steps(b)}
            self.assertEqual([s.key for s in yearend.steps(b)],
                             ["reconcile", "close", "statements", "next_year", "backup"])
            self.assertFalse(any(s.done for s in steps.values()))
            self.assertIn("Checking: not reconciled", steps["reconcile"].detail)

            money.finish(b, "A01", date(2026, 12, 31), Decimal("100"), [])
            b.company.closed_through = "2026-12-31"
            TimecardBook.new(Company(company_name="Shop", year=2027)).save(yearend.next_year_file(b))
            steps = {s.key: s for s in yearend.steps(b, "2027-01-03T10:00:00", "01/02/2027")}
            self.assertTrue(all(s.done for s in steps.values()), [(s.key, s.detail) for s in steps.values()])
            # a backup made before the year ended doesn't count
            self.assertFalse({s.key: s for s in yearend.steps(b, "2026-12-30T10:00:00")}["backup"].done)
