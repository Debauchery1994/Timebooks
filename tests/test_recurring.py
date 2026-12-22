"""Recurring expenses: due dates, drafts when they come due (never twice), and the Recurring sheet."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from timecard import expenses
from timecard.models import Company, Expense, Recurring
from timecard.storage import TimecardBook


class DueDateTests(unittest.TestCase):
    def test_month_end_days_and_periods(self) -> None:
        self.assertEqual(expenses.add_period(date(2026, 1, 31), "Monthly"), date(2026, 2, 28))
        self.assertEqual(expenses.add_period(date(2026, 2, 28), "Monthly", 31), date(2026, 3, 31))   # back to the 31st
        self.assertEqual(expenses.add_period(date(2026, 11, 15), "Quarterly"), date(2027, 2, 15))
        self.assertEqual(expenses.add_period(date(2028, 2, 29), "Yearly"), date(2029, 2, 28))


class DueDraftTests(unittest.TestCase):
    def setUp(self) -> None:
        rent = Expense("X0001", date(2026, 7, 31), vendor="Landlord", category="Rent (property)",
                       amount=Decimal("1200.00"), payment_method="Check")
        self.rec = expenses.recurring_from(rent, "Monthly", "R001")
        self.existing = [rent]

    def test_catches_up_once_per_period_as_drafts(self) -> None:
        drafts = expenses.due_drafts([self.rec], self.existing, date(2026, 10, 30))
        self.assertEqual([d.expense_date for d in drafts], [date(2026, 8, 31), date(2026, 9, 30)])
        self.assertTrue(all(d.status == "Draft" and d.recurring_id == "R001" for d in drafts))
        self.assertEqual(self.rec.next_date, date(2026, 10, 31))
        self.assertEqual(len({d.expense_id for d in drafts} | {"X0001"}), 3)
        self.assertEqual(expenses.due_drafts([self.rec], self.existing + drafts, date(2026, 10, 30)), [])

    def test_never_added_twice_for_a_period_already_there(self) -> None:
        already = Expense("X0009", date(2026, 8, 31), vendor="Landlord", recurring_id="R001")
        drafts = expenses.due_drafts([self.rec], self.existing + [already], date(2026, 9, 1))
        self.assertEqual(drafts, [])
        self.assertEqual(self.rec.next_date, date(2026, 9, 30))

    def test_stopped_ones_add_nothing(self) -> None:
        self.rec.active = False
        self.assertEqual(expenses.due_drafts([self.rec], self.existing, date(2027, 1, 1)), [])


class RecurringStorageTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "b.xlsx"
            b = TimecardBook.new(Company(year=2026))
            b.recurring.append(Recurring("R001", "Landlord", "Rent (property)", Decimal("1200.00"), "Check", "",
                                         "Monthly", date(2026, 11, 30), True, 31))
            b.expenses.append(Expense("X0001", date(2026, 10, 31), vendor="Landlord", recurring_id="R001"))
            b.save(path)
            got = TimecardBook.load(path)
            r = got.recurring[0]
            self.assertEqual((r.vendor, r.amount, r.every, r.next_date, r.active, r.day),
                             ("Landlord", Decimal("1200.00"), "Monthly", date(2026, 11, 30), True, 31))
            self.assertEqual(got.expenses[0].recurring_id, "R001")



def monthly(when_due: str, vendor: str = "Power Co", nxt: date = date(2026, 3, 15), **kw) -> Recurring:
    return Recurring("R001", vendor, "Utilities", Decimal("140.00"), "Bank transfer", "", "Monthly", nxt, True, 15,
                     when_due=when_due, account_id="A01", **kw)


class WhenDueTests(unittest.TestCase):
    """1.10: what happens when one comes due."""

    def test_record_adds_an_approved_expense_with_its_account(self) -> None:
        r = monthly(expenses.RECORD)
        added = expenses.due_drafts([r], [], date(2026, 3, 20))
        self.assertEqual(len(added), 1)
        e = added[0]
        self.assertEqual((e.status, e.expense_date, e.account_id, e.amount), ("Approved", date(2026, 3, 15), "A01",
                                                                            Decimal("140.00")))
        self.assertEqual(r.next_date, date(2026, 4, 15))
        self.assertIn("recorded Power Co $140.00", expenses.added_message(added))

    def test_check_adds_a_draft(self) -> None:
        added = expenses.due_drafts([monthly(expenses.CHECK)], [], date(2026, 3, 20))
        self.assertEqual([e.status for e in added], ["Draft"])
        self.assertIn("1 draft to check", expenses.added_message(added))

    def test_remind_adds_nothing_and_stays_due_until_paid(self) -> None:
        r = monthly(expenses.REMIND)
        self.assertEqual(expenses.due_drafts([r], [], date(2026, 4, 30)), [])
        self.assertEqual(r.next_date, date(2026, 3, 15))                     # still due: Home shows it late
        self.assertEqual(expenses.coming_due([r], date(2026, 4, 30)), [r])
        far = Expense("X0001", date(2026, 3, 4), vendor="power co", amount=Decimal("151.20"))   # 11 days before
        self.assertEqual(expenses.due_drafts([r], [far], date(2026, 4, 30)), [])
        self.assertEqual(r.next_date, date(2026, 3, 15))
        paid = Expense("X0002", date(2026, 3, 10), vendor="Power Co", amount=Decimal("151.20"))   # 5 days early
        self.assertEqual(expenses.due_drafts([r], [paid], date(2026, 4, 30)), [])
        self.assertEqual(r.next_date, date(2026, 4, 15))                     # moved on; April isn't paid yet

    def test_old_workbooks_and_unknown_values_check(self) -> None:
        self.assertEqual(Recurring("R001", "X").when_due, expenses.CHECK)
        e = Expense("X0001", date(2026, 1, 5), vendor="X", amount=Decimal("1"))
        self.assertEqual(expenses.recurring_from(e, "Monthly", "R001", "sometimes").when_due, expenses.CHECK)


class CatchUpTests(unittest.TestCase):
    def test_each_missed_period_once_on_its_own_date(self) -> None:
        r = monthly(expenses.RECORD, nxt=date(2026, 1, 15))
        added = expenses.due_drafts([r], [], date(2026, 4, 20))
        self.assertEqual([e.expense_date for e in added], [date(2026, 1, 15), date(2026, 2, 15), date(2026, 3, 15),
                                                           date(2026, 4, 15)])
        self.assertEqual(len({e.expense_id for e in added}), 4)
        self.assertEqual(expenses.due_drafts([r], added, date(2026, 4, 20)), [])

    def test_weekly_and_every_two_weeks(self) -> None:
        self.assertEqual(expenses.add_period(date(2026, 2, 26), "Weekly"), date(2026, 3, 5))
        self.assertEqual(expenses.add_period(date(2028, 2, 22), "Every 2 weeks"), date(2028, 3, 7))   # past Feb 29
        self.assertEqual(expenses.add_period(date(2026, 12, 25), "Weekly"), date(2027, 1, 1))
        e = Expense("X0001", date(2026, 1, 30), vendor="Cleaner", amount=Decimal("80"))
        r = expenses.recurring_from(e, "Every 2 weeks", "R001", expenses.RECORD)
        self.assertEqual(r.next_date, date(2026, 2, 13))
        added = expenses.due_drafts([r], [e], date(2026, 3, 31))
        self.assertEqual([x.expense_date for x in added], [date(2026, 2, 13), date(2026, 2, 27), date(2026, 3, 13),
                                                           date(2026, 3, 27)])   # the anchor day doesn't pull it

    def test_month_ends_keep_their_day(self) -> None:
        r = monthly(expenses.RECORD, nxt=date(2028, 1, 31))
        r.day = 31
        added = expenses.due_drafts([r], [], date(2028, 4, 30))
        self.assertEqual([e.expense_date for e in added], [date(2028, 1, 31), date(2028, 2, 29), date(2028, 3, 31),
                                                           date(2028, 4, 30)])


class ClosedMonthTests(unittest.TestCase):
    def test_due_in_a_closed_month_goes_on_the_first_open_day_with_a_note(self) -> None:
        r = monthly(expenses.RECORD, nxt=date(2026, 3, 15))
        added = expenses.due_drafts([r], [], date(2026, 4, 20), closed_through=date(2026, 3, 31))
        self.assertEqual([e.expense_date for e in added], [date(2026, 4, 1), date(2026, 4, 15)])
        self.assertIn("due 03/15/2026", added[0].memo)
        self.assertEqual(added[1].memo, "")
        r.next_date = date(2026, 3, 15)   # asked again (say the next date was put back): never added twice
        self.assertEqual(expenses.due_drafts([r], added, date(2026, 4, 20), closed_through=date(2026, 3, 31)), [])

    def test_a_closed_year_gets_nothing(self) -> None:
        r = monthly(expenses.CHECK, nxt=date(2026, 12, 15))
        self.assertEqual(expenses.due_drafts([r], [], date(2026, 12, 31), closed_through=date(2026, 12, 31)), [])


class EditAndDeleteTests(unittest.TestCase):
    def test_editing_changes_the_future_only(self) -> None:
        r = monthly(expenses.RECORD, nxt=date(2026, 1, 15))
        first = expenses.due_drafts([r], [], date(2026, 1, 20))
        r.amount = Decimal("155.00")
        later = expenses.due_drafts([r], first, date(2026, 2, 20))
        self.assertEqual([e.amount for e in first + later], [Decimal("140.00"), Decimal("155.00")])

    def test_delete_keeps_past_expenses_and_never_reuses_the_id(self) -> None:
        r = monthly(expenses.RECORD, nxt=date(2026, 1, 15))
        items = [r]
        past = expenses.due_drafts(items, [], date(2026, 1, 20))
        self.assertIs(expenses.delete_recurring(items, "R001"), r)
        self.assertEqual(items, [])
        self.assertEqual(past[0].recurring_id, "R001")
        self.assertEqual(expenses.next_recurring_id(items, past), "R002")

    def test_make_a_vendor_repeat_from_their_last_expense(self) -> None:
        old = Expense("X0001", date(2026, 2, 3), vendor="Landlord", category="Rent (property)",
                      amount=Decimal("1200"), payment_method="Check", account_id="A02")
        r = expenses.recurring_for_vendor("Landlord", [old], "R001", date(2026, 5, 1))
        self.assertEqual((r.category, r.amount, r.payment_method, r.account_id, r.next_date),
                         ("Rent (property)", Decimal("1200"), "Check", "A02", date(2026, 5, 3)))   # not March: it's May
        new = expenses.recurring_for_vendor("New Co", [old], "R002", date(2026, 5, 1))
        self.assertEqual((new.vendor, new.next_date, new.amount), ("New Co", date(2026, 6, 1), Decimal("0")))


class NewColumnsStorageTests(unittest.TestCase):
    def test_when_due_and_account_round_trip_and_old_sheets_check(self) -> None:
        import openpyxl
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "b.xlsx"
            b = TimecardBook.new(Company(year=2026))
            b.recurring.append(monthly(expenses.REMIND))
            w = monthly(expenses.RECORD, vendor="Cleaner")
            w.recurring_id, w.every = "R002", "Every 2 weeks"
            b.recurring.append(w)
            b.save(path)
            got = TimecardBook.load(path).recurring
            self.assertEqual([(r.when_due, r.account_id, r.every) for r in got],
                             [("remind", "A01", "Monthly"), ("record", "A01", "Every 2 weeks")])
            wb = openpyxl.load_workbook(path)   # a Recurring sheet from before 1.10: no WhenDue / AccountID
            ws = wb["Recurring"]
            heads = [c.value for c in ws[1]]
            for name in ("AccountID", "WhenDue"):
                ws.delete_cols(heads.index(name) + 1)
            wb.save(path)
            got = TimecardBook.load(path).recurring
            self.assertEqual([(r.when_due, r.account_id) for r in got], [("check", ""), ("check", "")])


class ListActionTests(unittest.TestCase):
    def test_restart_starts_from_today_and_skip_moves_one_period(self) -> None:
        r = monthly(expenses.CHECK, nxt=date(2026, 1, 15))
        r.active = False
        expenses.restart(r, date(2026, 5, 20))
        self.assertEqual((r.active, r.next_date), (True, date(2026, 6, 15)))
        expenses.skip_next(r)
        self.assertEqual(r.next_date, date(2026, 7, 15))

    def test_due_day_and_form_checks(self) -> None:
        self.assertEqual(expenses.due_on_day(date(2026, 2, 10), "Monthly", 31), (date(2026, 2, 28), 31))
        self.assertEqual(expenses.due_on_day(date(2026, 2, 10), "Weekly", 31), (date(2026, 2, 10), 0))
        r = monthly(expenses.RECORD)
        self.assertIsNone(expenses.check_recurring(r))
        r.vendor = " "
        self.assertIn("who", expenses.check_recurring(r))

    def test_one_payment_never_counts_for_two_weekly_bills(self) -> None:
        for every, first, second in (("Weekly", date(2026, 12, 1), date(2026, 12, 8)),
                                     ("Every 2 weeks", date(2026, 12, 1), date(2026, 12, 15))):
            r = Recurring("R001", "Cleaner", amount=Decimal("50"), every=every, next_date=first,
                          when_due=expenses.REMIND)
            paid = [Expense("X0001", first + timedelta(days=2), vendor="Cleaner", amount=Decimal("50"))]
            expenses.due_drafts([r], paid, second + timedelta(days=1))
            self.assertEqual(r.next_date, second, every)   # the second one is still to pay

    def test_last_years_bills_are_never_added_to_the_new_years_workbook(self) -> None:
        for when in (expenses.RECORD, expenses.CHECK):
            r = Recurring("R001", "Landlord", amount=Decimal("1200"), next_date=date(2026, 12, 1), day=1,
                          when_due=when)
            self.assertEqual(expenses.due_drafts([r], [], date(2026, 12, 20), year=2027), [])
            self.assertEqual(r.next_date, date(2027, 1, 1))
            added = expenses.due_drafts([r], [], date(2027, 1, 5), year=2027)
            self.assertEqual([e.expense_date for e in added], [date(2027, 1, 1)])


class ReviewFixTests(unittest.TestCase):
    """Found in the full 1.10 review (12/22)."""

    def test_the_date_typed_is_the_date_saved(self) -> None:
        was = Recurring("R001", "Rent", next_date=date(2027, 1, 22), day=22)
        self.assertEqual(expenses.typed_due(date(2027, 1, 1), "Monthly", "22", was), (date(2027, 1, 1), 1))
        self.assertEqual(expenses.typed_due(date(2026, 12, 28), "Monthly", "22", was), (date(2026, 12, 28), 28))
        self.assertEqual(expenses.typed_due(date(2027, 1, 22), "Monthly", "5", was), (date(2027, 1, 5), 5))
        self.assertEqual(expenses.typed_due(date(2027, 1, 22), "Monthly", "", was), (date(2027, 1, 22), 22))
        end = Recurring("R001", "Rent", next_date=date(2026, 2, 28), day=31)   # nothing changed: still month ends
        self.assertEqual(expenses.typed_due(date(2026, 2, 28), "Monthly", "31", end), (date(2026, 2, 28), 31))

    def test_make_this_repeat_never_starts_in_the_past(self) -> None:
        old = Expense("X0001", date(2026, 3, 5), vendor="Rent Co", amount=Decimal("500"))
        today = date(2026, 12, 22)
        r = expenses.recurring_for_vendor("Rent Co", [old], "R001", today)
        self.assertEqual(r.next_date, date(2027, 1, 5))
        r.when_due = expenses.RECORD
        self.assertEqual(expenses.due_drafts([r], [old], today), [])

    def test_counting_what_a_past_date_adds_changes_nothing(self) -> None:
        r = Recurring("R001", "Rent Co", amount=Decimal("500"), next_date=date(2026, 4, 5), day=5,
                      when_due=expenses.RECORD)
        self.assertEqual(len(expenses.added_at_once(r, [], date(2026, 12, 22), None, 2026)), 9)
        self.assertEqual(r.next_date, date(2026, 4, 5))

    def test_a_locked_tab_says_no_names_or_amounts(self) -> None:
        r = Recurring("R001", "Power Co", amount=Decimal("140"), next_date=date(2026, 3, 1), when_due=expenses.RECORD)
        text = expenses.added_message(expenses.due_drafts([r], [], date(2026, 3, 1)), private=True)
        self.assertEqual(text, "1 repeating expense came due and was added (Expenses tab).")

    def test_reminders_paid_late_every_month_keep_up(self) -> None:
        r = Recurring("R001", "Phone", amount=Decimal("90"), next_date=date(2026, 3, 1), day=1,
                      when_due=expenses.REMIND)
        paid = [Expense(f"X{m:04d}", date(2026, m, 12), vendor="Phone", amount=Decimal("90")) for m in range(3, 13)]
        expenses.due_drafts([r], paid, date(2026, 12, 22))
        self.assertEqual(r.next_date, date(2027, 1, 1))
        r.next_date = date(2026, 3, 1)
        expenses.due_drafts([r], paid[:1], date(2026, 12, 22))
        self.assertEqual(r.next_date, date(2026, 4, 1))   # one payment, one bill

    def test_a_bill_moved_out_of_a_closed_month_doesnt_hide_the_next_one(self) -> None:
        r = Recurring("R001", "Cleaner", amount=Decimal("50"), every="Weekly", next_date=date(2026, 3, 25))
        closed = date(2026, 3, 31)
        first = expenses.due_drafts([r], [], date(2026, 3, 31), closed)
        self.assertEqual([e.expense_date for e in first], [date(2026, 4, 1)])
        second = expenses.due_drafts([r], first, date(2026, 4, 1), closed)
        self.assertEqual([(e.expense_date, e.memo) for e in second], [(date(2026, 4, 1), "")])
        r.next_date = date(2026, 3, 25)                                        # and neither is added again
        self.assertEqual(expenses.due_drafts([r], first + second, date(2026, 4, 1), closed), [])


if __name__ == "__main__":
    unittest.main()
