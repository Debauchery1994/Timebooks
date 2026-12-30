"""Employees tab (behind the PIN) and the pay rate dialog."""
from __future__ import annotations

import dataclasses
import tempfile
import time
import tkinter as tk
from datetime import date
from decimal import Decimal
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk
from typing import TYPE_CHECKING

from ..calc import ZERO
from ..models import Employee
from .. import advances, calc, employment_letter, money, pto, statements, taxid, timeclock
from ..storage import TimecardBook
from .common import (
    F, FlowFrame, ModalDialog, ScrollFrame, fmt_money, is_salaried, open_file, parse_date, parse_money, pay_kind,
    pay_type_label, safe_filename, salary_amount_text, side_panel, style_tree,
)
from .dialogs import BackupDialog, ExportStatementsDialog
from .pin import PinLockable

if TYPE_CHECKING:
    from .app import App


class PayRateDialog(ModalDialog):
    """Masked entry for the pay rate. The value is never displayed."""

    def __init__(self, master, book: TimecardBook, emp: Employee):
        self.book, self.emp = book, emp
        self.salaried = is_salaried(emp)
        self.flat = calc.is_flat_rate(emp)
        self.per_period = self.salaried and calc.salary_is_per_period(emp)
        super().__init__(master, ("Set Salary per Pay Period" if self.per_period else "Set Annual Salary")
                         if self.salaried else "Set Flat Rate" if self.flat else "Set Hourly Rate")

    def body(self, f):
        period = self.book.company.pay_period.lower()
        what = (f"salary per pay period ({period})" if self.per_period else "annual salary") if self.salaried \
            else "flat rate (paid per book hour on repair orders)" if self.flat else "hourly rate"
        ttk.Label(f, text=f"Set the {what} for {self.emp.full_name}.").grid(row=0, column=0, columnspan=2,
                                                                            sticky="w")
        ttk.Label(f, text="The rate is saved in the workbook and is never shown on screen.",
                  style="Muted.TLabel").grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 10))
        self.e1 = ttk.Entry(f, show="\u2022", width=20)
        self.e2 = ttk.Entry(f, show="\u2022", width=20)
        label = ("Salary per pay period" if self.per_period else "Annual salary") if self.salaried \
            else "Flat rate per book hour" if self.flat else "Hourly rate"
        ttk.Label(f, text=label).grid(row=2, column=0, sticky="w", pady=4)
        self.e1.grid(row=2, column=1, sticky="w", pady=4)
        ttk.Label(f, text=f"Confirm {label.lower()}").grid(row=3, column=0, sticky="w", pady=4)
        self.e2.grid(row=3, column=1, sticky="w", pady=4)
        if self.salaried:
            note = (f"Each check is this amount, before adjustments (pay period: {period})." if self.per_period
                    else "Each check is the annual salary divided by the number of pay periods in the year.")
            ttk.Label(f, text=note, style="Muted.TLabel", wraplength=340).grid(row=4, column=0, columnspan=2,
                                                                               sticky="w", pady=(6, 0))
        return self.e1

    def apply(self) -> bool:
        a, b = self.e1.get(), self.e2.get()
        try:
            rate = parse_money(a)
        except ValueError:
            rate = None
        if rate is None or rate <= 0:
            messagebox.showwarning("Set Pay Rate", "Enter a valid amount greater than zero.", parent=self)
            self.e1.delete(0, "end")
            self.e2.delete(0, "end")
            self.e1.focus_set()
            return False
        if a.strip() != b.strip():
            messagebox.showwarning("Set Pay Rate", "The two entries do not match. Please re-enter.", parent=self)
            self.e1.delete(0, "end")
            self.e2.delete(0, "end")
            self.e1.focus_set()
            return False
        self.book.set_pay_rate(self.emp.employee_id, rate)
        self.e1.delete(0, "end")
        self.e2.delete(0, "end")
        self.result = True
        return True


class PtoRateDialog(ModalDialog):
    """Masked entry for a flat-rate worker's negotiated PTO rate (per PTO hour). 0 / blank = PTO unpaid.
    result = the rate (built in apply). Like the pay rate, it's never displayed."""

    def __init__(self, master, emp: Employee):
        self.emp = emp
        super().__init__(master, "Set PTO Rate")

    def body(self, f):
        ttk.Label(f, text=f"The hourly rate {self.emp.full_name} is paid for PTO hours (agreed separately from the "
                  "flat rate). Leave it blank or 0 if PTO isn't paid. It's saved in the workbook and never shown.",
                  style="Muted.TLabel", wraplength=360).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        self.e1, self.e2 = ttk.Entry(f, show="\u2022", width=20), ttk.Entry(f, show="\u2022", width=20)
        for r, (label, e) in enumerate((("PTO rate per hour", self.e1), ("Confirm", self.e2)), start=1):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
            e.grid(row=r, column=1, sticky="w", pady=4)
        return self.e1

    def apply(self) -> bool:
        a, b = self.e1.get().strip(), self.e2.get().strip()
        try:
            rate = parse_money(a) if a else ZERO
        except ValueError:
            rate = None
        if rate is None or rate < 0 or a != b:
            messagebox.showwarning("Set PTO Rate", "Enter the same amount (0 or more) in both boxes.", parent=self)
            self.e1.delete(0, "end")
            self.e2.delete(0, "end")
            return False
        self.result = rate
        return True


class ClockPinDialog(ModalDialog):
    """Set (or remove) a person's 4-digit phone clock-in PIN. result = the hashed PIN, "" to remove, None = cancel."""

    def __init__(self, master, emp: Employee, others: list[Employee]):
        self.emp, self.others = emp, others
        super().__init__(master, f"Clock PIN: {emp.full_name}")

    def body(self, f):
        ttk.Label(f, text=f"{self.emp.full_name} types this on their phone to clock in and out (Company Settings > "
                  "Phone clock-in). 4 digits; each person's must be different.", style="Muted.TLabel",
                  wraplength=360).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        self.e1 = ttk.Entry(f, show="\u2022", width=8, justify="center")
        self.e2 = ttk.Entry(f, show="\u2022", width=8, justify="center")
        for r, (label, e) in enumerate((("Clock PIN", self.e1), ("Again", self.e2)), start=1):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 10))
            e.grid(row=r, column=1, sticky="w", pady=3)
        self.v_clear = tk.BooleanVar(value=False)
        if self.emp.clock_pin:
            ttk.Checkbutton(f, text="Remove this person's clock PIN", variable=self.v_clear).grid(
                row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
        return self.e1

    def apply(self) -> bool:
        if self.v_clear.get():
            self.result = ""
            return True
        pin = self.e1.get().strip()
        err = timeclock.validate_clock_pin(pin)
        if err is None and pin != self.e2.get().strip():
            err = "The two PINs don't match."
        if err is None and any(o.clock_pin and timeclock.check_clock_pin(pin, o.clock_pin) for o in self.others):
            err = "Someone else already uses that PIN. Choose another."
        if err:
            messagebox.showwarning("Clock PIN", err, parent=self)
            return False
        self.result = timeclock.hash_clock_pin(pin)
        return True


class TaxPasswordDialog(ModalDialog):
    """Choose the tax ID password (typed twice). result = the password."""

    def __init__(self, master, title: str = "Tax ID Password"):
        super().__init__(master, title)

    def body(self, f):
        ttk.Label(f, text="SSNs and EINs are kept encrypted with this password, so a copied workbook, USB copy or "
                  "backup doesn't give them away. It isn't saved anywhere: you'll type it when you need to see or "
                  "change a number. Write it down; if it's lost, the numbers are re-entered from the paper W-9s.",
                  style="Muted.TLabel", wraplength=420, justify="left").grid(row=0, column=0, columnspan=2,
                                                                              sticky="w", pady=(0, 8))
        self.e1, self.e2 = ttk.Entry(f, show="•", width=28), ttk.Entry(f, show="•", width=28)
        for r, (label, e) in enumerate((("Tax ID password", self.e1), ("Type it again", self.e2)), start=1):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 10))
            e.grid(row=r, column=1, sticky="w", pady=3)
        return self.e1

    def apply(self) -> bool:
        a, b = self.e1.get(), self.e2.get()
        if len(a) < taxid.MIN_PASSWORD:
            messagebox.showwarning(self.title(), f"Use at least {taxid.MIN_PASSWORD} characters.", parent=self)
            return False
        if a != b:
            messagebox.showwarning(self.title(), "The two entries don't match.", parent=self)
            return False
        self.result = a
        return True


