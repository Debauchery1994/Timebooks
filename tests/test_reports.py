"""reports.py: profit & loss (1.8), spending and sales (1.9); same rules as the Dashboard."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from timecard import dashboard, reports, sales
from timecard.models import Expense, Sale, Vendor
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


class SpendingTests(unittest.TestCase):
    def setUp(self):
        self.b = _book()
        self.b.vendors["V1"] = Vendor("V1", "Parts House")
        self.b.expenses += [
            # split: Rent part counts, the sales-tax part doesn't; linked to nothing, typed name
            Expense("X4", date(2026, 11, 20), "  Landlord   LLC ", "Split", D("50"),
                    splits=[("Rent", D("40")), (sales.TAX_CATEGORY, D("10"))]),
            # typed differently but matches the Vendors list; linked by id with a stale name
            Expense("X5", date(2026, 11, 21), "parts house", "Tools", D("30")),
            Expense("X6", date(2026, 11, 22), "Old name", "Supplies", D("5"), vendor_id="V1"),
            Expense("X7", date(2026, 11, 23), "", "", D("12")),                       # no vendor, no category
            Expense("X8", date(2026, 3, 5), "Landlord LLC", "Rent", D("40")),
            Expense("X9", date(2026, 11, 24), "Zero", "Supplies", D("0")),            # nothing spent
        ]

    def test_month_by_category_and_vendor(self):
        r = reports.spending(self.b, "Month", 11)
        self.assertEqual([(c.name, c.amount, c.count) for c in r.categories],
                         [("Supplies", D("80"), 2), ("Rent", D("40"), 1), ("Tools", D("30"), 1),
                          ("Other", D("12"), 1)])
        self.assertEqual([(v.name, v.amount, v.count, v.detail, v.last) for v in r.vendors],
                         [("Parts House", D("110"), 3, "Supplies", date(2026, 11, 22)),
                          ("Landlord LLC", D("40"), 1, "Rent", date(2026, 11, 20)),
                          (reports.NO_VENDOR, D("12"), 1, "Other", date(2026, 11, 23))])
        self.assertEqual((r.total, r.count), (D("162"), 5))
        self.assertEqual(r.months, [])

    def test_totals_are_the_profit_and_loss_expenses(self):
        for kind, n in (("Month", 11), ("Month", 1), ("Quarter", 1), ("Quarter", 4), ("Year", 1)):
            r = reports.spending(self.b, kind, n)
            pl = reports.profit_loss(self.b, kind, n)
            self.assertEqual(r.total, pl.expenses, (kind, n))
            self.assertEqual(sum((v.amount for v in r.vendors), D(0)), r.total, (kind, n))
            self.assertEqual([(c.name, c.amount) for c in r.categories], pl.categories, (kind, n))

    def test_year_months_add_up(self):
        r = reports.spending(self.b, "Year", 1)
        self.assertEqual([mo.name for mo in r.months][:2], ["January", "February"])
        self.assertEqual(len(r.months), 12)
        self.assertEqual(sum((mo.amount for mo in r.months), D(0)), r.total)
        self.assertEqual((r.months[2].amount, r.months[2].count), (D("40"), 1))   # March
        self.assertEqual(sum(mo.count for mo in r.months), r.count)

    def test_split_into_one_category_twice_counts_once(self):
        self.b.expenses.append(Expense("X10", date(2026, 6, 1), "Shop", "Split", D("20"),
                                       splits=[("Supplies", D("15")), ("Supplies", D("5"))]))
        r = reports.spending(self.b, "Month", 6)
        self.assertEqual([(c.name, c.amount, c.count) for c in r.categories], [("Supplies", D("20"), 1)])
        self.assertEqual((r.vendors[0].count, r.count), (1, 1))

    def test_pdf(self):
        self.b.expenses.append(Expense("X11", date(2026, 11, 25), "A&B <Auto> " + "x" * 60, "Parts & Labor", D("9")))
        with tempfile.TemporaryDirectory() as tmp:
            for kind, n in (("Year", 1), ("Quarter", 4), ("Month", 11), ("Month", 1)):   # January: nothing
                out = reports.render_spending(self.b, Path(tmp) / f"{kind}{n}.pdf", kind, n)
                self.assertGreater(out.stat().st_size, 1000)


class SalesReportTests(unittest.TestCase):
    def setUp(self):
        self.b = _book()
        self.b.sales += [Sale("S4", date(2026, 11, 20), "I4", "  ann ", D("49.00"), D("49.00"), D("2.94"), "Card"),
                         Sale("S5", date(2026, 11, 21), "I5", "", D("10.00"), D("0"), D("0"), "Cash"),
                         Sale("S6", date(2026, 12, 1), "I6", "Dee", D("5.00"), D("0"), D("0"), "Venmo")]

    def test_month_by_customer_and_payment(self):
        r = reports.sales_report(self.b, "Month", 11)
        self.assertEqual((r.income, r.sales_tax, r.count, r.total), (D("510.00"), D("29.19"), 4, D("539.19")))
        self.assertEqual([(c.name, c.amount, c.sales_tax, c.count, c.last) for c in r.customers],
                         [("Ann", D("400.00"), D("23.19"), 2, date(2026, 11, 20)),
                          ("Bob", D("100.00"), D("6.00"), 1, date(2026, 11, 10)),
                          (reports.NO_CUSTOMER, D("10.00"), D("0"), 1, date(2026, 11, 21))])
        self.assertEqual([(p.name, p.amount, p.count) for p in r.paid_by],
                         [("Card", D("149.00"), 2), ("Cash", D("10.00"), 1), ("Check", D("351.00"), 1)])
        self.assertEqual(r.months, [])

    def test_other_payment_kinds_are_listed_after_the_usual_ones(self):
        r = reports.sales_report(self.b, "Month", 12)
        self.assertEqual([(p.name, p.amount) for p in r.paid_by], [("Venmo", D("5.00"))])

    def test_income_is_the_profit_and_loss_income(self):
        for kind, n in (("Month", 11), ("Month", 1), ("Quarter", 1), ("Quarter", 4), ("Year", 1)):
            r = reports.sales_report(self.b, kind, n)
            pl = reports.profit_loss(self.b, kind, n)
            self.assertEqual((r.income, r.sales_tax, r.count), (pl.income, pl.sales_tax, pl.sales_count), (kind, n))
            for lines in (r.customers, r.paid_by, r.months):
                if lines:
                    self.assertEqual(sum((ln.amount for ln in lines), D(0)), r.income, (kind, n))
                    self.assertEqual(sum((ln.sales_tax for ln in lines), D(0)), r.sales_tax, (kind, n))

    def test_quarter_months(self):
        r = reports.sales_report(self.b, "Quarter", 4)
        self.assertEqual([(mo.name, mo.count) for mo in r.months], [("October", 0), ("November", 4), ("December", 1)])

    def test_pdf(self):
        self.b.sales.append(Sale("S7", date(2026, 11, 22), "I7", "A&B <Fleet> " + "y" * 60, D("1.00")))
        with tempfile.TemporaryDirectory() as tmp:
            for kind, n in (("Year", 1), ("Quarter", 4), ("Month", 11), ("Month", 1)):
                out = reports.render_sales_report(self.b, Path(tmp) / f"{kind}{n}.pdf", kind, n)
                self.assertGreater(out.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
