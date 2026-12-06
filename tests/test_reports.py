"""1.8: the profit & loss report (reports.py); same rules as the Dashboard."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from timecard import dashboard, reports, sales
from timecard.models import Expense
from test_dashboard import _book

D = Decimal


class ProfitLossTests(unittest.TestCase):
    def setUp(self):
        self.b = _book()
        # a split expense: part supplies, part paid to the state for sales tax
        self.b.expenses.append(Expense("X4", date(2026, 11, 20), "Mixed", "Split", D("50"),
                                       splits=[("Rent", D("40")), (sales.TAX_CATEGORY, D("10"))]))

    def test_month(self):
        r = reports.profit_loss(self.b, "Month", 11)
        self.assertEqual((r.start, r.end), (date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual((r.income, r.sales_count, r.sales_tax), (D("451.00"), 2, D("26.25")))
        # draft left out; sales tax paid (whole expense and the split's part) left out; largest first
        self.assertEqual(r.categories, [("Supplies", D("75")), ("Rent", D("40"))])
        self.assertEqual((r.expenses, r.payroll, r.profit), (D("115"), D("400.00"), D("-64.00")))
        self.assertEqual(r.months, [])   # a month has no month-by-month table

    def test_agrees_with_the_dashboard(self):
        for kind, n in (("Month", 11), ("Quarter", 4), ("Quarter", 1), ("Year", 1)):
            r = reports.profit_loss(self.b, kind, n)
            m = dashboard.money_between(self.b, r.start, r.end)
            self.assertEqual((r.income, r.expenses, r.payroll, r.profit),
                             (m.revenue, m.expenses, m.payroll, m.profit), (kind, n))

    def test_year_has_twelve_months_that_add_up(self):
        r = reports.profit_loss(self.b, "Year", 1)
        self.assertEqual(len(r.months), 12)
        self.assertEqual(sum((mo.profit for mo in r.months), D(0)), r.profit)
        self.assertEqual(r.months[2].revenue, D("50.00"))   # March

    def test_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = reports.render_profit_loss(self.b, Path(tmp) / "pl.pdf", "Year", 1)
            self.assertTrue(out.is_file())
            self.assertGreater(out.stat().st_size, 1000)
            out = reports.render_profit_loss(self.b, Path(tmp) / "empty.pdf", "Month", 1)   # nothing in January
            self.assertTrue(out.is_file())


if __name__ == "__main__":
    unittest.main()
