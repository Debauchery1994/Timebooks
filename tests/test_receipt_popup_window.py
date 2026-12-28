"""The receipt pop-up in the real window (12/18: TimeBooks froze when a receipt printed with a list dropped down).

Runs in a process of its own (tests/ui_harness.py points the settings at a temp folder for the whole process), so a
TimeBooks window shows for a few seconds. Skipped where there's no screen."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent

SCRIPT = r'''
import faulthandler, logging, os, sys
faulthandler.dump_traceback_later(45, exit=True)      # a freeze fails the test instead of hanging it
sys.path.insert(0, sys.argv[1])
import tkinter as tk
try:
    tk.Tk().destroy()
except tk.TclError:
    print("NO SCREEN"); os._exit(0)
import ui_harness as h
from timecard import invoice_import
from timecard.ui import app as appmod, expenses_tab, sales_tab

errors = []
class Seen(logging.Handler):
    def emit(self, record):
        if record.levelno >= logging.ERROR:
            errors.append(record.getMessage())
logging.getLogger("timecard").addHandler(Seen())

def check(what, ok):
    print(("ok   " if ok else "BAD  ") + what, flush=True)

def grab():
    held = app.tk.splitlist(app.tk.call("grab", "current"))
    return str(held[0]) if held else ""

def first_combo(w):
    for c in w.winfo_children():
        if c.winfo_class() == "TCombobox" and c.winfo_viewable():
            return c
        found = first_combo(c)
        if found is not None:
            return found

def while_open(act):
    """Run act(pop-up) once it's open, then Skip it: a pop-up left open would wait for ever."""
    def go():
        d = app.sales_tab.popup
        if d is None:
            app.after(100, go)
            return
        try:
            act(d)
        except Exception as exc:
            check(f"{act.__name__}: {exc!r}", False)
        finally:
            d.cancel()
    app.after(100, go)

def receipt():
    app._receipt_pending += 1
    app._schedule_receipt_poll()

app = h.launch(h.workbook(use_sales=True, company_name="Shop"))
app.settings.data["receipt_popup"] = True

# 1. a receipt prints while a list is dropped down: it waits, nothing is logged, and it asks once the list closes
combo = first_combo(app)
app.tk.call("ttk::combobox::Post", combo)
receipt()
h.pump(app, 1)
check("waits while a list is open", app.sales_tab.popup is None and app._receipt_pending == 1)
check("no error while a list is open", not errors)
shown = []
def visible(d):
    app.update()
    shown.append(bool(d.winfo_viewable()))
while_open(visible)
app.tk.call("ttk::combobox::Unpost", combo)
h.pump(app, 1)
check("shows once the list closes", shown == [True])

# 2. another receipt while the pop-up's own list is open: counted, and the pop-up isn't raised over the list
def own_list(d):
    raised = []
    d.bring_to_front = lambda focus=True: raised.append(focus)
    app.tk.call("ttk::combobox::Post", d.w["paid"])
    app.update()        # the list takes the grab when it's drawn (<Map>), as it has by the time a receipt comes in
    d.set_waiting(1)
    check("own list open: counted, not raised", d.v_waiting.get().startswith("1 more") and not raised)
    app.tk.call("ttk::combobox::Unpost", d.w["paid"])
    d.set_waiting(2)
    check("own list closed: raised", bool(raised))
while_open(own_list)
receipt()
h.pump(app, 1)

# 3. hidden or minimized, the pop-up lets go of the main window, and takes it back when it's shown again
def hidden(d):
    app.update()
    check("holds the grab while shown", grab() == str(d))
    d.withdraw(); app.update()
    check("hidden: lets the main window take clicks", grab() == "")
    d.deiconify(); h.pump(app, 0.2)
    check("shown again: modal again", grab() == str(d))
while_open(hidden)
receipt()
h.pump(app, 1.5)

# 4. an invoice that can't be read: still asked about, to type in, and nothing is left behind
def broken(_path):
    raise RuntimeError("bad PDF")
invoice_import.read_any = broken
pdf = h.TMP / "printed 20261218-090000.pdf"
pdf.write_bytes(b"%PDF")
def unread(d):
    check("unreadable invoice: still asks", "Type it in" in d.v_filled.get())
while_open(unread)
app._inbox_ask.append(pdf)
app._schedule_receipt_poll()
h.pump(app, 1)
check("nothing left holding the window", grab() == "" and app.sales_tab.popup is None)

# 5. at the largest text on a small screen its buttons are still on it, and so are a wide list's
def buttons(d):
    app.update()
    low = max(b.winfo_rooty() + b.winfo_height() for b in d.winfo_children()[0].winfo_children()[1].winfo_children())
    check("Save and Skip are on the screen at 200%", low <= app.winfo_screenheight() and h.fits(d))
    check("one scrollbar: the form never scrolls inside the dialog",
          d.form.canvas.winfo_height() >= d.form.inner.winfo_reqheight())
