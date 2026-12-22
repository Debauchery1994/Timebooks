"""2.0: the Home tab's figures and to-do list (home.py): only what's unlocked, late first."""
from __future__ import annotations

import unittest
from datetime import date, time
from decimal import Decimal

from timecard import home
from timecard.models import (
    Account, Employee, Expense, PayrollRecord, Reconciliation, Recurring, Sale, TimeEntry, Vendor,
)
from test_dashboard import _book

D = Decimal
ALL = {"dashboard", "expenses", "vendors", "payroll", "accounts", "employees", "company"}
TODAY = date(2026, 12, 6)   # a Sunday: the weekly pay period 11/23-11/29 has ended


def _home_book():
    b = _book()
    co = b.company
    co.use_vendors = True
    co.form_1099_threshold = 600
    b.recurring = [Recurring("R1", "Landlord", "Rent (property)", D("1200"), next_date=date(2026, 12, 15)),
                   Recurring("R2", "Phone Co", "Utilities", D("80"), next_date=date(2026, 12, 1)),     # overdue
                   Recurring("R3", "Insurer", "Insurance", D("900"), every="Yearly", next_date=date(2027, 6, 1)),
                   Recurring("R4", "Old", "Other", D("5"), next_date=date(2026, 12, 2), active=False)]
    b.vendors["V1"] = Vendor("V1", "Ace Glass", is_1099=True)
    b.expenses += [Expense("X9", date(2026, 10, 1), "Ace Glass", "Repairs & maintenance", D("650"),
                           payment_method="Check", vendor_id="V1"),
                   Expense("X10", date(2026, 11, 28), "Ace Glass", "Repairs & maintenance", D("50"),
                           payment_method="Check", vendor_id="V1")]
    b.employees = {"E1": Employee("E1", "Amy", "Bee"), "E2": Employee("E2", "Cal", "Dee"),
                   "E3": Employee("E3", "Own", "Er", pay_type="Owner"), "E4": Employee("E4", "Gone", "Away",
                                                                                     active=False)}
    for eid in ("E1", "E2", "E3", "E4"):
        b.entries[(eid, date(2026, 11, 24))] = TimeEntry(date(2026, 11, 24), eid, time(8), time(16))
    b.payroll.append(PayrollRecord(check_number=1003, check_date=date(2026, 12, 1), period_start=date(2026, 11, 23),
                                   period_end=date(2026, 11, 29), employee_id="E2", employee_name="Cal Dee",
                                   gross_pay=D("320"), net_pay=D("320")))
    b.accounts["A1"] = Account("A1", "Checking", opening_balance=D("5000"))
    b.accounts["A2"] = Account("A2", "Card", kind="Credit card")
    b.reconciliations.append(Reconciliation("A2", date(2026, 10, 31), D("0")))
    return b


class LockTests(unittest.TestCase):
    def test_nothing_locked_away_shows(self):
        h = home.build(_home_book(), set(), TODAY, backup_warning="No backup yet")
        self.assertIsNone(h.month)
        self.assertEqual((h.balances, h.waiting, h.coming_due), ([], [], []))
        self.assertEqual([i.tab for i in h.reminders], ["backup", "year_end"])   # backups and the year-end checklist: no figures
        text = " ".join(i.text for i in h.all_items)
        self.assertNotIn("$", text)

    def test_each_area_needs_its_tab(self):
        b = _home_book()
        for area in ("expenses", "vendors", "payroll", "accounts", "dashboard"):
            h = home.build(b, {area}, TODAY)
            tabs = {i.tab for i in h.all_items} - set(home.ACTIONS) - {""}
            self.assertLessEqual(tabs, {area}, area)
        self.assertEqual(home.build(b, {"accounts"}, TODAY).cash, D("5000"))

    def test_estimated_tax_needs_company_settings(self):
        b = _home_book()
        b.sales.append(Sale("S9", date(2026, 6, 1), "I9", "Big", D("90000"), D("0"), D("0")))
        h = home.build(b, ALL - {"company"}, date(2026, 12, 20))   # the household's income is in Company Settings
        self.assertFalse([i for i in h.coming_due if "estimated tax" in i.text])

    def test_1099_reminder_leaves_out_locked_vendors(self):
        h = home.build(_home_book(), ALL - {"vendors"}, TODAY)
        text = " ".join(i.text for i in h.all_items)
        self.assertNotIn("Ace Glass", text)

    def test_features_off_show_nothing(self):
        b = _home_book()
        b.company.use_expenses = b.company.use_vendors = b.company.use_payroll = False
        h = home.build(b, ALL, TODAY)
        self.assertFalse({"expenses", "vendors", "payroll"} & {i.tab for i in h.all_items})
        self.assertEqual(h.balances, [])


