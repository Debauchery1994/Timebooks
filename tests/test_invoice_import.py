"""1.7: filling the receipt pop-up's sale from the billing software's invoice PDF."""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from timecard import invoice_import as ii
from timecard.models import Company

D = Decimal

# The shop's invoice (photo of a printed one, 2026-11-09), line by line as it reads on paper.
READING_ORDER = """D & R Collison
1813 Ashland Rd
Greenup, KY 41144-1211
Tel: 606-473-0333
dandrcollision@gmail.com
Invoice I005101
Date: 11-9-2026
R/O: J003514
Richard Berry (BER007)
Cell: 6062256848
2009 Ford Focus SE License Plate: X1070 00 Miles In: 0
2.0 Miles Out: 0
WORK PERFORMED
Heating and Air Conditioning
Labor Tech Hrs Price Total
Service - Heating and Air Conditioning - Air Conditioner - System, Service - 1.40 125.00 175.00
Evacuate & Recharge
Remove & Replace - Compressor HVAC - Compressor - Compressor, R&R 1.30 125.00 162.50
SubTotal: Heating and Air Conditioning $337.50
Labor 337.50
Parts 0.00
Hazmat* 0.00
Supplies* 13.50
Taxes 20.25
Invoice Total $371.25
* Shop Supply & Hazmat Fees: This charge represents costs and profits (where applicable) to this repair facility
PAYMENTS
Date Method Reference Amount
11-09-2026 Check Paid 11 9 2026 371.25
Payment Total: 371.25
Balance Due 0.00
AUTHORIZATION
Date/Time: Authorizer Method Contact Details Original Estimate Total
0.00
Page 1 of 1""".splitlines()

# The same invoice as a PDF may hand it over: labels in one column, amounts in the next, everything on its own line.
COLUMNS = """Invoice
I005101
Date: 11-9-2026
R/O: J003514
Richard Berry (BER007)
2009 Ford Focus SE
2.0
License Plate: X1070 00
Labor
Tech
Hrs
Price
Total
Labor
Parts
Hazmat*
Supplies*
Taxes
337.50
0.00
0.00
13.50
20.25
Invoice Total
$371.25
PAYMENTS
Date
Method
Reference
Amount
11-09-2026
Check
Paid 11 9 2026
371.25
Payment Total:
371.25
Balance Due
0.00""".splitlines()


def _shop() -> Company:
    # the usual Company Settings: 6% sales tax, on parts (the shop actually taxes labor: found from the figures)
    return Company(company_name="Shop", year=2026, use_sales=True, sales_tax_rate=6.0)