app.set_appearance(scale=200)
while_open(buttons)
receipt()
h.pump(app, 1)
wide = h.answer(expenses_tab.RecurringDialog, lambda d: check("Repeating Expenses fits at 200%", h.fits(d)), 200)
expenses_tab.RecurringDialog(app.expenses_tab, app.book).show()
check("Repeating Expenses opened", len(wide) == 1)
# a plain form taller and wider than the screen (no table to give way): it scrolls, and nothing is lost off the edge
from tkinter import ttk
from timecard.ui.common import ModalDialog
class Tall(ModalDialog):
    def body(self, f):
        for i in range(80):
            ttk.Label(f, text=f"line {i} " + "word " * 60).pack(anchor="w")
        self.spin = ttk.Spinbox(f, from_=1, to=50, width=5)
        self.spin.set(10)
        self.spin.pack(anchor="w")
        self.last = ttk.Button(f, text="Bottom")
        self.last.pack(anchor="w")
def tall(d):
    d.update()
    c = d.scroll_canvas
    c.yview_moveto(0.0); d.update()
    btns = d.winfo_children()[0].winfo_children()[1].winfo_children()
    on_top = all(d.winfo_containing(b.winfo_rootx() + b.winfo_width() // 2, b.winfo_rooty() + b.winfo_height() // 2)
                 is b for b in btns)
    check("the scrolled form never covers OK / Cancel", len(btns) == 2 and on_top)
    d.spin.event_generate("<MouseWheel>", delta=-120); d.update()
    check("the wheel over a number box scrolls, never changes it", d.spin.get() == "10" and c.canvasy(0) > 0)
    c.yview_moveto(0.0); d.last.focus_set(); d.update()
    check("Tab to a field below the fold brings it into view", c.canvasy(0) > 0)
    c.yview_moveto(1.0); c.xview_moveto(0.0); d.update()
    seen = d.last.winfo_rooty() + d.last.winfo_height() <= c.winfo_rooty() + c.winfo_height() + 2
    check("a form too big for the screen scrolls to its last line", h.fits(d) and seen)
h.answer(Tall, tall, 200)
Tall(app, "Tall").show()
app.set_appearance(scale=100)

# 5b. "Don't Ask Again" on the pop-up: No keeps it asking; Yes skips this receipt and turns the pop-up off on this PC
def opt_out(d):
    d.set_waiting(2)
    h.reply("askyesno", False)
    d.opt_out()
    check("No keeps the pop-up open", d.winfo_exists() and not d.turn_off)
    check("the question names the receipts waiting", "2 receipts waiting aren't asked about" in h.asked[-1][2])
    d.set_waiting(0)
    h.reply("askyesno", True)
    d.opt_out()
while_open(opt_out)
before = len(app.book.sales)
receipt()
h.pump(app, 1)
check("Don't Ask Again turns the pop-up off", app.settings.data["receipt_popup"] is False
      and app._receipt_watch is None and len(app.book.sales) == before)
check("and nothing is left waiting to ask", app.sales_tab.popup is None and app._receipt_pending == 0)
app.settings.data["receipt_popup"] = True
app.start_receipt_watch()

# 5c. with Sales locked by the PIN there's no Don't Ask Again: turning the pop-up off is a Sales setting
def locked(d):
    labels = [b.cget("text") for b in d.winfo_children()[0].winfo_children()[1].winfo_children()]
    check("locked: no Don't Ask Again", d.private and "Don't Ask Again" not in labels and "Skip" in labels)
    d.opt_out()
    check("locked: opt_out does nothing", not d.turn_off and app.settings.data["receipt_popup"] is True)
app.sales_tab.locked, unlocked = True, app.sales_tab.locked
while_open(locked)
receipt()
h.pump(app, 1)
app.sales_tab.locked = unlocked

# 5d. Sales locks while the pop-up is open (minimized, the 20 minutes ran out): it goes private as if it opened locked
from datetime import date
app.book.sales.append(sales_tab.Sale("S9001", date.today(), customer="Jane Doe", number="77"))
def lock_later(d):
    app.update()
    had = d.b_opt_out is not None and "Jane Doe" in d.w["customer"].cget("values")
    app.sales_tab.lock(); app.update()
    labels = [b.cget("text") for b in d.winfo_children()[0].winfo_children()[1].winfo_children()]
    check("locked later: no customers, no Don't Ask Again", had and d.private and not d.w["customer"].cget("values")
          and "Don't Ask Again" not in labels)
    app.sales_tab.unlock(quiet=True)
while_open(lock_later)
receipt()
h.pump(app, 1)
app.book.sales.pop()

# 6. a pop-up that can't be made at all leaves no window behind, and isn't tried again at full speed
def no_body(self, f):
    raise RuntimeError("no form")
sales_tab.SaleDialog.body = no_body
receipt()
h.pump(app, 0.6)
left = [w for w in app.winfo_children() if isinstance(w, sales_tab.SaleDialog)]
check("a failed pop-up leaves no window", not left and grab() == "")
tries = []
def fail(_app):
    tries.append(1)
    raise RuntimeError("again")
appmod.app_busy = fail
app._receipt_pending = 1
app._schedule_receipt_poll()
h.pump(app, 1.5)
check("the same error isn't repeated every 0.3 s", len(tries) == 1)
print("DONE", flush=True)
os._exit(0)
'''


class ReceiptPopupWindowTests(unittest.TestCase):
    def test_popup_never_freezes_the_window(self) -> None:
        run = subprocess.run([sys.executable, "-c", SCRIPT, str(TESTS)], capture_output=True, text=True, timeout=90)
        if "NO SCREEN" in run.stdout:
            self.skipTest("no screen to show a window on")
        self.assertIn("DONE", run.stdout, run.stdout + run.stderr)
        self.assertNotIn("BAD", run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
