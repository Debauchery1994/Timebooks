"""1.10: the setup checklist's rows and the receipt pop-up's Home warning (setup_check.py)."""
from __future__ import annotations

import unittest

from timecard import setup_check as sc


def facts(**kw) -> sc.Facts:
    base = dict(sales_on=True, printer_asked="done", printer_state="ok", popup_on=True,
                receipt_printer="EPSON TM-T20III", receipt_printer_port="USB001", has_pin=True, has_question=True,
                company_name="Acme", company_address="1 Main St")
    base.update(kw)
    return sc.Facts(**base)


class PopupProblemTests(unittest.TestCase):
    def test_all_well(self) -> None:
        self.assertEqual(sc.popup_problem(facts()), "")

    def test_printer_gone_or_moved(self) -> None:
        self.assertIn("isn't on this PC any more", sc.popup_problem(facts(printer_state="missing")))
        self.assertIn("old folder", sc.popup_problem(facts(printer_state="moved")))
        self.assertIn("Set Up TimeBooks Printer Again", sc.popup_problem(facts(printer_state="moved")))
        self.assertEqual(sc.popup_problem(facts(printer_asked="declined", printer_state="missing")), "")

    def test_receipt_printer_gone_and_watch_stopped(self) -> None:
        self.assertIn("EPSON TM-T20III", sc.popup_problem(facts(receipt_printer_port="")))
        self.assertEqual(sc.popup_problem(facts(receipt_printer_port=None)), "")   # Windows couldn't say: no alarm
        self.assertIn("stopped (the printer went away)", sc.popup_problem(facts(watch_error="the printer went away.")))

    def test_off_on_purpose_or_no_sales(self) -> None:
        self.assertEqual(sc.popup_problem(facts(popup_on=False, printer_asked="")), "")
        self.assertEqual(sc.popup_problem(facts(sales_on=False, printer_state="missing")), "")


class RowTests(unittest.TestCase):
    def keys(self, f: sc.Facts) -> dict[str, sc.Row]:
        return {r.key: r for r in sc.rows(f)}

    def test_rows_and_fixes(self) -> None:
        rows = self.keys(facts(backup_warning="No backup yet", has_question=False, timeclock_on=True,
                               starts_with_windows=False))
        self.assertEqual(rows["backup"].state, sc.BAD)
        self.assertEqual(rows["backup"].fix, "backup_settings")
        self.assertEqual(rows["question"].state, sc.BAD)
        self.assertEqual((rows["clock"].state, rows["clock"].detail), (sc.BAD, "Off"))
        self.assertEqual(rows["startup"].state, sc.BAD)
        self.assertEqual(rows["timebooks_printer"].state, sc.OK)
        self.assertEqual(rows["company"].state, sc.OK)

    def test_features_off_leave_rows_out(self) -> None:
        rows = self.keys(facts(sales_on=False, timeclock_on=False, starts_with_windows=None))
        for gone in ("timebooks_printer", "receipt_popup", "clock", "startup"):
            self.assertNotIn(gone, rows)

    def test_company_details_say_what_is_missing_never_the_numbers(self) -> None:
        r = self.keys(facts(company_address="", payroll_on=True, bank_filled=False))["company"]
        self.assertEqual(r.detail, "Missing: address, bank details for checks")
        r = self.keys(facts(payroll_on=True, bank_filled=True))["company"]
        self.assertEqual((r.state, r.detail), (sc.OK, "Filled in"))

    def test_unknown_printer_state(self) -> None:
        self.assertEqual(self.keys(facts(printer_state="unknown"))["timebooks_printer"].state, sc.UNKNOWN)
        self.assertNotIn("timebooks_printer", self.keys(facts(windows=False)))


if __name__ == "__main__":
    unittest.main()
