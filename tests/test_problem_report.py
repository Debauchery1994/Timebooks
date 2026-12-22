"""1.10 item 11: Report to Claude / on GitHub. Nothing private in any file or link, the links are well formed."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import urllib.parse
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from timecard import problem_report as pr
from timecard.models import Account, Company, Employee, Expense, Sale, Vendor
from timecard.storage import TimecardBook

HOME = r"C:\Users\KenMiller"
WB = HOME + r"\Documents\TimeBooks\D and R Collision 2026.xlsx"
PRIVATE = ["Richard Berry", "Amy Bee", "Bee", "Ace Glass", "D and R Collision", "1813 Ashland Rd", "061000104",
           "987654321", "18.75", "371.25", "KenMiller", "Shop Checking", "606-473-0333", "4417", "8770code"]


def full_book() -> TimecardBook:
    b = TimecardBook.new(Company(year=2026, company_name="D and R Collision", address1="1813 Ashland Rd",
                                 routing_number="061000104", account_number="987654321", phone="606-473-0333",
                                 clock_code="8770code", use_sales=True))
    b.employees["E1"] = Employee("E1", "Amy", "Bee", pay_rate=Decimal("18.75"))
    b.vendors["V1"] = Vendor("V1", "Ace Glass")
    b.sales.append(Sale("S00001", date(2026, 12, 7), "I005101", "Richard Berry", Decimal("350.00"),
                        Decimal("0"), Decimal("21.25")))
    b.expenses.append(Expense("X0001", date(2026, 12, 1), "Ace Glass", amount=Decimal("40.00")))
    b.accounts["A1"] = Account("A1", "Shop Checking", last4="4417")
    return b


class ScrubTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scrub = pr.scrub_for(full_book(), WB, home=HOME)

    def test_nothing_private_in_any_file(self) -> None:
        log = [
            f"2026-12-07 17:13:41,123 INFO Opened {WB}",
            "2026-12-07 17:14:02,001 INFO Receipt captured \"waiting 20261207-171341-123456.pdf\" (84123 bytes)",
            "2026-12-07 17:14:09,500 INFO Receipt \"printed 20261207-171341-123456.pdf\" saved as sale S00001 for "
            "Richard Berry, $371.25",
            "2026-12-07 17:15:00,000 WARNING Phone clock-in: Amy Bee at 192.168.1.20:8770/8770code/ rate 18.75",
            "2026-12-07 17:16:00,000 INFO Vendor check to Ace Glass from Shop Checking 4417 routing 061000104 "
            "account 987654321",
            f"2026-12-07 17:17:00,000 ERROR [Errno 22] Invalid argument: '{HOME}\\Desktop\\x.txt'",
        ]
        facts = pr.base_facts(full_book(), None, 200, "1.8 MB")
        report = pr.report_md("20261207-ABCD", facts, [("\u2717", "Company details", "Missing: address")],
                              what="Pop-up didn't show for Richard Berry's $371.25 sale", error="KeyError in "
                              "ui/app.py line 782")
        with tempfile.TemporaryDirectory() as d:
            files = pr.write(Path(d) / "r", report, log, ["2026-12-06 Updated to 1.9.0"], self.scrub)
            for f in files:
                text = f.read_text(encoding="utf-8")
                for p in PRIVATE:
                    self.assertNotIn(p.lower(), text.lower(), f"{p} in {f.name}")
            log_text = files[1].read_text(encoding="utf-8")
            self.assertIn("2026-12-07 17:14:02,001", log_text)                   # the times stay
            self.assertIn('"waiting 20261207-171341-123456.pdf"', log_text)       # receipt names stay
            self.assertIn("%USERPROFILE%\\Desktop", log_text)
            self.assertIn("<workbook folder>", log_text)
            self.assertIn("1.9.0", files[2].read_text(encoding="utf-8"))

    def test_nothing_private_in_the_links(self) -> None:
        report = pr.report_md("20261207-ABCD", {"Free space": "1.8 MB"}, [], "for Richard Berry")
        link = urllib.parse.unquote(pr.github_link("pop-up didn't show for Amy Bee", "Richard Berry 371.25",
                                                   report, self.scrub))
        for p in PRIVATE:
            self.assertNotIn(p.lower(), link.lower())


class LinkTests(unittest.TestCase):
    def test_claude_link_attaches_only_the_report_folder(self) -> None:
        folder = Path(r"C:\TB\Reports\2026-12-07 171500")
        link = pr.claude_link(folder, pr.prompt(datetime(2026, 12, 7)))
        self.assertTrue(link.startswith("claude://cowork/new?q="))
        q = urllib.parse.parse_qs(link.split("?", 1)[1])
        self.assertEqual(q["folder"], [str(folder)])
        self.assertEqual(q["file"], [str(folder / pr.REPORT_MD)])
        self.assertIn("Claude-report.md", q["q"][0])
        self.assertIn("TimeBooks problem report \u2013 2026-12-07", q["q"][0])
        self.assertNotIn(" ", link)                                   # every value URL-encoded
        self.assertLess(len(link), pr.CLAUDE_MAX)

    def test_github_link_cuts_the_report_not_the_description(self) -> None:
        report = "# Report\n" + "\n".join(f"- fact {i}: something long enough to matter" for i in range(400))
        link = pr.github_link("pop-up didn't show", "It didn't show after printing.", report, pr.Scrub())
        self.assertLessEqual(len(link), pr.GITHUB_MAX)
        q = urllib.parse.parse_qs(link.split("?", 1)[1])
        self.assertEqual(q["title"], ["Problem report: pop-up didn't show"])
        self.assertEqual(q["labels"], [pr.LABEL])
        self.assertTrue(q["body"][0].startswith("It didn't show after printing."))
        self.assertIn("(cut to fit)", q["body"][0])
        self.assertIn("timebooks-log.txt", q["body"][0])
        self.assertTrue(link.startswith("https://github.com/Debauchery1994/Timebooks/issues/new?"))


class OtherTests(unittest.TestCase):
    def test_report_id_and_error_details(self) -> None:
        self.assertEqual(pr.report_id(datetime(2026, 12, 7), "ABCD"), "20261207-ABCD")
        self.assertRegex(pr.report_id(), r"^\d{8}-[A-Z]{4}$")
        try:
            {}["popdown"]
        except KeyError:
            exc_type, _exc, tb = sys.exc_info()
        text = pr.error_details(exc_type, tb)
        self.assertTrue(text.startswith("KeyError"))
        self.assertNotIn("popdown", text)                               # never the values

    def test_old_reports_keep_the_newest(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            for i in range(12):
                (Path(d) / f"2026-12-{i + 1:02d} 120000").mkdir()
            old = pr.old_reports(Path(d))
            self.assertEqual([p.name[:10] for p in old], ["2026-12-01", "2026-12-02"])

    def test_tail_and_reports_root(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.log"
            p.write_text("\n".join(str(i) for i in range(600)), encoding="utf-8")
            self.assertEqual(pr.tail(p, 3), ["597", "598", "599"])
            self.assertEqual(pr.tail(Path(d) / "none.log", 3), [])
            old = os.environ.get("TIMEBOOKS_SETTINGS_DIR")
            os.environ["TIMEBOOKS_SETTINGS_DIR"] = d
            try:
                self.assertEqual(pr.reports_root(), Path(d) / "Reports")
            finally:
                if old is None:
                    del os.environ["TIMEBOOKS_SETTINGS_DIR"]
                else:
                    os.environ["TIMEBOOKS_SETTINGS_DIR"] = old


class FileNameTests(unittest.TestCase):
    """Review 12/22: files named after customers and businesses stayed in the log, above all without a workbook."""

    def test_document_names_and_folders_go(self) -> None:
        scrub = pr.scrub_for(None, None, home=r"C:\Users\Jo")
        for line in (
                r"2026-12-07 17:13:41,123 INFO Opened C:\Users\Jo\Documents\Acme Auto\Acme Auto Timecards 2026.xlsx",
                r"2026-12-07 17:13:41,123 INFO Opened E:\Acme Auto\Acme Auto 2026.xlsx",
                "2026-12-07 17:13:41,123 INFO Invoice \"Richard Berry invoice.pdf\" moved to Done",
                "2026-12-07 17:13:41,123 INFO Receipt pop-up filled from \"O'Brien Berry.PDF\": its text",
                "2026-12-07 17:13:41,123 WARNING Invoice Richard Berry.pdf couldn't be read with OCR",
                r"2026-12-07 17:13:41,123 ERROR No such file: 'C:\\Users\\Jo\\Acme Auto\\Richard Berry.jpg'",
                "2026-12-07 17:13:41,123 INFO called 555.123.4567, (555) 123-4567 and 555-123-4567"):
            out = scrub(line)
            for private in ("acme", "berry", "brien", "\\jo\\", "4567", "555"):
                self.assertNotIn(private, out.lower(), line)
            self.assertTrue(out.startswith("2026-12-07 17:13:41,123 "), out)   # when it happened stays

    def test_another_workbook_and_an_unknown_customer(self) -> None:
        scrub = pr.scrub_for(full_book(), WB, home=HOME)
        out = scrub(HOME + r"\Documents\TimeBooks\Other Shop Inc Timecards 2025.xlsx and \"Zed Young.pdf\"")
        self.assertNotIn("Other Shop", out)
        self.assertNotIn("Zed", out)

    def test_what_helps_stays(self) -> None:
        scrub = pr.scrub_for(None, None, home=r"C:\Users\Jo")
        for line in ('Receipt captured "waiting 20261207-171341-123456.pdf" (84123 bytes)',
                     'filled from "WorkFile (1).pdf": its text', "TimeBooks 1.10.0 on Windows (10.0.26100)",
                     '  File "timecard/ui/app.py", line 782, in poll'):
            self.assertEqual(scrub(line), line)


if __name__ == "__main__":
    unittest.main()