class DetailsDialog(ModalDialog):
    """A contractor's W-9 details and contact information. The SSN / EIN shows masked; seeing or changing it needs
    the tax ID password (set here the first time). result = dict of the fields, with "tin" None (unchanged), ""
    (removed) or the formatted number, and "key" (the unlocked key, kept for this session)."""

    def __init__(self, master, book: TimecardBook, emp: Employee, app: "App"):
        self.book, self.emp, self.app = book, emp, app
        self.key = getattr(app, "tin_key", None)
        if not taxid.key_fits(book.company, self.key):
            self.key = None
        self.tin_open = False
        super().__init__(master, f"Tax & Contact Details: {emp.full_name}")

    def body(self, f):
        e = self.emp
        self.w: dict = {}
        r = 0

        def row(label, widget):
            nonlocal r
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2, padx=(0, 10))
            widget.grid(row=r, column=1, sticky="w", pady=2)
            r += 1
            return widget

        ttk.Label(f, text="W-9 (keep the signed form on paper)", style="Bold.TLabel").grid(row=r, column=0,
                                                                                         columnspan=2, sticky="w")
        r += 1
        for key, label, val in (("legal_name", "Legal name (if different)", e.legal_name),
                                ("business_name", "Business name / DBA", e.business_name)):
            self.w[key] = row(label, ttk.Entry(f, width=36))
            self.w[key].insert(0, val)
        self.w["tax_class"] = row("Tax classification", ttk.Combobox(f, values=list(taxid.TAX_CLASSES),
                                                                     state="readonly", width=33))
        self.w["tax_class"].set(e.tax_class)
        tf = ttk.Frame(f)
        self.v_type = tk.StringVar(value=e.tin_type or "SSN")
        for t in taxid.TIN_TYPES:
            ttk.Radiobutton(tf, text=t, value=t, variable=self.v_type).pack(side="left", padx=(0, 8))
        self.e_tin = ttk.Entry(tf, width=14)
        self.e_tin.pack(side="left", padx=(8, 6))
        self.e_tin.insert(0, taxid.masked(e) or "(none)")
        self.e_tin.configure(state="disabled")
        self.btn_tin = ttk.Button(tf, text="Show / Change…", command=self._open_tin)
        self.btn_tin.pack(side="left")
        row("Taxpayer ID", tf)
        ttk.Label(f, text="Contact", style="Bold.TLabel").grid(row=r, column=0, columnspan=2, sticky="w",
                                                              pady=(10, 0))
        r += 1
        for key, label, val in (("phone", "Phone", e.phone), ("email", "Email", e.email),
                                ("emergency_contact", "Emergency contact", e.emergency_contact),
                                ("emergency_phone", "Emergency phone", e.emergency_phone)):
            self.w[key] = row(label, ttk.Entry(f, width=36))
            self.w[key].insert(0, val)
        ttk.Button(f, text="Change tax ID password…", command=self._change_password).grid(
            row=r, column=0, sticky="w", pady=(10, 0))
        ttk.Button(f, text="Forgot it?", command=self._forgot).grid(row=r, column=1, sticky="e", pady=(10, 0))
        return self.w["legal_name"]

    def _unlock(self) -> bool:
        """Have the key: unlocked already, or set the password the first time, or ask for it."""
        if self.key is not None:
            return True
        company = self.book.company
        if not taxid.has_password(company):
            pw = TaxPasswordDialog(self, "Set a Tax ID Password").show()
            if not pw:
                return False
            self._new_key(taxid.set_password(company, list(self.book.employees.values()), pw))
            return True
        pw = simpledialog.askstring("Tax ID", "Tax ID password:", show="•", parent=self)
        if not pw:
            return False
        try:
            self.key = taxid.unlock(company, pw)
        except taxid.TaxIdPasswordError as exc:
            messagebox.showwarning("Tax ID", str(exc), parent=self)
            return False
        return True

    def _new_key(self, key) -> None:
        """The password was set or changed: the workbook already holds it, so the app's key follows right away
        (also when this window is then cancelled), or the next number would be stored under the old one."""
        self.key = self.app.tin_key = key
        self.app.mark_dirty()

    def _open_tin(self) -> None:
        if self.tin_open or not self._unlock():
            return
        try:
            full = taxid.decrypt(self.key, self.emp.tin_enc) if self.emp.tin_enc else ""
        except taxid.TaxIdPasswordError as exc:
            messagebox.showwarning("Tax ID", str(exc), parent=self)
            full = ""
        self.e_tin.configure(state="normal")
        self.e_tin.delete(0, "end")
        self.e_tin.insert(0, full)
        self.tin_open = True
        self.btn_tin.configure(state="disabled")
        self.e_tin.focus_set()

    def _change_password(self) -> None:
        if not taxid.has_password(self.book.company):
            self._unlock()
            return
        if not self._unlock():
            return
        pw = TaxPasswordDialog(self, "New Tax ID Password").show()
        if pw:
            self._new_key(taxid.set_password(self.book.company, list(self.book.employees.values()), pw,
                                             old_key=self.key))
            messagebox.showinfo("Tax ID", "The tax ID password is changed.", parent=self)

    def _forgot(self) -> None:
        if not taxid.has_password(self.book.company):
            messagebox.showinfo("Tax ID", "No tax ID password is set yet.", parent=self)
            return
        if not messagebox.askyesno("Tax ID", "Without the password the stored SSNs and EINs can't be read by "
                                   "anyone. Clear them all and set a new password? You'll re-enter each number "
                                   "from the paper W-9s.", parent=self):
            return
        pw = TaxPasswordDialog(self, "New Tax ID Password").show()
        if pw:
            self._new_key(taxid.set_password(self.book.company, list(self.book.employees.values()), pw,
                                             reset=True))
            self.e_tin.configure(state="normal")
            self.e_tin.delete(0, "end")
            self.e_tin.configure(state="disabled" if not self.tin_open else "normal")

    def apply(self) -> bool:
        tin = None
        if self.tin_open:
            text = self.e_tin.get().strip()
            if text:
                try:
                    tin = taxid.clean(text, self.v_type.get())
                except ValueError as exc:
                    messagebox.showwarning("Tax ID", str(exc), parent=self)
                    return False
            else:
                tin = ""
        self.result = {k: w.get().strip() for k, w in self.w.items()}
        keeps = tin or (tin is None and self.emp.tin_enc)
        self.result.update(tin_type=self.v_type.get() if keeps else "", tin=tin, key=self.key)
        return True