class ItemTests(unittest.TestCase):
    def setUp(self):
        self.h = home.build(_home_book(), ALL, TODAY, backup_warning="Last backup 12 days ago")

    def test_money(self):
        m, last = self.h.month, self.h.last_month
        self.assertEqual((m.start, m.end), (date(2026, 12, 1), TODAY))
        self.assertEqual((last.start, last.end, last.revenue), (date(2026, 11, 1), date(2026, 11, 30), D("451.00")))
        self.assertEqual([b.name for b in self.h.balances], ["Card", "Checking"])

    def test_waiting(self):
        [w] = self.h.waiting
        self.assertIn("1 expense to review", w.text)
        self.assertEqual((w.tab, w.amount), ("expenses", D("999")))

    def test_bills_and_repeats(self):
        due = {i.text.split(" (")[0].split(":")[0]: i for i in self.h.coming_due}
        self.assertEqual(due["Phone Co"].level, home.LATE)                 # due 12/01, before today
        self.assertEqual((due["Landlord"].level, due["Landlord"].when), (home.SOON, date(2026, 12, 15)))
        self.assertNotIn("Insurer", due)                                    # more than 30 days off
        self.assertNotIn("Old", due)                                        # not active
        self.assertIn("check the amount", due["Landlord"].text)            # how it comes due (1.10)
        bill = due["Pay Ace Glass by check"]
        self.assertEqual((bill.amount, bill.level), (D("700"), home.LATE))  # the oldest bill is over 30 days old
        self.assertIn("2 bills", bill.text)

    def test_unpaid_pay_period(self):
        [p] = [i for i in self.h.coming_due if i.tab == "payroll"]
        self.assertIn("11/23-11/29", p.text)
        self.assertIn("Amy Bee", p.text)
        for name in ("Cal Dee", "Own Er", "Gone Away"):   # paid, an owner, no longer here
            self.assertNotIn(name, p.text)

    def test_reminders(self):
        r = [i.text for i in self.h.reminders]
        self.assertTrue(r[0].startswith("Backups: Last backup 12 days ago"))   # late first
        self.assertIn("Reconcile Checking through 10/31/2026 (never reconciled)", r)   # 6th: November's not due
        self.assertFalse([t for t in r if t.startswith("Reconcile Card")])            # Card is through 10/31
        self.assertTrue([t for t in r if t.startswith("Year-end checklist for 2026")])
        [n] = [t for t in r if t.startswith("1099-NECs")]
        self.assertIn("1 person at or over", n)
        self.assertIn("no W-9 yet from Ace Glass", n)

    def test_late_first(self):
        levels = [home._ORDER[i.level] for i in self.h.coming_due]
        self.assertEqual(levels, sorted(levels))
        self.assertGreaterEqual(self.h.late, 3)

    def test_after_the_10th_last_month_is_due(self):
        h = home.build(_home_book(), {"accounts"}, date(2026, 12, 11))
        self.assertIn("Reconcile Card through 11/30/2026 (last through 10/31/2026)", [i.text for i in h.reminders])

    def test_estimated_tax(self):
        b = _home_book()
        b.sales.append(Sale("S9", date(2026, 6, 1), "I9", "Big", D("90000"), D("0"), D("0")))
        h = home.build(b, {"dashboard", "company"}, date(2026, 12, 20))
        tax = [i for i in h.coming_due if "estimated tax" in i.text]
        self.assertIn("about $", tax[0].text)
        self.assertIn("estimated from the profit so far", tax[0].text)
        self.assertEqual([i.text[:2] for i in tax], ["Q1", "Q2", "Q3", "Q4"])   # nothing paid: three late
        self.assertEqual([i.level for i in tax], [home.LATE] * 3 + [home.SOON])
        self.assertEqual(tax[-1].when, date(2027, 1, 15))

    def test_past_year_workbook(self):
        b = _home_book()
        h = home.build(b, ALL, date(2027, 3, 1))
        self.assertEqual((h.month.start, h.month.end), (date(2026, 12, 1), date(2026, 12, 31)))
        self.assertFalse([i for i in h.coming_due if i.tab == "payroll"])   # 2027's pay periods aren't this book's
        [ye] = [i for i in h.reminders if i.text.startswith("Year-end")]
        self.assertEqual(ye.level, home.LATE)



