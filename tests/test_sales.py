"""1.6: Sales (customer receipts from the billing software) and the sales tax report."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from timecard import checks, history, sales
from timecard.models import Company, Expense, RepairOrder, Sale
from timecard.storage import TimecardBook

D = Decimal


def _book() -> TimecardBook:
    b = TimecardBook.new(Company(company_name="Shop", year=2026, use_sales=True))
    b.sales += [
        Sale("S00001", date(2026, 1, 5), "5001", "Ann Lee", D("420"), D("120"), D("8.40"), "Card"),
        Sale("S00002", date(2026, 2, 9), "5002", "Bob Ray", D("1350"), D("450"), D("31.50"), "Cash"),
        Sale("S00003", date(2026, 3, 30), "5003", "Cy Ng", D("150"), D("0"), D("0"), "Check"),
        Sale("S00004", date(2026, 4, 2), "", "April total", D("2000"), D("1000"), D("70"), "Card", "April total"),
    ]
    b.expenses += [
        Expense("X0001", date(2026, 1, 20), "State Dept. of Revenue", sales.TAX_CATEGORY, D("50")),
        Expense("X0002", date(2026, 4, 15), "State Dept. of Revenue", "Split", D("100"),
                splits=[(sales.TAX_CATEGORY, D("39.90")), ("Taxes & licenses", D("60.10"))]),
        Expense("X0003", date(2026, 2, 1), "Parts House", "Supplies", D("75")),
        Expense("X0004", date(2026, 3, 1), "Draft scan", sales.TAX_CATEGORY, D("999"), status="Draft"),
    ]
    b.repair_orders.append(RepairOrder("J0001", date(2026, 2, 1), "R1", "Ann Lee", labor=D("100"), parts=D("100"),
                                       sales_tax=D("7")))   # repair order tax isn't counted: the receipt is the sale
    return b


class SalesTests(unittest.TestCase):
    def test_card_total(self):
        self.assertEqual(sales.card_total(D("371.25"), 3.0), D("382.39"))    # 382.3875, rounded half up
        self.assertEqual(sales.card_total(D("100"), 3), D("103.00"))
        self.assertEqual(sales.card_total(D("100"), 0), D("100.00"))
        self.assertEqual(sales.card_total(D("0.50"), 3.0), D("0.52"))        # 0.515 rounds up

    def test_card_fee_setting_round_trips_and_defaults_to_3(self):
        self.assertEqual(Company().card_fee_percent, 3.0)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "b.xlsx"
            TimecardBook.new(Company(year=2026, card_fee_percent=3.5)).save(path)
            self.assertEqual(TimecardBook.load(path).company.card_fee_percent, 3.5)

    def test_default_sale_date(self):
        self.assertEqual(sales.default_sale_date(2026, date(2026, 5, 3)), date(2026, 5, 3))
        self.assertEqual(sales.default_sale_date(2025, date(2026, 1, 2)), date(2025, 12, 31))

    def test_periods(self):
        self.assertEqual(sales.period_range(2026, "Month", 2), (date(2026, 2, 1), date(2026, 2, 28)))
        self.assertEqual(sales.period_range(2026, "Quarter", 4), (date(2026, 10, 1), date(2026, 12, 31)))
        self.assertEqual(sales.period_range(2026, "Year", 1), (date(2026, 1, 1), date(2026, 12, 31)))
        self.assertEqual(sales.period_name(2026, "Quarter", 1), "Q1 2026 (Jan-Mar)")

    def test_quarter_report_adds_up_the_receipts_and_sets_payments_against_them(self):
        r = sales.tax_report(_book(), "Quarter", 1)
        self.assertEqual([m.month for m in r.months], [1, 2, 3])
        self.assertEqual((r.count, r.total("amount"), r.total("taxable"), r.total("tax")),
                         (3, D("1920"), D("570"), D("39.90")))
        self.assertEqual(r.total("not_taxed"), D("1350"))
        self.assertEqual(r.collected_ytd, D("39.90"))
        # this year's payments: the whole sales-tax expense and the sales-tax part of a split; no drafts, no supplies
        self.assertEqual([a for _d, _w, a in r.payments], [D("50"), D("39.90")])
        self.assertEqual(r.still_owed, D("-50.00"))

    def test_month_and_year(self):
        b = _book()
        april = sales.tax_report(b, "Month", 4)
        self.assertEqual((april.count, april.total("tax"), april.collected_ytd), (1, D("70"), D("109.90")))
        year = sales.tax_report(b, "Year", 1)
        self.assertEqual((len(year.months), year.count, year.total("tax")), (12, 4, D("109.90")))
        self.assertEqual(year.still_owed, D("20.00"))

    def test_a_receipt_number_is_kept_once(self):
        b = _book()
        self.assertIs(sales.same_number(b.sales, " 5002 "), b.sales[1])
        self.assertIsNone(sales.same_number(b.sales, "5002", but="S00002"))
        self.assertIsNone(sales.same_number(b.sales, ""))
        self.assertEqual(sales.next_sale_id(b.sales), "S00005")

    def test_taxed_part_left_blank(self):
        self.assertEqual(sales.taxable_or_default(D("100"), D("7"), None), D("100"))
        self.assertEqual(sales.taxable_or_default(D("100"), D("0"), None), D("0"))
        self.assertEqual(sales.taxable_or_default(D("100"), D("7"), D("40")), D("40"))

    def test_tax_category_added_once(self):
        b = _book()
        sales.ensure_tax_category(b)
        sales.ensure_tax_category(b)
        self.assertEqual(b.categories.count(sales.TAX_CATEGORY), 1)

    def test_sales_survive_save_and_load_and_show_in_history(self):
        b = _book()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Shop 2026.xlsx"
            b.save(p)
            again = TimecardBook.load(p)
            self.assertEqual(again.sales, b.sales)
            self.assertTrue(again.company.use_sales)
            before = history.snapshot(again)
            again.sales[0].sales_tax = D("9.00")
            ch = history.changes(before, history.snapshot(again))
            self.assertEqual([(c.action, c.record) for c in ch], [("Changed", "Sale S00001")])
            self.assertIn("tax 8.40 -> 9.00", ch[0].details)

    def test_report_pdf(self):
        old = checks.PAGE_COMPRESSION
        checks.PAGE_COMPRESSION = 0
        try:
            with tempfile.TemporaryDirectory() as tmp:
                out = sales.render_tax_report(_book(), Path(tmp) / "Sales Tax Q1.pdf", "Quarter", 1)
                pdf = out.read_bytes()
        finally:
            checks.PAGE_COMPRESSION = old
        self.assertTrue(pdf.startswith(b"%PDF"))
        for text in (b"Sales Tax  Q1 2026 \\(Jan-Mar\\)", b"1,920.00", b"39.90", b"Paid more than collected"):
            self.assertIn(text, pdf)


class SaleIdTests(unittest.TestCase):
    """Review 12/22: a sale added behind the minimized receipt pop-up took its ID, and the Sales tab stopped drawing."""

    def test_a_taken_id_is_replaced(self) -> None:
        items = [Sale("S00001", date(2026, 12, 22), "1")]
        s = sales.add_sale(items, Sale("S00001", date(2026, 12, 22), "2"))
        self.assertEqual((s.sale_id, [x.number for x in items]), ("S00002", ["1", "2"]))
        self.assertEqual(sales.add_sale(items, Sale("S00009", date(2026, 12, 22), "3")).sale_id, "S00009")

    def test_a_workbook_with_a_repeated_id_loads_every_sale(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            b = TimecardBook.new(Company(year=2026, use_sales=True))
            for n in ("1", "2", "3"):
                b.sales.append(Sale("S00001" if n != "3" else "S00002", date(2026, 12, 22), n, amount=Decimal("5")))
            b.save(Path(d) / "b.xlsx")
            got = TimecardBook.load(Path(d) / "b.xlsx").sales
            self.assertEqual([s.number for s in got], ["1", "2", "3"])
            self.assertEqual(len({s.sale_id for s in got}), 3)


if __name__ == "__main__":
    unittest.main()
