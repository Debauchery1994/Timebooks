"""Fixes from the full 1.10 review (12/22), in the real window: two sales never share an ID, closing with the receipt
pop-up open keeps the receipt, and the repeating expense form saves what was typed.

Runs in a process of its own like test_receipt_popup_window (a TimeBooks window shows for a few seconds). Skipped where
there's no screen."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent

SCRIPT = r'''
import faulthandler, os, sys
faulthandler.dump_traceback_later(55, exit=True)      # a freeze fails the test instead of hanging it
sys.path.insert(0, sys.argv[1])
import tkinter as tk
try:
    tk.Tk().destroy()
except tk.TclError:
    print("NO SCREEN"); os._exit(0)
import ui_harness as h
from datetime import date, timedelta
from decimal import Decimal
from timecard import backup, diskspace, expenses, home, invoice_import, paths
from timecard.models import Account, Expense, Recurring, Vendor
from timecard.ui import expenses_tab as et, home_tab, sales_tab as st, vendor_checks_panel as vcp

def check(what, ok):
    print(("ok   " if ok else "BAD  ") + what, flush=True)

def grab():
    held = app.tk.splitlist(app.tk.call("grab", "current"))
    return str(held[0]) if held else ""

def put(entry, text):
    entry.delete(0, "end"); entry.insert(0, text)

app = h.launch(h.workbook(use_sales=True, use_expenses=True, use_vendors=True, use_payroll=True, company_name="Shop"))
book, today = app.book, date.today()
sys.excepthook = sys.__excepthook__   # the app's own only logs: a failed check must say why

# 1. a sale added while the pop-up waits, minimized: each keeps its own ID, and the Sales tab still draws
def fill(d, number):
    put(d.w["amount"], "100"); put(d.w["number"], number); d.ok()
def popup(d):
    d.withdraw(); h.pump(app, 0.1)
    h.answer(st.SaleDialog, lambda n: fill(n, "2"), 100)
    app.sales_tab.add()
    d.deiconify(); h.pump(app, 0.1)
    fill(d, "1")
h.answer(st.SaleDialog, popup, 1000)
check("the pop-up's sale is saved", app.sales_tab.receipt_printed() == "saved")
check("two sales, two IDs", len(book.sales) == 2 and len({s.sale_id for s in book.sales}) == 2)
app.sales_tab.refresh()
check("the Sales tab draws", len(app.sales_tab.tree.get_children()) == 3)
asked = len(h.asked)
def twin(d):
    d.sale.sale_id = book.sales[0].sale_id     # its ID was taken meanwhile: still the same receipt number
    fill(d, book.sales[0].number)
h.answer(st.SaleDialog, twin, 100)
h.reply("askyesno", False)
app.sales_tab.add()
check("the same receipt number is still noticed", any("already recorded" in m for _k, _t, m in h.asked[asked:]))

# 2. another receipt while someone is typing in the pop-up: the cursor stays where it is
def typing(d):
    d.w["amount"].focus_force(); app.update()
    d.set_waiting(1); app.update()
    check("the cursor stays in the amount", d.focus_get() is d.w["amount"])
h.answer(st.SaleDialog, typing, 300)
app.sales_tab.receipt_printed()

# 3. Repeating: the typed date is saved, a past one asks first, and the list is modal again after the form
def list_dialog(act, **kw):
    h.answer(et.RecurringDialog, act, kw.pop("delay", 200))
    app.expenses_tab.manage_recurring(**kw)
soon = today + timedelta(days=9)
def new(d):
    d.w["vendor"].set("Rent"); put(d.w["amount"], "500"); put(d.w["next"], soon.isoformat()); d.ok()
def add(d):
    h.answer(et.RecurringEditDialog, new, 100)
    d.add(); app.update()
    check("the typed date is the one saved", book.recurring[-1].next_date == soon)
    check("the list is modal again", grab() == str(d))
    d.ok()
list_dialog(add)
if today.month > 2:
    past = date(today.year, today.month - 2, 1)
    def back(d):
        put(d.w["next"], past.isoformat()); d.v_when.set(expenses.RECORD); d.ok()
    def edit(d):
        h.answer(et.RecurringEditDialog, back, 100)
        h.reply("askyesno", False)
        d.tree.selection_set(book.recurring[-1].recurring_id); d.edit()
        check("a past date asks, and No adds nothing", book.recurring[-1].next_date == soon
              and "are added now" in h.asked[-1][2])
        d.ok()
    list_dialog(edit)
check("nothing was recorded", not book.expenses)

# 4. Make This Repeat: the form opens over a list that can be seen
seen = []
h.answer(et.RecurringEditDialog, lambda d: seen.append(bool(d.winfo_viewable() and d.master.winfo_viewable())), 100)
list_dialog(lambda d: d.ok(), start_with=Recurring("", "Cleaner", next_date=soon), delay=1000)
check("the form is over a visible list", seen == [True])

# 5. a bill comes due with Expenses locked: no name or amount
said = []
app.status = lambda msg, error=False: said.append(msg)
app.expenses_tab.locked, was = True, app.expenses_tab.locked
book.recurring[:] = [Recurring("R009", "Power Co", amount=Decimal("140"), next_date=today, when_due=expenses.RECORD)]
app.expenses_tab.add_due_recurring()
app.expenses_tab.locked = was
check("locked: only a count", len(said) == 1 and "Power" not in said[0] and "140" not in said[0])

# 6. a new expense: what the first vendor filled in doesn't stay for the second
book.accounts["A1"] = Account("A1", "Checking")
book.vendors["V1"] = Vendor("V1", "Ace Glass", default_category="Supplies", last_method="Check", last_account_id="A1")
book.vendors["V2"] = Vendor("V2", "Bolt Co")
start = Expense("X9", today)
def vendors(d):
    first = d.w["method"].get()
    d.w["vendor"].set("Ace Glass"); d._suggest_category()
    check("the vendor's way of paying fills in", (d.w["method"].get(), d.w["category"].get()) == ("Check", "Supplies")
          and d.w["account_paid"].get() == "Checking")
    d.w["vendor"].set("Bolt Co"); d._suggest_category()
    check("and goes with another vendor", (d.w["method"].get(), d.w["category"].get(), d.w["account_paid"].get())
          == (first, "", "(not said)"))
    d.w["method"].set("Cash"); d.w["vendor"].set("Ace Glass"); d._suggest_category()
    check("a choice made by hand stays", d.w["method"].get() == "Cash")
h.answer(et.ExpenseDialog, vendors, 100)
et.ExpenseDialog(app, book, start).show()

# 6b. recording a "remind me" bill moves it on at once: Home doesn't go on calling it due
book.recurring[:] = [Recurring("R010", "Power Co", "Utilities", Decimal("140"), next_date=today,
                               when_due=expenses.REMIND)]
def pay_it(d):
    d.w["vendor"].set("Power Co"); d.w["category"].set("Utilities"); put(d.w["amount"], "140"); d.ok()
h.answer(et.ExpenseDialog, pay_it, 100)
kept = len(book.expenses)
app.expenses_tab._save_dialog(Expense(expenses.next_expense_id(book.expenses), today), new=True)
check("a reminder that's recorded moves on", len(book.expenses) == kept + 1 and book.recurring[0].next_date > today)
del book.expenses[kept:]
book.recurring[:] = []

# 6b2. a repeating expense that comes due while saving another is said too, not hidden behind "Added ..."
book.recurring[:] = [Recurring("R011", "Landlord", "Rent", Decimal("900"), next_date=today, when_due=expenses.RECORD)]
h.answer(et.ExpenseDialog, pay_it, 100)
kept, said[:] = len(book.expenses), []
app.expenses_tab._save_dialog(Expense(expenses.next_expense_id(book.expenses), today), new=True)
check("the status says what came due as well", said and said[-1].startswith("Added") and "came due" in said[-1])
del book.expenses[kept:]
book.recurring[:] = []

# 6c. the Vendors form lists the workbook's accounts before any vendor is picked, and keeps what was picked
vt = app.vendors_tab
vt.refresh()
check("Usually paid from lists the accounts", "Checking" in vt.cb_paid_from["values"])
vt.cb_paid_from.set("Checking"); vt.refresh()
check("and keeps the one picked", vt.cb_paid_from.get() == "Checking")

# 7. Home's "Pay by check" for a vendor who's no longer active opens that vendor, never another one
book.expenses.append(Expense("X0100", today, vendor="Ace Glass", vendor_id="V1", amount=Decimal("40"),
                             payment_method="Check"))
book.vendors["V1"].active = False
panel, paid = app.payroll_tab.vendor_panel, []
panel.refresh(); panel.cb_vendor.current(panel.vendor_ids.index("V2"))
class Pay:
    def __init__(self, _m, _b, v, tick_all=False): paid.append(v.vendor_id)
    def show(self): return None
vcp.PayBillsDialog = Pay
panel.pay("V1"); panel.pay("V-gone")
check("the right vendor, or none", paid == ["V1"])

# 8. a snooze about this PC stays on this PC
app._space = diskspace.Space(diskspace.LOW, 10 ** 7, 99, "the drive D:")
app.home_tab.refresh()
n = next(i for i in app.home_tab.items.values() if i.kind == "disk")
app.home_tab._selected = lambda: n
home_tab.SnoozeDialog.show = lambda self: (self.destroy(), today + timedelta(days=3))[1]
app.home_tab.snooze_selected()
check("snoozed in the settings, not the workbook", "disk" in app.settings.data["home_snoozes"]
      and "disk" not in book.company.home_snoozes and "disk" not in [i.kind for i in app.home_tab.items.values()])
app.home_tab.unsnooze_all()
check("and shown again", "disk" in [i.kind for i in app.home_tab.items.values()])

# 9. setting up the printer from the Receipt Pop-up window: OK keeps the new invoice folder, a chosen one stays
def printer(d):
    d.printer_set_up(True, "ok", str(h.TMP)); d.cb.set("Receipts"); d.ok()
h.answer(st.ReceiptPopupDialog, printer, 100)
r = st.ReceiptPopupDialog(app, True, "Receipts", str(paths.downloads_dir()), "missing", lambda d: None).show()
check("OK keeps the folder setup chose", r is not None and r[2] == str(h.TMP))
app.settings.invoice_dir = h.TMP
check("a folder the owner chose stays", not app._default_invoice_dir())
app.settings.invoice_dir = ""
check("Downloads is the default", app._default_invoice_dir())

# 10. going back: the older version isn't offered this one again at once, and Setup's copy of the workbook is named
from timecard import __version__, previous_version
from timecard.ui import app as appmod
copy = backup.before_update(book.path, book.path.parent, "9.9.9")
started, closed = [], []
real = (previous_version.available, previous_version.stage_helper, appmod.subprocess.Popen, app._close)
previous_version.available = lambda *_a: "1.9.0"
previous_version.stage_helper = lambda _f: h.TMP / "TimeBooks.exe"
appmod.subprocess.Popen = lambda *a, **k: started.append(k)
app._close = lambda: closed.append(app.settings.data["skip_version"])
app.confirm_discard = lambda: True
sys.frozen = True
app.go_back()
del sys.frozen
previous_version.available, previous_version.stage_helper, appmod.subprocess.Popen, app._close = real
check("goes back without offering this version again", len(started) == 1 and closed == [__version__])
check("and names the copy from before the update", str(copy) in h.asked[-1][2])

# 11. TimeBooks is closed with the pop-up open: the receipt isn't filed as skipped (last: the window is gone after)
inbox = paths.receipt_inbox_dir(); inbox.mkdir(parents=True, exist_ok=True)
pdf = inbox / "printed 20261222-101010.pdf"
pdf.write_bytes(b"%PDF-1.4")
app.settings.data["receipt_popup"] = True
h.answer(st.SaleDialog, lambda d: app._close(), 300)
app._ask_inbox(pdf)
check("the receipt is asked about next time", pdf.exists() and not (inbox / "Skipped").exists())
print("DONE", flush=True)
os._exit(0)
'''


class ReviewWindowTests(unittest.TestCase):
    def test_in_the_real_window(self) -> None:
        r = subprocess.run([sys.executable, "-c", SCRIPT, str(TESTS)], capture_output=True, text=True, timeout=90)
        if "NO SCREEN" in r.stdout:
            self.skipTest("no screen")
        lines = r.stdout.splitlines()
        self.assertEqual([ln for ln in lines if ln.startswith("BAD")], [], r.stdout + r.stderr)
        self.assertIn("DONE", lines, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
