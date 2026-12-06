"""1.9: the equipment and assets list (assets.py): purchase records that carry from year to year, and the tax pack
listing what paid for them apart from the Schedule C lines."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

import openpyxl

from timecard import assets, history, reports, taxpack
from timecard.models import Asset, Company, Expense
from timecard.storage import SCHEMA_VERSION, TimecardBook
from test_dashboard import _book

D = Decimal


def _assets_book() -> TimecardBook:
    b = _book()
    b.expenses += [Expense("X20", date(2026, 3, 10), "Tool Depot", "Other", D("4280.00"), memo="Tire machine"),
                   Expense("X21", date(2026, 3, 11), "Tool Depot", "Supplies", D("40.00"))]
    b.assets += [
        Asset("A0001", "2019 Ford F-250", "Vehicle", bought=date(2023, 5, 2), cost=D("38500"), serial="1FT7W2B6",
              business_pct=D("80"), depreciation=D("30800"), value=D("29000"), value_date=date(2026, 1, 15)),
        Asset("A0002", "Tire machine", "Machinery & equipment", bought=date(2026, 3, 10),
              in_service=date(2026, 3, 20), cost=D("4280.00"), vendor="Tool Depot", expense_id="X20"),
        Asset("A0003", "Old compressor", "Machinery & equipment", bought=date(2015, 6, 1), cost=D("1200"),
              depreciation=D("1200"), gone=date(2026, 4, 2), gone_how="Sold", sold_for=D("150")),
        Asset("A0004", "Office desk", "Furniture & fixtures", bought=date(2020, 1, 5), cost=D("600"),
              gone=date(2025, 8, 1), gone_how="Scrapped"),   # gone last year
        Asset("A0005", "Lift", "Machinery & equipment", bought=date(2024, 2, 2), cost=D("5000"),
              expense_id="X20"),   # an expense id from 2024's workbook: not this year's X20
    ]
    return b


class RuleTests(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(assets.next_asset_id([]), "A0001")
        self.assertEqual(assets.next_asset_id(_assets_book().assets), "A0006")

    def test_owned_bought_gone(self):
        b = _assets_book()
        a = {x.asset_id: x for x in b.assets}
        self.assertEqual(assets.in_service(a["A0001"]), date(2023, 5, 2))   # the day bought
        self.assertFalse(assets.owned_on(a["A0002"], date(2026, 3, 19)))    # bought, not in service yet
        self.assertTrue(assets.owned_on(a["A0002"], date(2026, 3, 20)))
        self.assertTrue(assets.owned_on(a["A0003"], date(2026, 4, 1)))
        self.assertFalse(assets.owned_on(a["A0003"], date(2026, 4, 2)))     # gone that day
        self.assertTrue(assets.bought_in(a["A0002"], 2026) and assets.gone_in(a["A0003"], 2026))
        self.assertFalse(assets.bought_in(a["A0001"], 2026))

    def test_shown(self):
        b = _assets_book()
        ids = lambda show, find="": [a.asset_id for a in assets.shown(b.assets, show, find)]
        self.assertEqual(ids("Owned"), ["A0002", "A0005", "A0001"])   # newest first
        self.assertEqual(ids("Gone"), ["A0004", "A0003"])
        self.assertEqual(len(ids("All")), 5)
        self.assertEqual(ids("All", "1ft7"), ["A0001"])                # serial / VIN
        self.assertEqual(ids("Owned", "tool depot"), ["A0002"])

    def test_problems(self):
        ok = Asset("A1", "Lift", bought=date(2026, 1, 1), cost=D("10"))
        self.assertEqual(assets.problems(ok), [])
        bad = [Asset("A1", " ", bought=None),
               Asset("A1", "x", bought=date(2026, 1, 1), cost=D("-1")),
               Asset("A1", "x", bought=date(2026, 1, 1), business_pct=D("101")),
               Asset("A1", "x", bought=date(2026, 1, 1), cost=D("10"), depreciation=D("11")),
               Asset("A1", "x", bought=date(2026, 2, 1), in_service=date(2026, 1, 1)),
               Asset("A1", "x", bought=date(2026, 2, 1), gone=date(2026, 1, 1), gone_how="Sold"),
               Asset("A1", "x", bought=date(2026, 2, 1), gone=date(2026, 3, 1)),           # how it went
               Asset("A1", "x", bought=date(2026, 2, 1), sold_for=D("5"))]                 # sold, no date
        for a in bad:
            self.assertTrue(assets.problems(a), a)
        self.assertEqual(len(assets.problems(bad[0])), 2)   # no name and no date

    def test_left_to_depreciate(self):
        a = Asset("A1", "x", cost=D("1000"), depreciation=D("400"))
        self.assertEqual(assets.left_to_depreciate(a), D("600"))

    def test_from_expense_and_links(self):
        b = _assets_book()
        e = b.expenses[-2]
        a = assets.from_expense(b, e)
        self.assertEqual((a.asset_id, a.name, a.bought, a.cost, a.vendor, a.expense_id),
                         ("A0006", "Tire machine", date(2026, 3, 10), D("4280.00"), "Tool Depot", "X20"))
        self.assertEqual([x.asset_id for x in assets.for_expense(b, "X20")], ["A0002"])   # not 2024's lift
        self.assertEqual(assets.for_expense(b, ""), [])
        self.assertEqual(assets.purchase_expense_ids(b), {"X20"})

    def test_receipt_filed_next_to_the_workbook(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "scan.JPG"
            src.write_bytes(b"x")
            wb = Path(tmp) / "Books" / "Shop.xlsx"
            a = Asset("A0007", 'Lift: 2-post "Rotary"', bought=date(2026, 1, 2))
            rel = assets.file_receipt(src, a, wb)
            again = assets.file_receipt(src, a, wb)
            self.assertEqual(Path(rel), Path("Receipts/Assets/A0007 Lift 2-post Rotary.jpg"))
            self.assertEqual(Path(again).name, "A0007 Lift 2-post Rotary (2).jpg")   # never overwritten
            self.assertTrue((wb.parent / rel).is_file())
            self.assertEqual(assets.left_to_depreciate(a), D(0))
            bad = Path(tmp) / "notes.txt"
            bad.write_text("x")
            with self.assertRaises(ValueError):
                assets.file_receipt(bad, a, wb)

    def test_carry_over(self):
        old = _assets_book()
        new = TimecardBook.new(Company(year=2027))
        assets.carry_over(old, new)
        self.assertEqual([a.asset_id for a in new.assets], ["A0001", "A0002", "A0005"])   # gone ones stay behind
        self.assertIsNot(new.assets[0], old.assets[0])
        self.assertEqual(new.assets[1].expense_id, "X20")                               # still points at 2026
        self.assertEqual(assets.purchase_expense_ids(new), set())                       # not 2027's expense
        sold_in_new_year = TimecardBook.new(Company(year=2026))
        assets.carry_over(TimecardBook.new(Company(year=2025)), sold_in_new_year)
        old25 = TimecardBook.new(Company(year=2025))
        old25.assets = [Asset("A1", "x", bought=date(2020, 1, 1), gone=date(2026, 2, 1), gone_how="Sold")]
        assets.carry_over(old25, sold_in_new_year)
        self.assertEqual(len(sold_in_new_year.assets), 1)   # gone during 2026: 2026 still lists it

    def test_year_summary(self):
        b = _assets_book()
        s = assets.year_summary(b, today=date(2027, 2, 1))
        self.assertEqual(s.as_of, date(2026, 12, 31))
        self.assertEqual([a.asset_id for a in s.owned], ["A0001", "A0005", "A0002"])
        self.assertEqual(([a.asset_id for a in s.bought], [a.asset_id for a in s.gone]), (["A0002"], ["A0003"]))
        self.assertEqual((s.owned_cost, s.owned_value, s.unvalued), (D("47780.00"), D("29000"), 2))
        self.assertEqual((s.bought_cost, s.sold_for), (D("4280.00"), D("150")))
        self.assertEqual(assets.year_summary(b, today=date(2026, 3, 15)).as_of, date(2026, 3, 15))   # so far


class StorageTests(unittest.TestCase):
    def test_round_trip(self):
        b = _assets_book()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Shop.xlsx"
            b.save(p)
            got = TimecardBook.load(p)
            self.assertEqual(got.schema_version, SCHEMA_VERSION)
            self.assertEqual(sorted(got.assets, key=lambda a: a.asset_id), b.assets)

    def test_pasted_rows(self):
        """Rows typed or pasted in Excel: no id or a repeated one gets a new id; a blank business % is 100%, a bad one
        is kept between 0 and 100; a row with no name is skipped."""
        b = TimecardBook.new(Company(year=2026))
        b.assets = [Asset("A0001", "Lift", bought=date(2026, 1, 2))]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Shop.xlsx"
            b.save(p)
            wb = openpyxl.load_workbook(p)
            ws = wb["Assets"]
            cols = {c.value: c.column for c in ws[1]}
            for name, aid, pct in (("Welder", "A0001", None), ("Jack", "", 250), ("", "A0009", 50)):
                ws.append([None] * len(cols))
                r = ws.max_row
                ws.cell(r, cols["AssetID"], aid)
                ws.cell(r, cols["Name"], name)
                ws.cell(r, cols["BusinessPct"], pct)
            wb.save(p)
            got = TimecardBook.load(p)
        self.assertEqual([(a.asset_id, a.name, a.business_pct) for a in got.assets],
                         [("A0001", "Lift", D("100")), ("A0002", "Welder", D("100")), ("A0003", "Jack", D("100"))])

    def test_history(self):
        b = _assets_book()
        snap = history.snapshot(b)
        self.assertEqual(snap["Asset A0003"]["sold for"], "150.00")


class TaxPackTests(unittest.TestCase):
    def test_purchase_not_on_a_line(self):
        b = _assets_book()
        p, pl = taxpack.build(b), reports.profit_loss(b, "Year", 1)
        self.assertEqual((p.assets_bought, p.asset_expenses), (D("4280.00"), 1))
        lines = {ln.line: ln.amount for ln in p.lines}
        self.assertNotIn(taxpack.OTHER_LINE, lines)            # the tire machine was "Other"
        self.assertEqual(lines["22"], D("115.00"))             # supplies: 75 + 40, untouched
        self.assertEqual(sum(lines.values(), D(0)), p.on_lines)
        self.assertEqual(p.on_lines + p.assets_bought, pl.expenses + pl.payroll)
        self.assertEqual(p.profit, pl.profit)                  # the P&L still counts the money spent

    def test_no_assets_no_change(self):
        b = _book()
        p = taxpack.build(b)
        self.assertEqual((p.assets_bought, p.on_lines), (D(0), p.expenses + p.payroll))

    def test_folder_and_workbook(self):
        b = _assets_book()
        with tempfile.TemporaryDirectory() as tmp:
            files = taxpack.export(b, tmp, include_statements=False)
            names = {f.name for f in files}
            self.assertIn("Equipment & Assets 2026.pdf", names)
            wb = openpyxl.load_workbook([f for f in files if f.suffix == ".xlsx"][0])
            try:
                self.assertEqual(wb.sheetnames[-1], "Assets")
                ids = [r[0] for r in wb["Assets"].iter_rows(min_row=2, values_only=True)]
                self.assertEqual(sorted(ids), ["A0001", "A0002", "A0003", "A0005"])   # not the one gone in 2025
                lines = {r[1]: r[4] for r in wb["Expenses"].iter_rows(min_row=2, values_only=True)}
                self.assertEqual((lines["X20"], lines["X21"]), (taxpack.ASSET_LINE, "22"))
                summary = [r[1] for r in wb["Summary"].iter_rows(min_row=2, values_only=True)]
                self.assertIn("Equipment and assets bought (not on a line)", summary)
            finally:
                wb.close()
            again = {f.name for f in taxpack.export(b, Path(tmp) / "locked", include_assets=False)}
            self.assertNotIn("Equipment & Assets 2026.pdf", again)

    def test_pdf(self):
        b = _assets_book()
        b.assets[0].name = "A&B <lift>"
        with tempfile.TemporaryDirectory() as tmp:
            out = assets.render(b, Path(tmp) / "list.pdf", today=date(2026, 12, 31))
            self.assertGreater(out.stat().st_size, 1500)
            empty = TimecardBook.new(Company(year=2026))
            self.assertTrue(assets.render(empty, Path(tmp) / "empty.pdf").exists())


if __name__ == "__main__":
    unittest.main()