class SnoozeAndNoticeTests(unittest.TestCase):
    """1.10: items can be snoozed, come back when they change, and this PC's notices show under Reminders."""

    def test_snooze_hides_until_the_date_and_counts_it(self):
        b = _home_book()
        phone = next(i for i in home.build(b, ALL, TODAY).coming_due if i.ref == "R2")
        self.assertEqual((phone.kind, phone.level), ("repeat", home.LATE))
        b.company.home_snoozes = home.snooze("", phone, date(2026, 12, 13), TODAY)
        h = home.build(b, ALL, TODAY)
        self.assertNotIn("R2", [i.ref for i in h.coming_due])
        self.assertEqual((h.snoozed, h.snoozed_late), (1, 1))
        self.assertIn("R2", [i.ref for i in home.build(b, ALL, date(2026, 12, 13)).coming_due])   # snooze over

    def test_a_changed_item_comes_back(self):
        b = _home_book()
        phone = next(i for i in home.build(b, ALL, TODAY).coming_due if i.ref == "R2")
        b.company.home_snoozes = home.snooze("", phone, date(2027, 1, 1), TODAY)
        b.recurring[1].amount = D("95")
        self.assertIn("R2", [i.ref for i in home.build(b, ALL, TODAY).coming_due])

    def test_unreadable_snoozes_hide_nothing_and_ended_ones_are_dropped(self):
        b = _home_book()
        b.company.home_snoozes = "not json"
        self.assertEqual(home.build(b, ALL, TODAY).snoozed, 0)
        it = home.Item("x", "", kind="drafts")
        text = home.snooze('{"old:": {"until": "2026-01-01", "fp": "|"}}', it, date(2026, 12, 7), TODAY)
        self.assertEqual(list(home.read_snoozes(text)), ["drafts:"])

    def test_pc_notices_are_reminders(self):
        n = home.pc_notice("The drive D: is almost full (1.8 MB free).", "disk")
        h = home.build(_home_book(), set(), TODAY, notices=[n])
        self.assertIn(n, h.reminders)
        self.assertEqual(n.level, home.LATE)

    def test_every_item_has_a_kind(self):
        h = home.build(_home_book(), ALL, TODAY, backup_warning="No backup yet")
        self.assertEqual([i.text for i in h.all_items if not i.kind], [])


class SnoozeReviewTests(unittest.TestCase):
    """Found in the full 1.10 review (12/22): some snoozed items never came back when they got worse."""

    def test_a_worse_drive_or_backup_comes_back(self):
        b = _home_book()
        low = home.pc_notice("The drive D: is almost full (40 MB free).", "disk", late=False, state="low")
        pc = home.snooze("", low, date(2027, 1, 30), TODAY)
        less = home.pc_notice("The drive D: is almost full (38 MB free).", "disk", late=False, state="low")
        self.assertEqual(home.build(b, set(), TODAY, notices=[less], pc_snoozes=pc).snoozed, 1)
        worse = home.pc_notice("The drive D: is almost full (0.5 MB free).", "disk", state="critical")
        self.assertIn(worse, home.build(b, set(), TODAY, notices=[worse], pc_snoozes=pc).reminders)

        def backups(text, snoozes=""):
            return [i for i in home.build(b, set(), TODAY, backup_warning=text, pc_snoozes=snoozes).reminders
                    if i.kind == "backup"]
        pc = home.snooze("", backups("Last backup 8 days ago")[0], date(2027, 1, 30), TODAY)
        self.assertEqual(backups("Last backup 9 days ago", pc), [])            # the same warning a day later
        self.assertEqual(len(backups("Backup folder not connected", pc)), 1)

    def test_a_pc_notice_snoozed_in_the_workbook_hides_nothing_on_another_pc(self):
        b = _home_book()
        n = home.pc_notice("The drive D: is almost full.", "disk", state="low")
        b.company.home_snoozes = home.snooze("", n, date(2027, 1, 30), TODAY)
        self.assertIn(n, home.build(b, set(), TODAY, notices=[n]).reminders)


if __name__ == "__main__":
    unittest.main()