class AdvancesDialog(ModalDialog):
    """A person's cash advances: what was advanced and paid back (with the balance), add an advance, and the amount
    taken off each check. Nothing changes until OK: result = {"per_check", "added": [(date, amount, memo)],
    "removed": [advance ids]} (built in apply)."""

    def __init__(self, master, book: TimecardBook, emp: Employee):
        self.book, self.emp = book, emp
        self.added: list[tuple[date, Decimal, str]] = []
        self.removed: set[str] = set()
        super().__init__(master, f"Cash Advances: {emp.full_name}")

    def body(self, f):
        self.v_owed = tk.StringVar()
        ttk.Label(f, textvariable=self.v_owed, style="Bold.TLabel").grid(row=0, column=0, columnspan=4, sticky="w")
        cols = (("date", "Date", 90), ("what", "What", 260), ("amount", "Amount", 90), ("left", "Owed", 90))
        self.tree = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings", height=8, selectmode="browse")
        for c, h, w in cols:
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="w" if c in ("date", "what") else "e")
        style_tree(self.tree)
        self.tree.grid(row=1, column=0, columnspan=4, sticky="nsew", pady=(6, 4))
        ttk.Button(f, text="Remove selected advance", command=self.remove).grid(row=2, column=0, columnspan=4,
                                                                               sticky="w")
        add = ttk.LabelFrame(f, text="New cash advance", padding=8)
        add.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(10, 0))
        self.e_date, self.e_amount, self.e_memo = ttk.Entry(add, width=12), ttk.Entry(add, width=12), \
            ttk.Entry(add, width=34)
        self.e_date.insert(0, date.today().isoformat())
        for r, (label, w) in enumerate((("Date", self.e_date), ("Amount", self.e_amount), ("Note", self.e_memo))):
            ttk.Label(add, text=label).grid(row=r, column=0, sticky="w", pady=2, padx=(0, 8))
            w.grid(row=r, column=1, sticky="w", pady=2)
        ttk.Button(add, text="Add advance", command=self.add).grid(row=3, column=1, sticky="w", pady=(4, 0))
        ttk.Label(f, text="Take off each check").grid(row=4, column=0, sticky="w", pady=(10, 2), padx=(0, 8))
        self.e_per = ttk.Entry(f, width=12)
        self.e_per.insert(0, f"{self.emp.advance_per_check:.2f}")
        self.e_per.grid(row=4, column=1, sticky="w", pady=(10, 2))
        ttk.Label(f, text="No interest. Pay & Checks takes this off each check until it's paid back, never more "
                  "than is owed (or than the check); change it for one check there. Paid back amounts come off "
                  "the check, not the pay, so the 1099 total stays the same. Voiding a check puts its repayment "
                  "back on what's owed.", style="Muted.TLabel", wraplength=470).grid(
            row=5, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.fill()
        return self.e_amount

    def _advances(self) -> list[tuple[str, date, Decimal, str]]:
        """(id, date, amount, memo) as they'd be after OK; new ones have ids "new0", "new1", ..."""
        rows = [(a.advance_id, a.advance_date, a.amount, a.memo) for a in self.book.advances
                if a.employee_id == self.emp.employee_id and a.advance_id not in self.removed]
        rows += [(f"new{i}", *a) for i, a in enumerate(self.added) if f"new{i}" not in self.removed]
        return rows

    def fill(self) -> None:
        events = [(d, 0, aid, "Cash advance" + (f": {memo}" if memo else ""), amt)
                  for aid, d, amt, memo in self._advances()]
        events += [(r.check_date, 1, "", f"Paid back, check #{r.check_number}", -r.advance_repaid)
                   for r in self.book.payroll if r.employee_id == self.emp.employee_id and not r.voided
                   and r.advance_repaid]
        self.tree.delete(*self.tree.get_children())
        owed = ZERO
        for d, _order, aid, what, amt in sorted(events, key=lambda e: (e[0], e[1])):
            owed += amt
            self.tree.insert("", "end", iid=aid or None, values=(f"{d:%m/%d/%Y}", what,
                                                                 fmt_money(amt) if amt > 0 else f"-{fmt_money(-amt)}",
                                                                 fmt_money(max(owed, ZERO))))
        self.owed = max(owed, ZERO)
        self.v_owed.set(f"Owes {fmt_money(self.owed)}")

    def add(self) -> None:
        try:
            d = parse_date(self.e_date.get())
            amt = parse_money(self.e_amount.get() or "0")
        except ValueError as exc:
            messagebox.showwarning("Cash Advances", str(exc), parent=self)
            return
        if amt <= 0:
            messagebox.showwarning("Cash Advances", "Enter the amount advanced.", parent=self)
            return
        if money.is_closed(self.book, d):
            messagebox.showwarning("Cash Advances", money.closed_message(self.book), parent=self)
            return
        self.added.append((d, amt, self.e_memo.get().strip()))
        self.e_amount.delete(0, "end")
        self.e_memo.delete(0, "end")
        self.fill()

    def remove(self) -> None:
        aid = (self.tree.selection() or [""])[0]
        if aid not in {a[0] for a in self._advances()}:   # nothing, or a "Paid back" row
            messagebox.showinfo("Cash Advances", "Select an advance to remove (one entered by mistake).",
                                parent=self)
            return
        amt = next(a[2] for a in self._advances() if a[0] == aid)
        if money.is_closed(self.book, next(a[1] for a in self._advances() if a[0] == aid)):
            messagebox.showwarning("Cash Advances", money.closed_message(self.book), parent=self)
            return
        left = sum((a[2] for a in self._advances() if a[0] != aid), ZERO)
        if left < advances.repaid(self.book, self.emp.employee_id):
            messagebox.showwarning("Cash Advances", "Part of that advance has already been paid back from checks, "
                                   "so it can't be removed.", parent=self)
            return
        if messagebox.askyesno("Cash Advances", f"Remove the advance of {fmt_money(amt)}?", parent=self):
            self.removed.add(aid)
            self.fill()

    def apply(self) -> bool:
        try:
            per = parse_money(self.e_per.get() or "0")
        except ValueError as exc:
            messagebox.showwarning("Cash Advances", str(exc), parent=self)
            return False
        if per < 0:
            messagebox.showwarning("Cash Advances", "The amount taken off each check can't be negative.",
                                   parent=self)
            return False
        if self.e_amount.get().strip() and not messagebox.askyesno(
                "Cash Advances", "There's an amount in New advance that hasn't been added. Close without adding "
                "it?", parent=self):
            return False
        self.result = dict(per_check=per, added=[a for i, a in enumerate(self.added) if f"new{i}" not in self.removed],
                           removed=[aid for aid in self.removed if not aid.startswith("new")])
        return True


def letter_folder() -> Path:
    """Where letters wait in Windows' temp folder while they're printed. Not the output folder: no copy is kept."""
    return Path(tempfile.gettempdir()) / "TimeBooks Letters"


def letter_path(filename: str) -> Path:
    """A temp path for a letter to print. Letters older than a day are cleared first; one still open in a viewer stays
    until next time."""
    d = letter_folder()
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*.pdf"):
        try:
            if time.time() - old.stat().st_mtime > 86400:
                old.unlink()
        except OSError:
            pass
    p = d / safe_filename(filename)
    n = 2
    while p.exists():
        try:
            p.unlink()
        except OSError:   # open in a viewer: pick a new name
            p = d / f"{Path(safe_filename(filename)).stem} ({n}).pdf"
            n += 1
    return p


class EmploymentLetterDialog(ModalDialog):
    """What goes in a proof of employment letter. result = an employment_letter.Letter."""

    TITLE = "Proof of Employment Letter"

    def __init__(self, master, book: TimecardBook, emp: Employee):
        self.book, self.emp = book, emp
        self.start = employment_letter.new_letter(book, emp, date.today())
        super().__init__(master, self.TITLE)

    def body(self, f):
        s = self.start
        self.form = ScrollFrame(f, fit_width=True)
        self.form.pack(fill="both", expand=True)
        f = self.form.inner
        ttk.Label(f, text=self.emp.full_name, style="Bold.TLabel").grid(row=0, column=0, columnspan=2, sticky="w",
                                                                        pady=(0, 6))
        r = 1

        def row(label, widget):
            nonlocal r
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 10))
            widget.grid(row=r, column=1, sticky="w", pady=3)
            r += 1
            return widget

        self.v_relation = tk.StringVar(value=s.relation)
        kinds = ttk.Frame(f)
        for i, kind in enumerate(employment_letter.RELATIONS):
            ttk.Radiobutton(kinds, text=kind, value=kind, variable=self.v_relation).grid(row=i, column=0, sticky="w")
        row("Works as", kinds)
        self.w = {}
        for key, label, val in (("since", "Started", s.since.isoformat() if s.since else ""),
                                ("until", "Last day", s.until.isoformat() if s.until else ""),
                                ("title", "Job title (optional)", ""), ("recipient", "Letter to (optional)", ""),
                                ("signer", "Signed by", ""), ("signer_title", "Signer's title", "")):
            if key == "until" and self.emp.active:
                continue
            self.w[key] = row(label, ttk.Entry(f, width=12 if key in ("since", "until") else 34))
            self.w[key].insert(0, val)
        self.v_pay = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text=f"Include their total pay so far in {self.book.company.year}",
                        variable=self.v_pay).grid(row=r, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(f, text="Makes a PDF on your letterhead to print and sign. The pay rate is never on it. Leave "
                  "Started blank to leave the date out; leave Signed by blank to write the name in by hand.",
                  style="Muted.TLabel", wraplength=440, justify="left").grid(
            row=r + 1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.form.fit_screen()
        return self.w["since"]

    def buttons(self, frame) -> None:
        ttk.Button(frame, text="Cancel", command=self.cancel).pack(side="right")
        ttk.Button(frame, text="Make Letter", style="Accent.TButton", command=self.ok).pack(side="right", padx=(0, 8))

    def apply(self) -> bool:
        text = {k: w.get().strip() for k, w in self.w.items()}
        try:
            for key in ("since", "until"):
                text[key] = parse_date(text[key]) if text.get(key) else None
        except ValueError as exc:
            messagebox.showwarning(self.TITLE, str(exc), parent=self)
            return False
        letter = dataclasses.replace(self.start, relation=self.v_relation.get(), show_pay=bool(self.v_pay.get()),
                                     **text)
        wrong = employment_letter.problem(self.book, letter)
        if wrong:
            messagebox.showwarning(self.TITLE, wrong, parent=self)
            return False
        self.result = letter
        return True


class EmployeesTab(PinLockable, ttk.Frame):
    pin_key = "employees"
    pin_what = "Employee records"
    pin_purpose = "view or edit team members"
    pin_locked_by_default = True

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        self.selected: str | None = None

        left = ttk.Frame(self)
        left.pack(side="left", fill="both", expand=True)
        bar = FlowFrame(left, gap=10)   # wraps at large text instead of cutting buttons off
        bar.pack(side="top", fill="x", pady=(0, 6))
        self.v_show_former = tk.BooleanVar(value=False)
        g = bar.group()
        ttk.Checkbutton(g, text="Show former team members", variable=self.v_show_former,
                        command=self.refresh).pack(side="left")
        self.v_count = tk.StringVar()
        ttk.Label(g, textvariable=self.v_count, style="Muted.TLabel").pack(side="left", padx=10)
        g = bar.group()
        ttk.Button(g, text="Backup…", command=self.open_backup).pack(side="left")
        ttk.Button(g, text="Export Annual Statements…", command=self.export_statements).pack(side="left", padx=(8, 0))
        g = bar.group()
        ttk.Button(g, text="\U0001F512 Lock", command=self.lock).pack(side="left")
        cols = ("id", "name", "type", "active", "rate", "adv")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        for c, h, w, anchor in (("id", "ID", 70, "w"), ("name", "Name", 220, "w"), ("type", "Pay Type", 150, "w"),
                                ("active", "Status", 90, "center"), ("rate", "Rate on file", 90, "center"),
                                ("adv", "Advanced", 100, "e")):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor=anchor, stretch=(c == "name"))
        style_tree(self.tree)
        vsb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        form = side_panel(self, "Employee")
        self.v = {k: tk.StringVar() for k in ("first", "last", "address1", "address2", "pay_type",
                                              "salary_basis")}
        self.v_active = tk.BooleanVar(value=True)
        self.v_id = tk.StringVar(value="(new)")
        r = 0
        ttk.Label(form, text="Employee ID").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Label(form, textvariable=self.v_id, style="Bold.TLabel").grid(row=r, column=1, sticky="w")
        r += 1
        for key, label in (("first", "First name"), ("last", "Last name"), ("address1", "Address line 1"),
                           ("address2", "City, State ZIP")):
            ttk.Label(form, text=label).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(form, textvariable=self.v[key], width=32).grid(row=r, column=1, sticky="ew", pady=3)
            r += 1
        ttk.Label(form, text="Pay type").grid(row=r, column=0, sticky="w", pady=3)
        pt = ttk.Frame(form)
        pt.grid(row=r, column=1, sticky="w", pady=3)
        ttk.Radiobutton(pt, text="Hourly", value="Hourly", variable=self.v["pay_type"]).pack(side="left")
        ttk.Radiobutton(pt, text="Salaried", value="Salary", variable=self.v["pay_type"]).pack(side="left",
                                                                                              padx=(12, 0))
        ttk.Radiobutton(pt, text="Flat rate", value="Flat rate", variable=self.v["pay_type"]).pack(side="left",
                                                                                              padx=(12, 0))
        ttk.Radiobutton(pt, text="Owner", value="Owner", variable=self.v["pay_type"]).pack(side="left", padx=(12, 0))
        r += 1
        self.lbl_basis = ttk.Label(form, text="Salary is")
        self.lbl_basis.grid(row=r, column=0, sticky="w", pady=3)
        self.basis_row = ttk.Frame(form)
        self.basis_row.grid(row=r, column=1, sticky="w", pady=3)
        ttk.Radiobutton(self.basis_row, text="Per year", value="Annual",
                        variable=self.v["salary_basis"]).pack(side="left")
        ttk.Radiobutton(self.basis_row, text="Per pay period", value="Per Period",
                        variable=self.v["salary_basis"]).pack(side="left", padx=(12, 0))
        self.v["pay_type"].trace_add("write", lambda *_: self._show_basis())
        r += 1
        self.v_status = tk.StringVar(value="Active")
        ttk.Label(form, text="Status").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Label(form, textvariable=self.v_status).grid(row=r, column=1, sticky="w", pady=3)
        r += 1
        ttk.Label(form, text="Notes").grid(row=r, column=0, sticky="nw", pady=3)
        self.notes = tk.Text(form, width=32, height=4, font=F("base"), relief="flat", bd=1,
                             wrap="word")
        self.notes.grid(row=r, column=1, sticky="ew", pady=3)
        r += 1
        self.v_w9 = tk.BooleanVar(value=False)
        self.v_w9_date = tk.StringVar(value="")
        w9 = ttk.Frame(form)
        ttk.Checkbutton(w9, text="W-9 on file", variable=self.v_w9).pack(side="left")
        ttk.Label(w9, text="  dated").pack(side="left")
        ttk.Entry(w9, textvariable=self.v_w9_date, width=12).pack(side="left", padx=(4, 0))
        ttk.Label(form, text="Tax form").grid(row=r, column=0, sticky="w", pady=3)
        w9.grid(row=r, column=1, sticky="w", pady=3)
        r += 1
        self.v_hired = tk.StringVar(value="")
        ttk.Label(form, text="Hired").grid(row=r, column=0, sticky="w", pady=3)
        hired = ttk.Frame(form)
        ttk.Entry(hired, textvariable=self.v_hired, width=12).pack(side="left")
        ttk.Label(hired, text="  (for PTO)", style="Muted.TLabel").pack(side="left")
        hired.grid(row=r, column=1, sticky="w", pady=3)
        r += 1
        self.v_pto = tk.StringVar(value="")
        ttk.Label(form, text="PTO a year").grid(row=r, column=0, sticky="w", pady=3)
        pto_row = ttk.Frame(form)
        ttk.Entry(pto_row, textvariable=self.v_pto, width=8).pack(side="left")
        ttk.Label(pto_row, text="  hours (blank = no PTO)", style="Muted.TLabel").pack(side="left")
        pto_row.grid(row=r, column=1, sticky="w", pady=3)
        r += 1
        self.v_full_week = tk.StringVar(value="36")
        ttk.Label(form, text="Full week").grid(row=r, column=0, sticky="w", pady=3)
        fw_row = ttk.Frame(form)
        ttk.Entry(fw_row, textvariable=self.v_full_week, width=8).pack(side="left")
        ttk.Label(fw_row, text="  hours worked (Dashboard)", style="Muted.TLabel").pack(side="left")
        fw_row.grid(row=r, column=1, sticky="w", pady=3)
        r += 1
        self.v_rate = tk.StringVar(value="Rate on file: -")
        ttk.Label(form, textvariable=self.v_rate, style="Muted.TLabel", wraplength=300, justify="left").grid(
            row=r, column=1, sticky="w", pady=(6, 0))
        r += 1
        btns = ttk.Frame(form, padding=(0, 12, 0, 0))
        btns.grid(row=r, column=0, columnspan=2, sticky="ew")
        ttk.Button(btns, text="New", command=self.clear_form).pack(side="left")
        ttk.Button(btns, text="Add", command=self.add).pack(side="left", padx=4)
        ttk.Button(btns, text="Save", style="Accent.TButton", command=self.save).pack(side="left")
        r += 1
        self.btn_deact = ttk.Button(form, text="No Longer With Company", command=self.toggle_active)
        self.btn_deact.grid(row=r, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        r += 1
        ttk.Button(form, text="Delete (duplicate / added by mistake)…", command=self.delete).grid(
            row=r, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        r += 1
        ttk.Button(form, text="Set Pay Rate\u2026", command=self.set_pay_rate).grid(row=r, column=0, columnspan=2,
                                                                                sticky="ew", pady=(8, 0))
        r += 1
        ttk.Button(form, text="Set PTO Rate (flat rate)\u2026", command=self.set_pto_rate).grid(
            row=r, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        r += 1
        ttk.Button(form, text="Set Clock PIN\u2026", command=self.set_clock_pin).grid(row=r, column=0, columnspan=2,
                                                                                  sticky="ew", pady=(8, 0))
        r += 1
        ttk.Button(form, text="Cash Advances…", command=self.cash_advances).grid(row=r, column=0, columnspan=2,
                                                                                  sticky="ew", pady=(8, 0))
        r += 1
        ttk.Button(form, text="Tax & Contact Details…", command=self.details).grid(
            row=r, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        r += 1
        ttk.Button(form, text="Proof of Employment Letter…", command=self.employment_letter).grid(
            row=r, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.clear_form()

    def open_backup(self) -> None:
        if self.app.book is None or self.locked:
            return
        BackupDialog(self, self.app).show()

    # ----- annual statements for a tax professional
    def export_statements(self) -> None:
        book = self.app.book
        if book is None or self.locked:
            return
        emp = book.employees.get(self.selected) if self.selected else None
        choice = ExportStatementsDialog(self, book.company.year, emp, self.app.output_dir).show()
        if not choice:
            return
        only, folder = choice
        try:
            pdf, xlsx = statements.export_annual_statements(book, folder, [only] if only else None)
        except ValueError as exc:
            messagebox.showinfo("Export Annual Statements", str(exc), parent=self)
            return
        except PermissionError:
            messagebox.showerror("Export Annual Statements", "A statement file with the same name is open in "
                                 "another program. Close it and try again.", parent=self)
            return
        self.app.status(f"Exported {pdf.name} and {xlsx.name}")
        if only is None and book.path is not None:   # everyone: the year-end checklist counts this step done
            self.app.settings.data.setdefault("statements_exported", {})[str(book.path)] = \
                date.today().strftime("%m/%d/%Y")
            self.app.settings.save()
        if messagebox.askyesno("Export Annual Statements",
                               f"Saved to {folder}:\n\n  {pdf.name}  (printable statements)\n  {xlsx.name}  "
                               f"(spreadsheet for the tax professional)\n\nOpen the PDF now?", parent=self):
            open_file(pdf)

    # ----- PIN lock
    _form_base: tuple | None = None    # the form as it was filled in (a person opened, or New): to spot unsaved typing
    _kept_form: tuple | None = None    # (workbook, form) set aside by a lock, put back on unlock

    def _form_state(self) -> tuple:
        return (self.selected, *(self.v[k].get() for k in ("first", "last", "address1", "address2", "salary_basis",
                                                           "pay_type")),
                bool(self.v_active.get()), self.notes.get("1.0", "end").strip(), bool(self.v_w9.get()),
                self.v_w9_date.get(), self.v_hired.get(), self.v_pto.get(), self.v_full_week.get())

    def _restore_form(self, state: tuple) -> None:
        """Put back what was typed before a lock, over the saved record of the person it was typed for."""
        (eid, first, last, address1, address2, basis, pay_type, active, notes, w9, w9_date, hired, pto_hours,
         full_week) = state
        if eid is not None:
            # the form only: selecting their row in the list would load the saved record over the typing
            self._show(self.book.employees[eid])
        for key, val in (("first", first), ("last", last), ("address1", address1), ("address2", address2),
                         ("salary_basis", basis), ("pay_type", pay_type)):
            self.v[key].set(val)
        self.v_active.set(active)
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", notes)
        self.v_w9.set(w9)
        self.v_w9_date.set(w9_date)
        self.v_hired.set(hired)
        self.v_pto.set(pto_hours)
        self.v_full_week.set(full_week)
        self._show_basis()

    def on_pin_lock(self) -> None:
        """Clear all employee details as well as hiding them, and forget the unlocked tax ID password. Unsaved
        typing in the form is set aside (the lock can come down mid-edit, when the PIN's 20 minutes are up)."""
        self.app.tin_key = None
        state = self._form_state()
        self._kept_form = (self.book, state) if self._form_base is not None and state != self._form_base else None
        self.clear_form()
        self.tree.delete(*self.tree.get_children())
        self.v_count.set("")

    def on_pin_unlock(self, quiet: bool) -> None:
        self.refresh()
        kept, self._kept_form = self._kept_form, None
        if kept is not None and kept[0] is self.book and (kept[1][0] is None or kept[1][0] in self.book.employees):
            self._restore_form(kept[1])
            self.app.status("What you were typing on the Employees tab was kept. Click Save (or Add) to keep it.")
        else:
            super().on_pin_unlock(quiet)

    @property
    def book(self):
        return self.app.book

    def refresh(self) -> None:
        if self.locked:
            return
        if self.book is None:
            return
        self.tree.delete(*self.tree.get_children())
        # former team members stay in the workbook (bookkeeping) but are hidden unless asked for
        show_former = bool(self.v_show_former.get())
        all_emps = list(self.book.employees.values())
        emps = sorted((e for e in all_emps if e.active or show_former),
                      key=lambda e: (not e.active, e.last_name.lower(), e.first_name.lower()))
        n_former = sum(1 for e in all_emps if not e.active)
        self.v_count.set(f"{len(all_emps) - n_former} active" + (f", {n_former} former" if n_former else ""))
        self.tree.heading("adv", text=f"Advanced {self.book.company.year}")   # cash advances given this year
        for e in emps:
            has = self.book.has_pay_rate(e.employee_id)
            tags = () if e.active else ("inactive",)
            if e.active and not has:
                tags = ("norate",)
            self.tree.insert("", "end", iid=e.employee_id, tags=tags,
                             values=(e.employee_id, e.display_name + ("" if e.active else "  (former)"), pay_type_label(e.pay_type, e.salary_basis),
                                     "Active" if e.active else "Former",
                                     "Yes" if has else "No", self._advanced_text(e.employee_id)))
        if self.selected and self.tree.exists(self.selected):
            self.tree.selection_set(self.selected)
            self.tree.see(self.selected)
        else:
            self.clear_form()

    def _on_select(self, _e=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        e = self.book.employees.get(sel[0])
        if e is None:
            return
        self._show(e)

    def _show(self, e: Employee) -> None:
        """Fill the form with the person's saved record."""
        self.selected = e.employee_id
        self.v_id.set(e.employee_id)
        self.v["first"].set(e.first_name)
        self.v["last"].set(e.last_name)
        self.v["address1"].set(e.address1)
        self.v["address2"].set(e.address2)
        self.v["salary_basis"].set("Per Period" if calc.salary_is_per_period(e) else "Annual")
        self.v["pay_type"].set(e.pay_type)
        self.v_active.set(e.active)
        self.v_status.set("Active" if e.active else "No longer with the company (records kept)")
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", e.notes)
        self.v_rate.set("Rate on file: " + ("Yes" if self.book.has_pay_rate(e.employee_id) else "No")
                        + (("   PTO rate: " + ("Yes" if e.pto_rate else "No")) if calc.is_flat_rate(e) else "")
                        + "   Clock PIN: " + ("set" if e.clock_pin else "none") + self._advances_line(e)
                        + (f"\n{pto.describe(self.book, e)}" if pto.describe(self.book, e) else "")
                        + (f"\nW-9 tax ID {taxid.masked(e)}" if e.tin_last4 else ""))
        self.v_w9.set(e.w9_on_file)
        self.v_w9_date.set(e.w9_date.isoformat() if e.w9_date else "")
        self.v_hired.set(e.hire_date.isoformat() if e.hire_date else "")
        self.v_pto.set(f"{e.pto_allowance_hours.normalize():f}" if e.pto_allowance_hours else "")
        self.v_full_week.set(f"{e.full_week_hours.normalize():f}")
        self.btn_deact.configure(text="No Longer With Company" if e.active else "Reactivate")
        self._form_base = self._form_state()

    def _advanced_text(self, eid: str) -> str:
        given = advances.year_totals(self.book, eid)[1]
        return fmt_money(given) if given else ""

    def _advances_line(self, e: Employee) -> str:
        """e.g. "Cash advances 2026: $160.00 given, $150.00 paid back, owes $10.00 ($25.00 a check)"."""
        carried, given, back, owed = advances.year_totals(self.book, e.employee_id)
        if not (carried or given or back):
            return ""
        year = self.book.company.year
        line = f"\nCash advances {year}: {fmt_money(given)} given"
        if carried:
            line += f" (+ {fmt_money(carried)} carried from {year - 1})"
        line += f", {fmt_money(back)} paid back, owes {fmt_money(owed)}"
        return line + (f" ({fmt_money(e.advance_per_check)} a check)" if owed else "")

    def clear_form(self) -> None:
        self.selected = None
        if self.tree.selection():
            self.tree.selection_remove(*self.tree.selection())
        self.v_id.set("(new)")
        for k in ("first", "last", "address1", "address2"):
            self.v[k].set("")
        self.v["salary_basis"].set("Annual")
        self.v["pay_type"].set("Hourly")
        self.v_active.set(True)
        self.v_status.set("Active")
        self.notes.delete("1.0", "end")
        self.v_rate.set("Rate on file: -")
        self.v_w9.set(False)
        self.v_w9_date.set("")
        self.v_hired.set("")
        self.v_pto.set("")
        self.v_full_week.set("36")
        self.btn_deact.configure(text="No Longer With Company")
        self._form_base = self._form_state()

    def _show_basis(self) -> None:
        """'Salary is per year / per pay period' only applies to salaried people."""
        for w in (self.lbl_basis, self.basis_row):
            if self.v["pay_type"].get() == "Salary":
                w.grid()
            else:
                w.grid_remove()

    def _form_values(self) -> dict | None:
        first, last = self.v["first"].get().strip(), self.v["last"].get().strip()
        if not first and not last:
            messagebox.showwarning("Employees", "Enter at least a first or last name.", parent=self)
            return None
        w9_date = None
        if self.v_w9_date.get().strip():
            try:
                w9_date = parse_date(self.v_w9_date.get())
            except ValueError as exc:
                messagebox.showwarning("Employees", f"W-9 date: {exc}", parent=self)
                return None
        elif self.v_w9.get():
            w9_date = date.today()
        try:
            hired = parse_date(self.v_hired.get()) if self.v_hired.get().strip() else None
        except ValueError as exc:
            messagebox.showwarning("Employees", f"Hired: {exc}", parent=self)
            return None
        try:
            pto_hours = Decimal(self.v_pto.get().strip() or "0")
            if not pto_hours.is_finite() or not 0 <= pto_hours <= 2000:
                raise ArithmeticError
        except ArithmeticError:
            messagebox.showwarning("Employees", "PTO a year: enter the hours (e.g. 40), or leave it blank if this "
                                   "person doesn't get PTO.", parent=self)
            return None
        try:
            full_week = Decimal(self.v_full_week.get().strip() or "36")
            if not full_week.is_finite() or not 1 <= full_week <= 100:
                raise ArithmeticError
        except ArithmeticError:
            messagebox.showwarning("Employees", "Full week: enter the hours worked that make a full week for this "
                                   "person (e.g. 36).", parent=self)
            return None
        return dict(first_name=first, last_name=last, address1=self.v["address1"].get().strip(),
                    address2=self.v["address2"].get().strip(), pay_type=self.v["pay_type"].get() or "Hourly",
                    salary_basis=self.v["salary_basis"].get() or "Annual",
                    active=bool(self.v_active.get()), notes=self.notes.get("1.0", "end").strip(),
                    w9_on_file=bool(self.v_w9.get()), w9_date=w9_date if self.v_w9.get() else None,
                    hire_date=hired, pto_allowance_hours=calc.money(pto_hours),
                    full_week_hours=calc.money(full_week))

    def add(self) -> None:
        if self.book is None:
            return
        if self.selected is not None:   # Add with someone open would copy them into a second person
            cur = self.book.employees.get(self.selected)
            messagebox.showinfo("Employees", f"{cur.full_name if cur else 'Someone'} is open. To add a new person, "
                                "click New first (it clears the form). To save changes to the open person, click "
                                "Save.", parent=self)
            return
        vals = self._form_values()
        if vals is None:
            return
        name = (vals["first_name"].lower(), vals["last_name"].lower())
        same = next((e for e in self.book.employees.values()
                     if (e.first_name.strip().lower(), e.last_name.strip().lower()) == name), None)
        if same is not None and not messagebox.askyesno(
                "Employees", f"There is already a {same.full_name} ({same.employee_id}"
                + ("" if same.active else ", no longer with the company") + "). Add another person with the same "
                "name?", parent=self):
            return
        eid = self.book.next_employee_id()
        emp = Employee(employee_id=eid, **vals)
        self.book.upsert_employee(emp)
        self.selected = eid
        self.app.mark_dirty()
        self.app.refresh_employees()
        self.app.status(f"Added {emp.full_name} ({eid}).")
        if messagebox.askyesno("Employees", f"Set the pay rate for {emp.full_name} now?", parent=self):
            self.set_pay_rate()

    def save(self) -> None:
        if self.selected is None:
            self.add()
            return
        vals = self._form_values()
        if vals is None:
            return
        cur = self.book.employees[self.selected]
        new = dataclasses.replace(cur, **vals)
        basis_changed = (is_salaried(cur) and is_salaried(new)
                         and calc.salary_is_per_period(cur) != calc.salary_is_per_period(new))
        kinds = {pay_kind(cur), pay_kind(new)} - {"owner"}   # the rate means something else: enter it again
        type_changed = ((len(kinds) == 2 or basis_changed) and self.book.has_pay_rate(cur.employee_id))
        if type_changed:
            want = salary_amount_text(new, self.book.company) if is_salaried(new) else \
                "a flat rate per book hour" if calc.is_flat_rate(new) else "an hourly rate"
            old_label = pay_type_label(cur.pay_type, cur.salary_basis)
            new_label = pay_type_label(new.pay_type, new.salary_basis)
            if not messagebox.askokcancel(
                    "Pay type changed", f"{new.full_name} is changing from {old_label} to "
                    f"{new_label}.\n\nThe rate on file must be re-entered as {want}. "
                    "The old rate will be cleared and they will be left out of Pay & Checks until a new one "
                    "is set.", parent=self):
                return
        paid_this_year = any(r.employee_id == cur.employee_id and not r.voided for r in self.book.payroll)
        if calc.is_owner(new) and not calc.is_owner(cur) and paid_this_year and not messagebox.askokcancel(
                "Owner", f"{new.full_name} was paid by check this year. As an Owner they won't be paid in Pay & "
                "Checks and are left out of the annual (1099) statements, including the checks already written. "
                "Keep them as they are until the statements are done if those checks need to be reported.",
                parent=self):
            return
        if new != cur:
            self.book.upsert_employee(new)
            if type_changed:
                self.book.set_pay_rate(new.employee_id, ZERO)
            self.app.mark_dirty()
            self.app.refresh_employees()
        self.app.status(f"Saved {new.full_name}.")
        if type_changed:
            self.set_pay_rate()

    def toggle_active(self) -> None:
        if self.selected is None:
            return
        cur = self.book.employees[self.selected]
        if cur.active:
            if not messagebox.askyesno(
                    "No Longer With Company",
                    f"Mark {cur.full_name} as no longer with the company?\n\n"
                    "Their name, time records and checks are kept in the workbook for bookkeeping, "
                    "but they will no longer appear on the Time Card, in Pay & Checks, or in these lists.\n\n"
                    "To bring them back later, tick 'Show former team members' and click Reactivate.",
                    parent=self):
                return
        self.book.upsert_employee(dataclasses.replace(cur, active=not cur.active))
        self.app.mark_dirty()
        if cur.active and not self.v_show_former.get():
            self.selected = None
        self.app.refresh_employees()
        self.app.status(f"{cur.full_name} " + ("is marked as no longer with the company (records kept)."
                                               if cur.active else "has been reactivated."))

    def delete(self) -> None:
        """Remove a person added by mistake (a duplicate). Anyone with checks or other money records is refused:
        mark them "No Longer With Company" so the books keep them."""
        if self.book is None or self.locked:
            return
        if self.selected is None:
            messagebox.showinfo("Delete", "Select the person to delete first.", parent=self)
            return
        emp = self.book.employees[self.selected]
        recs = self.book.employee_records(emp.employee_id)
        days = recs.pop("time card days", 0)
        if recs:
            messagebox.showwarning(
                "Delete", f"{emp.full_name} ({emp.employee_id}) can't be deleted: they have "
                + ", ".join(f"{n} {k}" for k, n in recs.items()) + ", which the books need to keep.\n\n"
                "If they're no longer with the company, use No Longer With Company instead.", parent=self)
            return
        twins = [e for e in self.book.employees.values() if e.employee_id != emp.employee_id
                 and (e.first_name.strip().lower(), e.last_name.strip().lower())
                 == (emp.first_name.strip().lower(), emp.last_name.strip().lower())]
        msg = f"Delete {emp.full_name} ({emp.employee_id})?"
        if twins:
            msg += f"\n\nThe other {emp.full_name} ({', '.join(e.employee_id for e in twins)}) is kept."
        if days:
            msg += (f"\n\nThis also deletes their {days} time card day(s). If those hours belong to the real "
                    f"{emp.full_name}, enter them there first.")
        if not messagebox.askyesno("Delete", msg + "\n\nThis can't be undone (except by restoring a backup).",
                                   icon="warning", parent=self):
            return
        self.book.remove_employee(emp.employee_id)
        self.selected = None
        self.app.mark_dirty()
        self.app.refresh_employees()
        self.app.status(f"Deleted {emp.full_name} ({emp.employee_id}).{self.app.save_hint()}")

    def set_clock_pin(self) -> None:
        if self.selected is None:
            messagebox.showinfo("Clock PIN", "Select an employee first.", parent=self)
            return
        emp = self.book.employees[self.selected]
        others = [e for e in self.book.employees.values() if e.active and e.employee_id != emp.employee_id]
        result = ClockPinDialog(self, emp, others).show()
        if result is None:
            return
        self.book.upsert_employee(dataclasses.replace(emp, clock_pin=result))
        self.app.mark_dirty()
        self.app.refresh_employees()
        self.app.status(f"Clock PIN {'set' if result else 'removed'} for {emp.full_name}.{self.app.save_hint()}")

    def details(self) -> None:
        if self.selected is None:
            messagebox.showinfo("Tax & Contact Details", "Select an employee first.", parent=self)
            return
        emp = self.book.employees[self.selected]
        r = DetailsDialog(self, self.book, emp, self.app).show()
        if r is None:
            return
        self.app.tin_key = r.pop("key")
        tin = r.pop("tin")
        if tin is not None:
            r["tin_enc"] = taxid.encrypt(self.app.tin_key, tin) if tin else ""
            r["tin_last4"] = tin[-4:] if tin else ""
        emp = self.book.employees[self.selected]   # the password may have been set or changed in the window
        self.book.upsert_employee(dataclasses.replace(emp, **r))
        self.app.mark_dirty()
        self.app.refresh_employees()
        self.app.status(f"Saved the details for {emp.full_name}.{self.app.save_hint()}")

    def employment_letter(self) -> None:
        """Make the selected person's proof of employment letter (PDF) and open it to print. Changes nothing in the
        workbook, and no copy is kept in the output folder (the owner, 12/30): it's printed and signed, like a check
        handed over, and the viewer's Save As keeps one when needed."""
        if self.book is None or self.locked:
            return
        if self.selected is None:
            messagebox.showinfo(EmploymentLetterDialog.TITLE, "Select an employee first.", parent=self)
            return
        emp = self.book.employees[self.selected]
        if calc.is_owner(emp):
            messagebox.showinfo(EmploymentLetterDialog.TITLE, f"{emp.full_name} is an Owner, not someone the business "
                                "employs, so there's no letter to make.", parent=self)
            return
        letter = EmploymentLetterDialog(self, self.book, emp).show()
        if letter is None:
            return
        try:
            out = letter_path(f"Proof of Employment - {emp.full_name} {letter.written:%Y-%m-%d}.pdf")
            path = employment_letter.render_letter(self.book, letter, out)
        except OSError as exc:   # Windows' temp folder full or blocked
            messagebox.showwarning(EmploymentLetterDialog.TITLE, f"The letter couldn't be made:\n{exc}", parent=self)
            return
        self.app.status("Letter opened to print and sign. No copy is kept; save one from the viewer if you need it.")
        open_file(path)

    def cash_advances(self) -> None:
        if self.selected is None:
            messagebox.showinfo("Cash Advances", "Select an employee first.", parent=self)
            return
        emp = self.book.employees[self.selected]
        r = AdvancesDialog(self, self.book, emp).show()
        if r is None:
            return
        self.book.advances = [a for a in self.book.advances if a.advance_id not in set(r["removed"])]
        for d, amt, memo in r["added"]:
            advances.add_advance(self.book, emp.employee_id, amt, d, memo)
        if r["per_check"] != emp.advance_per_check:
            self.book.upsert_employee(dataclasses.replace(emp, advance_per_check=r["per_check"]))
        self.app.mark_dirty()
        self.app.refresh_employees()
        self.app.status(f"{emp.full_name} owes {fmt_money(advances.balance(self.book, emp.employee_id))} on cash "
                        f"advances.{self.app.save_hint()}")

    def set_pto_rate(self) -> None:
        if self.selected is None:
            messagebox.showinfo("Set PTO Rate", "Select an employee first.", parent=self)
            return
        emp = self.book.employees[self.selected]
        if not calc.is_flat_rate(emp):
            messagebox.showinfo("Set PTO Rate", "A PTO rate is only for flat-rate workers (hourly people are paid "
                                "their hourly rate for PTO, per Company Settings > Time off).", parent=self)
            return
        rate = PtoRateDialog(self, emp).show()
        if rate is None:
            return
        self.book.upsert_employee(dataclasses.replace(emp, pto_rate=rate))
        self.app.mark_dirty()
        self.app.refresh_employees()
        self.app.status(f"PTO rate saved for {emp.full_name}.{self.app.save_hint()}")

    def set_pay_rate(self) -> None:
        if self.selected is None:
            messagebox.showinfo("Set Pay Rate", "Select an employee first.", parent=self)
            return
        emp = self.book.employees[self.selected]
        if PayRateDialog(self, self.book, emp).show():
            self.app.mark_dirty()
            self.app.refresh_employees()
            self.app.status(f"Pay rate saved for {emp.full_name}.")
