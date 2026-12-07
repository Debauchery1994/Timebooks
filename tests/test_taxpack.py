"""1.9: the tax-professional pack (taxpack.py): Schedule C lines that add up to the Profit & Loss, and the folder."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

import openpyxl

from timecard import reports, sales, taxpack
from timecard.models import Expense, Trip, Vendor
from test_dashboard import _book

D = Decimal


def _pack_book():
    b = _book()
    b.company.form_1099_threshold = 600
    b.vendors["V1"] = Vendor("V1", "Joe's Welding", is_1099=True)                       # no W-9
    b.vendors["V2"] = Vendor("V2", "Ace Glass", is_1099=True, w9_on_file=True)
    b.expenses += [
        Expense("X4", date(2026, 2, 1), "Joe's Welding", "Contract labor", D("900"), payment_method="Check"),
        Expense("X5", date(2026, 2, 2), "Ace Glass", "Repairs and Maintenance", D("650"), payment_method="Cash"),
        Expense("X6", date(2026, 4, 1), "Landlord", "Rent (property)", D("1200"), payment_method="Bank transfer"),
        Expense("X7", date(2026, 5, 1), "Parts Co", "Parts for resale", D("300")),          # not a Schedule C line
        Expense("X8", date(2026, 5, 2), "Diner", "Meals", D("40")),
        Expense("X9", date(2026, 6, 1), "Mixed", "Split", D("100"),
                splits=[("Supplies", D("60")), ("Parts for resale", D("25")), (sales.TAX_CATEGORY, D("15"))]),
        Expense("X10", date(2025, 12, 31), "Last year", "Supplies", D("5")),                # other year
    ]
    b.trips += [Trip("T1", date(2026, 3, 3), purpose="Parts run", miles=D("12.5"), rate=D("0.70")),
                Trip("T2", date(2026, 3, 4), purpose="Bank", miles=D("4"), rate=D("0.70"))]
    return b


class ScheduleCTests(unittest.TestCase):
    def test_categories_find_their_line(self):
        self.assertEqual(taxpack.line_for("Car & truck"), "9")
        self.assertEqual(taxpack.line_for("car and TRUCK"), "9")
        self.assertEqual(taxpack.line_for("Rent (equipment)"), "20a")
        self.assertEqual(taxpack.line_for("Repairs and Maintenance"), "21")
        self.assertEqual(taxpack.line_for("Parts for resale"), taxpack.OTHER_LINE)
        self.assertEqual(taxpack.line_for(""), taxpack.OTHER_LINE)
        for cat in taxpack.CATEGORY_LINES:
            self.assertIn(taxpack.line_for(cat), dict(taxpack.LINES))

    def test_every_default_category_has_a_line(self):
        from timecard import expenses
        self.assertEqual(set(expenses.DEFAULT_CATEGORIES), set(taxpack.CATEGORY_LINES))

    def test_lines(self):
        p = taxpack.build(_pack_book())
        got = {ln.line: (ln.amount, ln.parts) for ln in p.lines}
        self.assertEqual(got["11"], (D("1300.00"), [("Contract labor", D("900")),
                                                    (taxpack.PAYROLL_NAME, D("400.00"))]))
        self.assertEqual(got["21"][0], D("650"))
        self.assertEqual(got["22"], (D("135"), [("Supplies", D("135"))]))   # 75 + the split's 60
        self.assertEqual(got[taxpack.OTHER_LINE], (D("325"), [("Parts for resale", D("325"))]))
        self.assertEqual([ln.line for ln in p.lines], ["11", "20b", "21", "22", "24b", "27a"])   # form order
        self.assertEqual((p.income, p.sales_tax, p.sales_count), (D("501.00"), D("26.25"), 3))

    def test_adds_up_to_the_profit_and_loss(self):
        b = _pack_book()
        p, pl = taxpack.build(b), reports.profit_loss(b, "Year", 1)
        self.assertEqual(sum((ln.amount for ln in p.lines), D(0)), pl.expenses + pl.payroll)
        self.assertEqual((p.expenses, p.payroll, p.profit), (pl.expenses, pl.payroll, pl.profit))

    def test_mileage_listed_not_added(self):
        p = taxpack.build(_pack_book())
        self.assertEqual((p.trips, p.miles, p.mileage_amount), (2, D("16.5"), D("11.55")))
        self.assertNotIn("9", {ln.line for ln in p.lines})

    def test_1099_and_things_to_finish(self):
        p = taxpack.build(_pack_book())
        self.assertEqual([(r.name, r.kind, r.amount) for r in p.recipients_1099],
                         [("Joe's Welding", "Vendor", D("900")), ("Ace Glass", "Vendor", D("650")),
                          ("E1", "Contractor", D("400.00"))])   # paid on a check, though no longer on the list
        text = "\n".join(p.to_finish)
        self.assertIn("1 scanned expense ($999.00) not reviewed", text)
        self.assertIn("aren't closed through 12/31/2026", text)
        self.assertIn("No W-9 on file for Joe's Welding", text)
        self.assertNotIn("Ace Glass", text)
        self.assertIn("Parts for resale", text)

    def test_nothing_to_finish(self):
        b = _book()
        b.expenses = [e for e in b.expenses if e.status != "Draft"]
        from timecard import money
        b_closed = date(2026, 12, 31)
        orig = money.closed_through
        money.closed_through = lambda book: b_closed
        try:
            self.assertEqual(taxpack.build(b).to_finish, [])
        finally:
            money.closed_through = orig


class Form1099Tests(unittest.TestCase):
    def setUp(self):
        from timecard.models import Employee
        self.b = _pack_book()
        self.b.employees["E1"] = Employee("E1", "Amy", "Bee", address1="1 Main St", w9_on_file=True, tin_enc="x")
        self.b.employees["E3"] = Employee("E3", "Own", "Er", pay_type="Owner")

    def test_contractors_and_vendors(self):
        rows = taxpack.recipients_1099(self.b)
        self.assertEqual([(r.name, r.kind, r.amount, r.at_or_over) for r in rows],
                         [("Joe's Welding", "Vendor", D("900"), True), ("Ace Glass", "Vendor", D("650"), True),
                          ("Amy Bee", "Contractor", D("400.00"), False)])
        amy = rows[2]
        self.assertEqual((amy.address1, amy.w9_on_file, amy.tin_on_file), ("1 Main St", True, True))
        self.assertIsNone(rows[0].tin_on_file)        # vendors' tax IDs aren't kept
        self.assertNotIn("Own Er", [r.name for r in rows])

    def test_locked_employees_leaves_contractors_out(self):
        self.assertEqual({r.kind for r in taxpack.recipients_1099(self.b, contractors=False)}, {"Vendor"})
        with tempfile.TemporaryDirectory() as tmp:
            files = taxpack.export(self.b, tmp, include_statements=False)
            wb = openpyxl.load_workbook([f for f in files if f.suffix == ".xlsx"][0])
            try:
                self.assertNotIn("Amy Bee", [r[1] for r in wb["1099 list"].iter_rows(min_row=2, values_only=True)])
            finally:
                wb.close()

    def test_locked_vendors_leaves_vendors_out(self):
        self.assertEqual({r.kind for r in taxpack.recipients_1099(self.b, vendors=False)}, {"Contractor"})

    def test_due_date(self):
        self.assertEqual(taxpack.form_1099_due(2026), date(2027, 2, 1))   # Jan 31, 2027 is a Sunday
        self.assertEqual(taxpack.form_1099_due(2025), date(2026, 2, 2))   # Jan 31, 2026 is a Saturday
        self.assertEqual(taxpack.form_1099_due(2027), date(2028, 1, 31))  # a Monday

    def test_folder(self):
        b = _pack_book()
        with tempfile.TemporaryDirectory() as tmp:
            files = taxpack.export(b, tmp)
            folder = Path(tmp) / "Shop Tax Pack 2026"
            self.assertEqual(files[0], folder / "Tax Pack Summary 2026.pdf")
            names = {f.name for f in files}
            for n in ("Tax Pack 2026.xlsx", "Profit and Loss 2026.pdf", "Spending 2026.pdf", "Sales 2026.pdf",
                      "1099 Reference Sheet 2026.pdf", "Estimated Tax 2026.pdf"):
                self.assertIn(n, names)
            for f in files:
                self.assertEqual(f.parent, folder)
                self.assertGreater(f.stat().st_size, 1000, f.name)
            again = taxpack.export(b, tmp)   # made again: same files replaced, nothing added
            self.assertEqual(sorted(again), sorted(files))

    def test_without_statements_or_sales(self):
        b = _pack_book()
        b.sales = []
        with tempfile.TemporaryDirectory() as tmp:
            names = {f.name for f in taxpack.export(b, tmp, include_statements=False)}
            self.assertFalse([n for n in names if "Annual Statements" in n])
            self.assertNotIn("Sales 2026.pdf", names)

    def test_without_the_estimate(self):
        b = _pack_book()
        with tempfile.TemporaryDirectory() as tmp:
            taxpack.export(b, tmp)
            files = taxpack.export(b, tmp, include_estimate=False)   # Company Settings locked
            self.assertNotIn("Estimated Tax 2026.pdf", {f.name for f in files})
            self.assertFalse((Path(tmp) / "Shop Tax Pack 2026" / "Estimated Tax 2026.pdf").exists())

    def test_workbook(self):
        b = _pack_book()
        with tempfile.TemporaryDirectory() as tmp:
            out = taxpack.export_xlsx(b, taxpack.build(b), Path(tmp) / "pack.xlsx")
            wb = openpyxl.load_workbook(out)
            try:
                self.assertEqual(wb.sheetnames, ["Summary", "Expenses", "Sales by month", "1099 list", "Mileage"])
                rows = list(wb["Expenses"].iter_rows(min_row=2, values_only=True))
                pl = reports.profit_loss(b, "Year", 1)
                self.assertAlmostEqual(sum(r[5] for r in rows), float(pl.expenses), places=2)
                self.assertNotIn("X10", [r[1] for r in rows])                       # last year's
                self.assertNotIn(sales.TAX_CATEGORY, [r[3] for r in rows])
                self.assertIn(("Parts for resale", "27a"), [(r[3], r[4]) for r in rows])
                summary = list(wb["Summary"].iter_rows(min_row=2, values_only=True))
                self.assertEqual(summary[0][:2], ("1", "Gross receipts: sales before tax"))
                self.assertEqual(len(list(wb["Mileage"].iter_rows(min_row=2))), 2)
                self.assertEqual(wb["Sales by month"].max_row, 14)   # header, 12 months, total
            finally:
                wb.close()

    def test_no_tax_ids_written(self):
        b = _pack_book()
        b.vendors["V1"].notes = "secret"
        with tempfile.TemporaryDirectory() as tmp:
            out = taxpack.export_xlsx(b, taxpack.build(b), Path(tmp) / "pack.xlsx")
            wb = openpyxl.load_workbook(out)
            try:
                text = " ".join(str(c) for ws in wb for row in ws.iter_rows(values_only=True) for c in row if c)
            finally:
                wb.close()
            self.assertNotIn("secret", text)


if __name__ == "__main__":
    unittest.main()