class ParseTests(unittest.TestCase):
    def check_invoice(self, f: ii.InvoiceFields):
        self.assertEqual((f.number, f.ro, f.invoice_date), ("I005101", "J003514", date(2026, 11, 9)))
        self.assertEqual(f.customer, "Richard Berry")
        self.assertEqual(f.vehicle, "2009 Ford Focus SE")
        self.assertEqual([f.get(k) for k in ("labor", "parts", "hazmat", "supplies", "tax")],
                         [D("337.50"), D("0.00"), D("0.00"), D("13.50"), D("20.25")])
        self.assertEqual(f.total, D("371.25"))
        self.assertTrue(f.adds_up)
        self.assertEqual((f.paid_date, f.methods), (date(2026, 11, 9), ["Check"]))

    def test_reading_order(self):
        self.check_invoice(ii.parse_invoice(READING_ORDER))

    def test_labels_and_amounts_in_columns(self):
        self.check_invoice(ii.parse_invoice(COLUMNS))

    def test_to_sale(self):
        s = ii.to_sale(ii.parse_invoice(READING_ORDER), "S00007", _shop())
        self.assertEqual((s.sale_id, s.sale_date, s.number, s.customer), ("S00007", date(2026, 11, 9), "I005101",
                                                                         "Richard Berry"))
        self.assertEqual((s.amount, s.taxable, s.sales_tax, s.total), (D("351.00"), D("337.50"), D("20.25"),
                                                                       D("371.25")))
        self.assertEqual((s.paid_by, s.memo), ("Check", "2009 Ford Focus SE, R/O J003514"))

    def test_taxed_part_follows_company_settings_when_they_fit(self):
        f = ii.parse_invoice(READING_ORDER)
        c = _shop()
        c.tax_parts, c.tax_labor = False, True
        self.assertEqual(ii.taxed_part(f, c), D("337.50"))
        c.sales_tax_rate = 0.0                       # no rate set: can't tell, the form's default applies
        self.assertIsNone(ii.taxed_part(f, c))
        self.assertEqual(ii.to_sale(f, "S1", c).taxable, D("351.00"))

    def test_figures_that_dont_add_up_are_noticed(self):
        lines = [("Taxes 25.00" if ln == "Taxes 20.25" else ln) for ln in READING_ORDER]
        self.assertFalse(ii.parse_invoice(lines).adds_up)

    def test_paid_by(self):
        self.assertEqual(ii.paid_by(["Cash"]), "Cash")
        self.assertEqual(ii.paid_by(["Visa"]), "Card")
        self.assertEqual(ii.paid_by(["Credit Card"]), "Card")
        self.assertEqual(ii.paid_by(["Debit"]), "Card")
        self.assertEqual(ii.paid_by(["Check", "Cash"]), "Other")   # split payment
        self.assertEqual(ii.paid_by(["Venmo"]), "Other")

    def test_vin_goes_in_the_note(self):
        lines = READING_ORDER[:12] + ["VIN: 1FAHP3H21CL123456"] + READING_ORDER[12:]
        s = ii.to_sale(ii.parse_invoice(lines), "S1", _shop())
        self.assertEqual(s.memo, "2009 Ford Focus SE, VIN 1FAHP3H21CL123456, R/O J003514")

    def test_text_that_isnt_an_invoice(self):
        self.assertFalse(ii.parse_invoice(["Hello", "Nothing to see"]).found)


class PdfTests(unittest.TestCase):
    def test_reads_a_real_pdf(self):
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ReportViewer.pdf"
            c = canvas.Canvas(str(path), pagesize=letter)
            y = 750
            for ln in READING_ORDER:
                c.drawString(40, y, ln)
                y -= 18
                if y < 40:
                    c.showPage()
                    y = 750
            c.save()
            f = ii.read_invoice(path)
            self.assertIsNotNone(f)
            self.assertEqual((f.number, f.total, f.source), ("I005101", D("371.25"), "ReportViewer.pdf"))
            self.assertIsNone(ii.read_invoice(Path(d) / "missing.pdf"))

    def test_discard_deletes_only_from_the_invoice_folder(self):
        with tempfile.TemporaryDirectory() as d:
            folder, other = Path(d) / "invoices", Path(d) / "desktop"
            folder.mkdir()
            other.mkdir()
            mine, theirs = folder / "a.pdf", other / "b.pdf"
            mine.write_bytes(b"%PDF")
            theirs.write_bytes(b"%PDF")
            self.assertTrue(ii.discard(mine, folder))
            self.assertFalse(mine.exists())
            self.assertFalse(ii.discard(theirs, folder))        # picked from elsewhere: left alone
            self.assertTrue(theirs.exists())
            self.assertFalse(ii.discard(mine, folder))          # already gone: no error
            self.assertFalse(ii.discard(theirs, ""))            # no invoice folder set

    def test_newest_pdf(self):
        with tempfile.TemporaryDirectory() as d:
            now = time.time()
            for name, age in (("old.pdf", 3600), ("a.pdf", 300), ("b.pdf", 60), ("note.txt", 1)):
                p = Path(d) / name
                p.write_bytes(b"%PDF")
                os.utime(p, (now - age, now - age))
            self.assertEqual(ii.newest_pdf(d, now=now).name, "b.pdf")
            self.assertIsNone(ii.newest_pdf(d, within=30, now=now))
            self.assertIsNone(ii.newest_pdf(Path(d) / "nowhere", now=now))


if __name__ == "__main__":
    unittest.main()
