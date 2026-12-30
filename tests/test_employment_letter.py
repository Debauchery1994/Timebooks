"""1.10: proof of employment letters say what the owner entered, never the pay rate; and, in the real window, the
letter's dialog and Pay & Checks' memo (made again when the hours change, unless it was typed)."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from datetime import date, time
from decimal import Decimal
from pathlib import Path

from timecard import checks, employment_letter as el
from timecard.models import Company, Employee, PayrollRecord, TimeEntry
from timecard.storage import TimecardBook

D = Decimal
TODAY = date(2026, 12, 30)
TESTS = Path(__file__).resolve().parent


def _book(**company) -> TimecardBook:
    b = TimecardBook.new(Company(company_name="Fix & Go", phone="555-0100", year=2026, **company))
    b.upsert_employee(Employee("E001", "Sam", "Lee", pay_rate=D("23.47"), hire_date=date(2024, 3, 4)))
    for no, d, pay, void in ((1, date(2026, 1, 9), "300.10", False), (2, date(2026, 2, 6), "999", True),
                             (3, date(2026, 12, 23), "257.25", False), (4, date(2026, 12, 31), "50", False)):
        b.payroll.append(PayrollRecord(no, d, d, d, "E001", "Sam Lee", D("10"), gross_pay=D(pay), net_pay=D(pay),
                                       voided=void))
    return b


def _letter(b: TimecardBook, **kw) -> el.Letter:
    letter = el.new_letter(b, b.employees["E001"], TODAY)
    for k, v in kw.items():
        setattr(letter, k, v)
    return letter


class LetterTests(unittest.TestCase):
    def test_contractor_unless_taxes_are_withheld(self) -> None:
        self.assertEqual(_letter(_book()).relation, el.CONTRACTOR)
        self.assertEqual(_letter(_book(social_security_pct=6.2)).relation, el.EMPLOYEE)

    def test_words(self) -> None:
        b = _book()
        first = lambda **kw: el.paragraphs(b, _letter(b, **kw))[0]  # noqa: E731
        self.assertEqual(first(), "This letter confirms that Sam Lee works with Fix & Go as an independent "
                                  "contractor, and has since March 4, 2024.")
        self.assertEqual(first(relation=el.EMPLOYEE, title="Painter"), "This letter confirms that Sam Lee is employed "
                         "by Fix & Go as Painter, and has been since March 4, 2024.")
        self.assertEqual(first(relation=el.EMPLOYEE, since=None),
                         "This letter confirms that Sam Lee is employed by Fix & Go.")
        self.assertEqual(first(relation=el.EMPLOYEE, until=date(2026, 6, 5)), "This letter confirms that Sam Lee was "
                         "employed by Fix & Go from March 4, 2024 to June 5, 2026.")

    def test_pay_only_when_asked(self) -> None:
        b = _book()
        self.assertNotIn("$", " ".join(el.paragraphs(b, _letter(b))))
        text = " ".join(el.paragraphs(b, _letter(b, show_pay=True)))
        self.assertIn("From January 1, 2026 through December 30, 2026, Fix & Go paid Sam Lee $557.35", text)
        # last year's workbook, open in January
        self.assertEqual(el.paid_so_far(b, _letter(b, written=date(2027, 1, 8))), (D("607.35"), date(2026, 12, 31)))

    def test_problems(self) -> None:
        b = _book()
        self.assertEqual(el.problem(b, _letter(b, show_pay=True)), "")
        self.assertIn("future", el.problem(b, _letter(b, since=date(2027, 1, 1))))
        self.assertIn("before the start", el.problem(b, _letter(b, until=date(2024, 1, 1))))
        b.payroll.clear()
        self.assertIn("No checks", el.problem(b, _letter(b, show_pay=True)))

    def test_former_team_member(self) -> None:
        b = _book()
        b.employees["E001"].active = False
        self.assertIn("last day", el.problem(b, _letter(b)))
        for d, kind in ((date(2026, 6, 5), "Worked"), (date(2026, 6, 8), "PTO")):
            b.entries[("E001", d)] = TimeEntry(d, "E001", time(8), time(12), hours_type=kind)
        self.assertEqual(_letter(b).until, date(2026, 6, 5))
        self.assertEqual(el.problem(b, _letter(b)), "")

    def test_pdf(self) -> None:
        b = _book()
        old, checks.PAGE_COMPRESSION = checks.PAGE_COMPRESSION, 0
        try:
            with tempfile.TemporaryDirectory() as d:
                import pypdfium2
                p = el.render_letter(b, _letter(b, show_pay=True, signer="Pat <Owner>"), Path(d) / "l.pdf")
                pdf = pypdfium2.PdfDocument(str(p))
                pages, text = len(pdf), pdf[0].get_textpage().get_text_range()
                pdf.close()
        finally:
            checks.PAGE_COMPRESSION = old
        self.assertEqual(pages, 1)
        for s in ("Fix & Go", "December 30, 2026", "To Whom It May Concern:", "$557.35", "Pat <Owner>"):
            self.assertIn(s, text)
        self.assertNotIn("23.47", text)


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
from datetime import date, time
from decimal import Decimal
from timecard import calc
from timecard.models import Company, Employee, TimeEntry
from timecard.storage import TimecardBook
from timecard.ui import employees_tab as et, payroll_tab as pt

def check(what, ok):
    print(("ok   " if ok else "BAD  ") + what, flush=True)

today = date.today()
b = TimecardBook.new(Company(year=today.year, company_name="Shop", lock_employees=False))
b.upsert_employee(Employee("E001", "Sam", "Lee", pay_rate=Decimal("15"), hire_date=date(2024, 3, 4)))
app = h.launch(h.workbook(book=b))
sys.excepthook = sys.__excepthook__
book, tab = app.book, app.payroll_tab

# the memo follows the hours
day = calc.period_for(today, book.company)[0]
if day.year != today.year:
    day = today
def work(until):
    book.entries[("E001", day)] = TimeEntry(day, "E001", time(8), until)
    tab.calculate(quiet=True)
    return tab.preview["E001"]["record"].memo
check("the first memo", "4.00 hrs" in work(time(12)))
check("made again with the new hours", "6.00 hrs" in work(time(14)))
pt.simpledialog.askstring = lambda *a, **k: k["initialvalue"]
tab.edit_memo("E001")
check("OK without a change isn't typing", "7.00 hrs" in work(time(15)))
pt.simpledialog.askstring = lambda *a, **k: "Bumper job"
tab.edit_memo("E001")
check("a typed memo stays", work(time(16)) == "Bumper job")

# the letter
opened = []
et.open_file = opened.append
used_output = []
app.output_path = lambda name: used_output.append(name)
et.letter_folder = lambda: h.TMP / "letters"
tab = app.employees_tab
app.nb.select(tab) if hasattr(app, "nb") else None
tab.employment_letter()
check("asks for a person", not opened and h.asked[-1][0] == "showinfo")
tab._show(book.employees["E001"])
def bad(d):
    check("starts with the hire date", d.w["since"].get() == "2024-03-04")
    d.w["since"].delete(0, "end"); d.w["since"].insert(0, "soon"); d.ok()
h.answer(et.EmploymentLetterDialog, bad, 100)
tab.employment_letter()
check("a bad date is refused", not opened and h.asked[-1][0] == "showwarning")
h.answer(et.EmploymentLetterDialog, lambda d: d.ok(), 100)
tab.employment_letter()
check("the letter is made and opened", len(opened) == 1 and opened[0].read_bytes().startswith(b"%PDF"))
check("no copy goes to the output folder", not used_output and opened[0].parent == h.TMP / "letters")
stale = h.TMP / "letters" / "old.pdf"; stale.write_bytes(b"%PDF"); os.utime(stale, (0, 0))
tab.employment_letter()
check("a second letter opens too, and day-old ones are cleared", len(opened) == 2 and opened[1].exists() and not stale.exists())
held = open(opened[1], "rb")   # open in a viewer: Windows won't let it be deleted
tab.employment_letter()
check("a letter open in a viewer stays; the next gets a new name", len(opened) == 3 and opened[2] != opened[1]
      and opened[2].stem.endswith("(2)") and opened[1].exists())
held.close()
real = et.letter_folder
(h.TMP / "not a folder").write_bytes(b"x")
et.letter_folder = lambda: h.TMP / "not a folder" / "letters"   # a file where a folder should be
tab.employment_letter()
check("a temp folder that can't be written says so", len(opened) == 3 and h.asked[-1][0] == "showwarning"
      and "couldn't be made" in h.asked[-1][2])
et.letter_folder = real
print("DONE", flush=True)
os._exit(0)
'''


class WindowTests(unittest.TestCase):
    def test_in_the_real_window(self) -> None:
        r = subprocess.run([sys.executable, "-c", SCRIPT, str(TESTS)], capture_output=True, text=True, timeout=90)
        if "NO SCREEN" in r.stdout:
            self.skipTest("no screen")
        lines = r.stdout.splitlines()
        self.assertEqual([ln for ln in lines if ln.startswith("BAD")], [], r.stdout + r.stderr)
        self.assertIn("DONE", lines, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
