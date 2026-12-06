"""1.8: checking ALLDATA's sales export against the Sales tab for missed sales."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from timecard import alldata_import as ai
from timecard.models import Company, Sale
from timecard.storage import TimecardBook

D = Decimal
HEAD = "Document,InvDate,CustName,Acct,Goods,Tax,Gross,PayStatus\n"


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.book = TimecardBook.new(Company(year=2026, use_sales=True, sales_tax_rate=6.0))

    def tearDown(self):
        self.tmp.cleanup()

    def _csv(self, body: str, head: str = HEAD) -> Path:
        p = Path(self.tmp.name) / "Sales.csv"
        p.write_text(head + body, encoding="utf-8-sig")
        return p

    def _check(self, body: str) -> ai.Check:
        rows, problems = ai.read_export(self._csv(body))
        return ai.check(self.book, rows, problems)

    def test_reads_rows_money_and_dates(self):
        rows, problems = ai.read_export(self._csv(
            'I005135,12/05/2026,Heather Crank,CRA001,"$1,013.19",$60.79,"$1,073.98",Paid\n'
            "I005140,2026-12-05,Cash Customer,CASH,10.00,0.60,10.60,Unpaid\n"))
        self.assertEqual(problems, [])
        self.assertEqual(rows[0].number, "I005135")
        self.assertEqual(rows[0].sale_date, date(2026, 12, 5))
        self.assertEqual((rows[0].goods, rows[0].tax, rows[0].gross), (D("1013.19"), D("60.79"), D("1073.98")))
        self.assertFalse(rows[0].unpaid)
        self.assertTrue(rows[1].unpaid)

    def test_not_an_export(self):
        with self.assertRaises(ai.ExportError):
            ai.read_export(self._csv("a,b\n", head="Name,Total\n"))

    def test_rows_that_dont_add_up_or_cant_be_read_are_problems(self):
        rows, problems = ai.read_export(self._csv(
            "I1,12/05/2026,A,,10.00,0.60,11.00,Paid\n"
            "I2,someday,B,,10.00,0.60,10.60,Paid\n"
            "I3,12/05/2026,C,,ten,0.60,10.60,Paid\n"
            ",12/05/2026,D,,10.00,0.60,10.60,Paid\n"
            "I4,12/05/2026,E,,NaN,0.60,10.60,Paid\n"))
        self.assertEqual(rows, [])
        self.assertEqual(len(problems), 5)
        self.assertIn("isn't Gross", problems[0])

    def test_finds_the_missed_ones(self):
        self.book.sales.append(Sale("S00001", date(2026, 12, 5), "i005135", "Heather Crank", D("1013.19"),
                                    D("1013.19"), D("60.79")))
        found = self._check("I005135,12/05/2026,Heather Crank,,1013.19,60.79,1073.98,Paid\n"
                            "I005136,12/05/2026,Bob,,100.00,6.00,106.00,Paid\n")
        self.assertEqual((found.rows, found.found), (2, 1))
        self.assertEqual([r.number for r in found.missed], ["I005136"])

    def test_a_blank_pop_up_sale_with_the_same_date_and_total_counts_once(self):
        self.book.sales.append(Sale("S00001", date(2026, 12, 5), "", "", D("100.00"), D("100.00"), D("6.00")))
        found = self._check("I1,12/05/2026,A,,100.00,6.00,106.00,Paid\n"
                            "I2,12/05/2026,B,,100.00,6.00,106.00,Paid\n")
        self.assertEqual(found.found, 1)
        self.assertEqual([r.number for r in found.missed], ["I2"])

    def test_other_years_and_repeats_arent_offered(self):
        found = self._check("I1,12/31/2025,A,,1.00,0.00,1.00,Paid\n"
                            "I2,01/02/2026,B,,1.00,0.00,1.00,Paid\n"
                            "I2,01/02/2026,B,,1.00,0.00,1.00,Paid\n")
        self.assertEqual(found.other_year, 1)
        self.assertEqual([r.number for r in found.missed], ["I2"])

    def test_added_sale(self):
        rows, _p = ai.read_export(self._csv("I9,12/05/2026,Ann,,100.00,3.00,103.00,Open\n"))
        s = ai.to_sale(rows[0], "S00007", self.book.company, "Sales.csv")
        self.assertEqual((s.amount, s.sales_tax, s.total), (D("100.00"), D("3.00"), D("103.00")))
        self.assertEqual(s.taxable, D("50.00"))          # $3 at 6% = $50 taxed (labor only, say)
        self.assertEqual(s.paid_by, "Other")
        self.assertIn("UNPAID", s.memo)
        self.assertEqual(s.source, "ALLDATA export Sales.csv")

    def test_taxed_part_capped_and_without_a_rate(self):
        rows, _p = ai.read_export(self._csv("I1,12/05/2026,A,,10.00,5.00,15.00,Paid\n"
                                            "I2,12/05/2026,B,,10.00,0.00,10.00,Paid\n"))
        self.assertEqual(ai.taxed_part(rows[0], self.book.company), D("10.00"))   # capped at the sale
        self.assertEqual(ai.taxed_part(rows[1], self.book.company), D("0"))
        self.assertEqual(ai.taxed_part(rows[0], Company(sales_tax_rate=0)), D("10.00"))


if __name__ == "__main__":
    unittest.main()
