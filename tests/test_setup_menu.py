"""The Settings menu (1.10): which setup steps show, which are greyed out, and the printer step's words."""
from __future__ import annotations

import unittest

from timecard import setup_menu as sm
from timecard.models import Company


def keys(company, windows=True, installed=True) -> list[str]:
    return [s.key for _title, rows in sm.menu(company, windows=windows, installed=installed) for s, _on in rows]


class SettingsMenuTests(unittest.TestCase):
    def test_every_step_shows_with_every_feature_on(self) -> None:
        c = Company(use_sales=True, use_expenses=True, use_timecards=True, use_payroll=True)
        self.assertEqual(keys(c), [s.key for _t, steps in sm.GROUPS for s in steps])

    def test_steps_of_features_that_are_off_are_left_out(self) -> None:
        c = Company(use_sales=False, use_expenses=False, use_timecards=False, use_payroll=False)
        got = keys(c)
        for gone in ("timebooks_printer", "receipt_popup", "alignment_test", "clock_qr", "phone_photos", "repeating"):
            self.assertNotIn(gone, got)
        titles = [t for t, _rows in sm.menu(c, windows=True, installed=True)]
        for empty in ("Printers", "Phones", "Repeating expenses"):   # a group with nothing left in it is dropped
            self.assertNotIn(empty, titles)

    def test_windows_and_installed_only_steps(self) -> None:
        c = Company(use_sales=True)
        self.assertNotIn("timebooks_printer", keys(c, windows=False))
        self.assertIn("receipt_popup", keys(c, windows=False))   # the pop-up setting itself works anywhere
        self.assertNotIn("start_with_windows", keys(c, installed=False))
        self.assertIn("start_with_windows", keys(c))

    def test_no_workbook_greys_out_what_needs_one(self) -> None:
        rows = {s.key: on for _t, rs in sm.menu(None, windows=True, installed=True) for s, on in rs}
        self.assertNotIn("receipt_popup", rows)   # features aren't known without a workbook
        self.assertFalse(rows["backup_now"])
        self.assertFalse(rows["company"])
        self.assertTrue(rows["restore"])
        self.assertTrue(rows["new_year"])
        self.assertTrue(rows["autosave"])

    def test_steps_on_locked_tabs_name_the_tab(self) -> None:
        by_key = {s.key: s for _t, steps in sm.GROUPS for s in steps}
        self.assertEqual(by_key["receipt_popup"].tab, "sales")
        self.assertEqual(by_key["clock_qr"].tab, "timecard")
        self.assertEqual(by_key["phone_photos"].tab, "expenses")
        self.assertEqual(by_key["repeating"].tab, "expenses")
        self.assertEqual(by_key["alignment_test"].tab, "payroll")
        self.assertEqual(by_key["company"].tab, "company")

    def test_printer_label(self) -> None:
        self.assertEqual(sm.printer_label("missing", ""), "Set Up TimeBooks Printer…")
        self.assertEqual(sm.printer_label("missing", "declined"), "Set Up TimeBooks Printer…")
        self.assertEqual(sm.printer_label("missing", "done"), "Set Up TimeBooks Printer Again…")
        self.assertEqual(sm.printer_label("moved", "done"), "Set Up TimeBooks Printer Again…")
        self.assertEqual(sm.printer_label("ok", ""), "Set Up TimeBooks Printer Again…")
        self.assertEqual(sm.printer_label("unknown", ""), "Set Up TimeBooks Printer…")


if __name__ == "__main__":
    unittest.main()
