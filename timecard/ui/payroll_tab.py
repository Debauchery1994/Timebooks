"""Pay & Checks tab: calculate, record, print and void checks."""
from __future__ import annotations

import re
import tkinter as tk
from datetime import date
from decimal import Decimal
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk
from typing import TYPE_CHECKING

from ..calc import ZERO
from ..models import HoursSummary, PayrollRecord
from .. import advances, calc, checks, money, repairs, vendor_payments
from .common import (
    FlowFrame, THREE_UP_LAYOUTS, _has_pay_hours, fmt_hours, fmt_money, fmt_period, is_salaried, open_file, parse_date,
    parse_money, period_index_for, scroll_page, style_tree,
)
from .dialogs import AlreadyPaidDialog
from .pin import PinLockable
from .vendor_checks_panel import VendorChecksPanel

if TYPE_CHECKING:
    from .app import App


_UNPAID_NOTE = re.compile(r" · unpaid leave \d+ days?$")


def unpaid_note(days: int) -> str:
    """The memo note for a salaried check with unpaid leave days (1.7)."""
    return f" · unpaid leave {days} day{'s' if days != 1 else ''}"


class PayrollTab(PinLockable, ttk.Frame):
    pin_key = "payroll"
    pin_what = "Pay and check records"
    pin_purpose = "calculate, print or void checks"

    """Pay & Checks: contractors are paid hours x rate (or a flat amount) minus an Adjustment. No taxes."""

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        self.periods: list[tuple[date, date]] = []
        self.period_chosen = False   # True once the user picks a period; until then follow the default
        self.preview: dict[str, dict] = {}   # eid -> {emp, hours, other, memo, record, dup}
        self.preview_period: tuple[date, date] | None = None
        self._ot_shown: bool | None = None

        # Two pages: Payroll (as before) and Vendor Checks (1.4; only when Vendors is turned on). Both lock with the
        # tab's PIN lock (they're inside it).
        self.views = ttk.Notebook(self)
        self.views.pack(fill="both", expand=True)
        page = ttk.Frame(self.views, padding=4)
        self.views.add(page, text="  Payroll  ")
        pp = scroll_page(page)   # at large text on a small screen the buttons and recorded checks were out of reach
        self.vendor_panel = VendorChecksPanel(self.views, app)
        self.views.add(self.vendor_panel, text="  Vendor Checks  ")
        self.views.hide(self.vendor_panel)
        top = FlowFrame(pp)
        top.pack(fill="x")
        g1 = top.group()
        ttk.Label(g1, text="Pay period").pack(side="left")
        ttk.Button(g1, text="\u25C0", width=3, command=lambda: self.step_period(-1)).pack(side="left", padx=(6, 2))
        self.cb_period = ttk.Combobox(g1, state="readonly", width=31)
        self.cb_period.pack(side="left")
        self.cb_period.bind("<<ComboboxSelected>>", lambda e: self._chose_period())
        ttk.Button(g1, text="\u25B6", width=3, command=lambda: self.step_period(1)).pack(side="left", padx=(2, 0))
        g2 = top.group()
        ttk.Label(g2, text="Check date").pack(side="left")
        self.v_check_date = tk.StringVar(value=date.today().isoformat())
        ttk.Entry(g2, textvariable=self.v_check_date, width=12).pack(side="left", padx=6)
        ttk.Button(g2, text="Calculate", style="Accent.TButton", command=self.calculate).pack(side="left", padx=6)

        cols = ("emp", "hours", "ot", "amount", "adj", "advance", "net", "memo")
        self.tree = ttk.Treeview(pp, columns=cols, show="headings", height=8)
        for c, h, w, a in (("emp", "Name", 200, "w"), ("hours", "Hours", 80, "e"), ("ot", "OT Hrs", 70, "e"),
                           ("amount", "Amount", 100, "e"), ("adj", "Adjustment ✎", 110, "e"),
                           ("advance", "Advance ✎", 100, "e"),
                           ("net", "Check Amount", 110, "e"), ("memo", "Memo ✎", 320, "w")):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor=a, stretch=(c in ("emp", "memo")))
        style_tree(self.tree)
        self.tree.pack(fill="both", expand=True, pady=(10, 0))
        self.tree.bind("<Double-1>", self._on_double)
        self.v_note = tk.StringVar()
        ttk.Label(pp, textvariable=self.v_note, style="Muted.TLabel", wraplength=900,
                  justify="left").pack(anchor="w", pady=(4, 0))

        self.btn_flow = btns = FlowFrame(pp, gap=8, padding=(0, 8))   # wraps at large text instead of cutting off
        btns.pack(fill="x")
        b1, b2, b3 = btns.group(), btns.group(), btns.group()
        self.btn_record = ttk.Button(b1, text="Record Pay & Print Checks", style="Accent.TButton",
                                     command=self.record_and_print)
        self.btn_record.pack(side="left")
        ttk.Button(b1, text="Record & Print Selected", command=self.record_selected).pack(side="left", padx=(6, 0))
        self.btn_reprint = ttk.Button(b2, text="Reprint Checks", command=self.reprint)
        self.btn_reprint.pack(side="left")
        ttk.Button(b2, text="Print Register", command=self.print_register).pack(side="left", padx=6)
        ttk.Button(b2, text="Void Check…", command=self.void_check).pack(side="left")
        self.btn_align = ttk.Button(b3, text="Print Alignment Test", command=self.alignment_test)
        self.btn_align.pack(side="left")

        ttk.Label(pp, text="Checks recorded for this period", style="Section.TLabel").pack(anchor="w", pady=(6, 4))
        rcols = ("no", "date", "emp", "hours", "amount", "net", "void")
        self.rtree = ttk.Treeview(pp, columns=rcols, show="headings", height=6)
        for c, h, w, a in (("no", "Check #", 80, "center"), ("date", "Check Date", 100, "center"),
                           ("emp", "Name", 200, "w"), ("hours", "Hours", 80, "e"), ("amount", "Amount", 100, "e"),
                           ("net", "Check Amount", 110, "e"), ("void", "Voided", 70, "center")):
            self.rtree.heading(c, text=h)
            self.rtree.column(c, width=w, anchor=a, stretch=(c == "emp"))
        style_tree(self.rtree)
        self.rtree.pack(fill="both", expand=True)

    HINT = ("Double-click Adjustment (positive deducts, negative adds, e.g. a reimbursement), Advance (cash advance "
            "paid back) or Memo to edit. To pay one person at a time, click their name, then Record & Print Selected.")

    @property
    def book(self):
        return self.app.book

    @property
    def ot_enabled(self) -> bool:
        return bool(self.book is not None and getattr(self.book.company, "overtime_enabled", False))

    @property
    def layout(self) -> str:
        return getattr(self.book.company, "check_layout", "voucher") if self.book is not None else "voucher"

    def _apply_layout(self) -> None:
        """Button labels follow the check layout; handwrite prints a list instead of checks."""
        hand = self.layout == "handwrite"
        self.btn_record.configure(text="Record Pay & Print Checks-to-Write List" if hand
                                  else "Record Pay & Print Checks")
        self.btn_reprint.configure(text="Print Checks-to-Write List" if hand else "Reprint Checks")
        self.btn_align.configure(state="disabled" if hand else "normal")
        self.btn_flow.relayout()   # the labels' widths changed

    def _apply_columns(self) -> None:
        self._apply_layout()
        ot = self.ot_enabled
        if ot != self._ot_shown:
            self.tree["displaycolumns"] = ("emp", "hours", "ot", "amount", "adj", "advance", "net", "memo") if ot \
                else ("emp", "hours", "amount", "adj", "advance", "net", "memo")
            self.tree.heading("hours", text="Reg Hrs" if ot else "Hours")
            self._ot_shown = ot

    def refresh(self) -> None:
        if self.book is None:
            return
        if self.book.company.use_vendors:
            self.views.add(self.vendor_panel)
            self.vendor_panel.refresh()
        else:
            self.views.hide(self.vendor_panel)
        self._apply_columns()
        old = self.selected_period()
        self.periods = calc.periods_in_year(self.book.company)
        self.cb_period["values"] = [fmt_period(p) for p in self.periods]
        if old in self.periods and self.period_chosen:
            self.cb_period.current(self.periods.index(old))
        elif self.periods:
            self.cb_period.current(self._default_period_index())
        self.on_period_change()

    def _default_period_index(self) -> int:
        """The pay period containing today, or the one before it when the company holds a period back
        (Company Settings > Pay timing)."""
        today = date.today()
        idx = period_index_for(self.periods, today)
        held_back = (self.book.company.pay_hold_back or "").strip().lower() == "one"
        if held_back and idx > 0 and self.periods[idx][0] <= today <= self.periods[idx][1]:
            idx -= 1
        return idx

    def _unpaid_hourly(self, period: tuple[date, date]) -> set[str]:
        """Active hourly people with hours (or paid time off) in `period` and no (non-voided) check for it yet."""
        start, end = period
        paid = {r.employee_id for r in self.book.records_for_period(start, end) if not r.voided}
        return {e.employee_id for e in self.book.active_employees()
                if not is_salaried(e) and not calc.is_owner(e) and not calc.is_flat_rate(e) and e.employee_id not in paid
                and _has_pay_hours(calc.summarize_hours(self.book.entries_for(e.employee_id, start, end),
                                                        self.book.company, start, end))}

    def _hours_elsewhere(self, eid: str, current: tuple[date, date]) -> tuple[date, date] | None:
        """The latest other period (up to today) where `eid` has unpaid hours, if any."""
        today = date.today()
        for p in reversed(self.periods):
            if p != current and p[0] <= today and eid in self._unpaid_hourly(p):
                return p
        return None

    def selected_period(self) -> tuple[date, date] | None:
        i = self.cb_period.current()
        return self.periods[i] if 0 <= i < len(self.periods) else None

    def step_period(self, delta: int) -> None:
        i = self.cb_period.current() + delta
        if 0 <= i < len(self.periods):
            self.cb_period.current(i)
            self._chose_period()

    def go_to_period(self, start: date) -> None:
        """Home's "Pay period ... not paid yet" (1.10): that period, calculated."""
        if self.book is None or self.locked:
            return
        self.views.select(0)
        idx = next((i for i, p in enumerate(self.periods) if p[0] == start), None)
        if idx is None:
            self.app.status("That pay period isn't in this workbook's year.", error=True)
            return
        self.cb_period.current(idx)
        self._chose_period()
        self.calculate(quiet=True)

    def pay_vendor(self, vendor_id: str) -> None:
        """Home's "Pay <vendor> by check" (1.10): the Vendor Checks page, Pay Bills with their bills ticked."""
        if self.book is None or self.locked or not self.book.company.use_vendors:
            return
        self.views.select(self.vendor_panel)
        self.vendor_panel.pay(vendor_id)

    def _chose_period(self) -> None:
        self.period_chosen = True   # keep the user's choice instead of the automatic default
        self.on_period_change()

    def on_shown(self) -> None:
        """Tab opened: until the user picks a period, follow the default (hours may have been entered since), then
        calculate, so the period's checks are there without clicking Calculate."""
        if self.book is not None and self.book.company.use_vendors:
            self.vendor_panel.refresh()      # vendors may have been added or renamed on the Vendors tab
        if self.book is not None and not self.period_chosen and not self.preview and self.periods:
            idx = self._default_period_index()
            if idx != self.cb_period.current():
                self.cb_period.current(idx)
                self.on_period_change()
        self.load_recorded()
        if not self.locked:   # a locked tab calculates when it's unlocked
            self.calculate(quiet=True)

    def on_pin_unlock(self, quiet: bool) -> None:
        if self.winfo_ismapped():
            self.calculate(quiet=True)
        super().on_pin_unlock(quiet)

    def on_period_change(self) -> None:
        self.preview.clear()
        self.preview_period = None
        self.tree.delete(*self.tree.get_children())
        self.v_note.set("Click Calculate to preview this period's checks. " + self.HINT)
        self.load_recorded()

    def load_recorded(self) -> None:
        self.rtree.delete(*self.rtree.get_children())
        p = self.selected_period()
        if p is None or self.book is None:
            return
        for r in sorted(self.book.records_for_period(*p), key=lambda r: r.check_number):
            self.rtree.insert("", "end", iid=str(r.check_number), tags=("void",) if r.voided else (),
                              values=(r.check_number, f"{r.check_date:%m/%d/%Y}", r.employee_name,
                                      fmt_hours(r.regular_hours + r.overtime_hours), fmt_money(r.gross_pay),
                                      fmt_money(r.net_pay), "Yes" if r.voided else "No"))

    def _check_date(self, quiet: bool = False) -> date | None:
        try:
            return parse_date(self.v_check_date.get())
        except ValueError as exc:
            if not quiet:
                messagebox.showwarning("Pay & Checks", str(exc), parent=self)
            return None

    @staticmethod
    def default_memo(start: date, end: date, hours: HoursSummary, salaried: bool = False) -> str:
        span = f"{start:%m/%d}\u2013{end:%m/%d/%Y}" if start.year == end.year else \
            f"{start:%m/%d/%Y}\u2013{end:%m/%d/%Y}"
        off = f" + {hours.paid_leave:.2f} time off" if hours.paid_leave else ""
        if salaried:
            return f"Salary {span}" + (f" \u00b7 {hours.total:.2f} hrs" if hours.total else "")
        return f"Contract labor {span} \u00b7 {hours.total:.2f} hrs{off}"

    @staticmethod
    def flat_memo(start: date, end: date, book_hrs: Decimal, pto_hrs: Decimal) -> str:
        span = f"{start:%m/%d}\u2013{end:%m/%d/%Y}" if start.year == end.year else \
            f"{start:%m/%d/%Y}\u2013{end:%m/%d/%Y}"
        return f"Flat rate {span} \u00b7 {book_hrs:.2f} book hrs" + (f" + {pto_hrs:.2f} PTO" if pto_hrs else "")

    def _compute(self, item: dict, check_number: int, check_date: date) -> PayrollRecord:
        """The check for a preview row. The advance paid back is held to what the person owes right now."""
        start, end = self.preview_period
        owed = advances.balance(self.book, item["emp"].employee_id)
        return calc.compute_payroll(item["emp"], item["hours"], self.book.company, check_number=check_number,
                                    check_date=check_date, period_start=start, period_end=end,
                                    other_deductions=item["other"], memo=item["memo"],
                                    advance_repaid=min(item.get("advance", ZERO), owed),
                                    book_hours=item.get("book_hours", ZERO),
                                    pto_hours=item.get("pto_hours", ZERO), unpaid_days=item.get("unpaid", (0, 0)))

    def _plan_advance(self, item: dict, check_date: date) -> None:
        """Fill in the advance paid back: the person's per-check amount, but never more than they owe or than the
        check (e.g. 25.00 a check with 10.00 owed takes 10.00)."""
        item["advance"] = ZERO
        before = self._compute(item, 0, check_date)
        item["advance"] = advances.repayment_for(self.book, item["emp"], before.net_pay)

    def calculate(self, quiet: bool = False) -> None:
        """Preview the period's checks. `quiet` (the tab calculating by itself) says everything in the note under the
        list instead of in pop-ups."""
        if self.book is None:
            return
        self.app.commit_pending()
        self._apply_columns()
        p = self.selected_period()
        cd = self._check_date(quiet)
        if p is None or cd is None:
            return
        start, end = p
        # typed-in adjustments, memos and advance amounts stay; an advance not typed in is planned again, and a memo
        # not typed in is made again (it kept the hours from the last Calculate, and printed them, 12/30)
        keep = {k: (v["other"], v["memo"] if v.get("memo_typed") else None,
                    v["advance"] if v.get("advance_typed") else None)
                for k, v in self.preview.items()} if self.preview_period == p else {}
        self.preview.clear()
        self.preview_period = p
        already = {r.employee_id for r in self.book.records_for_period(start, end) if not r.voided}
        no_rate, dups, no_hours, on_leave = [], [], [], []
        for emp in self.book.active_employees():
            if calc.is_owner(emp):   # owners take draws: no payroll checks
                continue
            entries = self.book.entries_for(emp.employee_id, start, end)
            hours = calc.summarize_hours(entries, self.book.company, start, end)
            flat = calc.is_flat_rate(emp)   # paid book hours on repair orders (+ PTO at their own rate), not clock hours
            book_hrs = repairs.book_hours(self.book, emp.employee_id, start, end) if flat else ZERO
            pto_hrs = repairs.pto_hours(self.book, emp.employee_id, start, end) if flat and emp.pto_rate \
                else ZERO
            if flat and not (book_hrs or pto_hrs):
                no_hours.append(emp)
                continue
            if not flat and not _has_pay_hours(hours) and not is_salaried(emp):   # salaried: paid every period
                no_hours.append(emp)
                continue
            if not self.book.has_pay_rate(emp.employee_id):
                no_rate.append(emp.full_name)
                continue
            unpaid = (0, 0)
            if is_salaried(emp):   # each Mon-Fri day of unpaid leave takes its share off the salary
                unpaid = calc.unpaid_salary_days(entries, start, end)
                if unpaid[0] and unpaid[0] == unpaid[1]:
                    on_leave.append(emp.full_name)
                    continue
            memo0 = self.flat_memo(start, end, book_hrs, pto_hrs) if flat else \
                self.default_memo(start, end, hours, is_salaried(emp))
            if unpaid[0]:
                memo0 += unpaid_note(unpaid[0])
            other, typed, adv = keep.get(emp.employee_id, (ZERO, None, None))
            memo = memo0 if typed is None else typed
            if is_salaried(emp):   # a kept memo gets today's unpaid days, not the ones from the last Calculate
                memo = _UNPAID_NOTE.sub("", memo) + (unpaid_note(unpaid[0]) if unpaid[0] else "")
            item = dict(emp=emp, hours=hours, other=other, memo=memo, dup=emp.employee_id in already, advance=adv,
                        advance_typed=adv is not None, memo_typed=typed is not None, book_hours=book_hrs,
                        pto_hours=pto_hrs, unpaid=unpaid)
            if adv is None:
                self._plan_advance(item, cd)
            item["record"] = self._compute(item, 0, cd)
            self.preview[emp.employee_id] = item
            if item["dup"]:
                dups.append(emp.full_name)
        self._render_preview()
        notes = []
        elsewhere = [(e, self._hours_elsewhere(e.employee_id, p)) for e in no_hours]
        elsewhere = [(e, q) for e, q in elsewhere if q is not None]
        if no_hours and not self.book.company.use_timecards:
            notes.append("Time cards are turned off (Company Settings > Features), so hourly people aren't paid "
                         "here: " + ", ".join(e.full_name for e in no_hours) + ".")
        elif elsewhere:
            notes.append("No hours in this period for " + "; ".join(
                f"{e.full_name} (has unpaid hours in {q[0]:%m/%d}-{q[1]:%m/%d})" for e, q in elsewhere)
                + ". Choose that pay period above to pay them.")
        elif no_hours and not self.preview:
            notes.append("No hours were entered on the Time Card for this pay period.")
        if dups:
            notes.append("Already paid for this period (shown in orange): " + ", ".join(dups) + ".")
        if no_rate:
            notes.append("Excluded - no pay rate on file: " + ", ".join(no_rate) + ".")
        if on_leave:
            notes.append("No check - unpaid leave every working day of this period: " + ", ".join(on_leave) + ".")
        c = self.book.company
        if any((c.federal_withholding_pct, c.state_withholding_pct, c.social_security_pct, c.medicare_pct)):
            notes.append("Note: withholding % values under Company Settings > Advanced are not zero and are "
                         "being subtracted from the check amounts.")
        self.v_note.set("  ".join(notes) or f"{len(self.preview)} check(s) ready. " + self.HINT)
        if no_rate and not quiet:
            messagebox.showwarning("Pay & Checks", "These contractors have hours but no pay rate on file and "
                                   "were excluded:\n\n" + "\n".join(no_rate) +
                                   "\n\nSet a rate on the Employees tab, then Calculate again.", parent=self)
        if dups and not quiet:
            messagebox.showwarning("Pay & Checks", "Checks for this period are already recorded for:\n\n" +
                                   "\n".join(dups), parent=self)
        self.app.status(f"Calculated {len(self.preview)} check(s) for {fmt_period(p)}.")

    def _render_preview(self) -> None:
        selected = self.tree.selection()   # kept across the rebuild: Record & Print Selected goes by it
        self.tree.delete(*self.tree.get_children())
        tot_h = tot_ot = tot_amt = tot_adj = tot_adv = tot_net = ZERO
        for eid, item in sorted(self.preview.items(), key=lambda kv: kv[1]["emp"].display_name.lower()):
            r: PayrollRecord = item["record"]
            tot_h += r.regular_hours
            tot_ot += r.overtime_hours
            tot_amt += r.gross_pay
            tot_adj += r.other_deductions
            tot_adv += r.advance_repaid
            tot_net += r.net_pay
            hrs = r.regular_hours if self.ot_enabled else r.regular_hours + r.overtime_hours
            hrs_txt = "Salaried" if is_salaried(item["emp"]) and not (r.regular_hours + r.overtime_hours) \
                else fmt_hours(hrs)
            name = item["emp"].display_name + ("  (already paid)" if item["dup"] else "")
            self.tree.insert("", "end", iid=eid, tags=("dup",) if item["dup"] else (),
                             values=(name, hrs_txt, fmt_hours(r.overtime_hours), fmt_money(r.gross_pay),
                                     self._fmt_adj(r.other_deductions), self._fmt_adj(r.advance_repaid),
                                     fmt_money(r.net_pay), r.memo))
        if self.preview:
            self.tree.insert("", "end", iid="__total__", tags=("total",),
                             values=(f"Total ({len(self.preview)} checks)",
                                     fmt_hours(tot_h if self.ot_enabled else tot_h + tot_ot), fmt_hours(tot_ot),
                                     fmt_money(tot_amt), self._fmt_adj(tot_adj), self._fmt_adj(tot_adv),
                                     fmt_money(tot_net), ""))
        self.tree.selection_set([iid for iid in selected if iid in self.preview])

    @staticmethod
    def _fmt_adj(x: Decimal) -> str:
        if not x:
            return ""
        return f"-{fmt_money(x)}" if x > 0 else f"+{fmt_money(-x)}"

    def _on_double(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)
        if not iid or iid not in self.preview:
            return
        try:
            name = self.tree["displaycolumns"][int(col[1:]) - 1]
        except (ValueError, IndexError):
            return
        if name == "adj":
            self.edit_adjustment(iid)
        elif name == "advance":
            self.edit_advance(iid)
        elif name == "memo":
            self.edit_memo(iid)
        else:
            self.v_note.set(self.HINT)

    def edit_adjustment(self, eid: str) -> None:
        item = self.preview[eid]
        s = simpledialog.askstring(
            "Adjustment", f"Adjustment for {item['emp'].full_name}:\n"
            "positive = deduct from the check, negative = add (e.g. -25.00 for a reimbursement)",
            initialvalue=f"{item['other']:.2f}", parent=self)
        if s is None:
            return
        try:
            amt = parse_money(s)
        except ValueError as exc:
            messagebox.showwarning("Adjustment", str(exc), parent=self)
            return
        cd = self._check_date()
        if cd is None:
            return
        trial = dict(item, other=amt)
        rec = self._compute(trial, 0, cd)
        if rec.net_pay < 0 and rec.advance_repaid:   # take less of the advance back rather than refuse
            trial["advance"] = max(rec.advance_repaid + rec.net_pay, ZERO)
            rec = self._compute(trial, 0, cd)
        if rec.net_pay < 0:
            messagebox.showwarning("Adjustment", "That would make the check amount negative.", parent=self)
            return
        item["other"], item["advance"], item["record"] = amt, trial.get("advance", item["advance"]), rec
        self._render_preview()

    def edit_advance(self, eid: str) -> None:
        item = self.preview[eid]
        emp = item["emp"]
        owed = advances.balance(self.book, emp.employee_id)
        if not owed and not item["advance"]:
            messagebox.showinfo("Advance", f"{emp.full_name} doesn't owe anything on cash advances. Add an advance "
                                "on the Employees tab.", parent=self)
            return
        s = simpledialog.askstring(
            "Advance", f"Cash advance paid back out of this check for {emp.full_name}:\n"
            f"they owe {fmt_money(owed)} (usually {fmt_money(emp.advance_per_check)} a check; 0 to skip this check)",
            initialvalue=f"{item['advance']:.2f}", parent=self)
        if s is None:
            return
        try:
            amt = parse_money(s or "0")
        except ValueError as exc:
            messagebox.showwarning("Advance", str(exc), parent=self)
            return
        if amt < 0 or amt > owed:
            messagebox.showwarning("Advance", f"Enter 0 to {fmt_money(owed)} (what {emp.full_name} owes).",
                                   parent=self)
            return
        cd = self._check_date()
        if cd is None:
            return
        rec = self._compute(dict(item, advance=amt), 0, cd)
        if rec.net_pay < 0:
            messagebox.showwarning("Advance", "That would make the check amount negative.", parent=self)
            return
        item["advance"], item["record"], item["advance_typed"] = amt, rec, True
        self._render_preview()

    def edit_memo(self, eid: str) -> None:
        item = self.preview[eid]
        s = simpledialog.askstring("Memo", f"Check memo for {item['emp'].full_name}:", initialvalue=item["memo"],
                                   parent=self)
        if s is None:
            return
        new = s.strip()[:80]
        if new != item["memo"]:   # OK without a change leaves it the automatic one
            item["memo"], item["memo_typed"] = new, True
        cd = self._check_date()
        if cd is not None:
            item["record"] = self._compute(item, 0, cd)
        self._render_preview()

    def record_selected(self) -> None:
        self.record_and_print(only_selected=True)

    def record_and_print(self, only_selected: bool = False) -> None:
        """Record and print the calculated checks: all of them, or only the people selected in the list."""
        if self.book is None:
            return
        if not self.preview or self.preview_period != self.selected_period():
            messagebox.showinfo("Pay & Checks", "Click Calculate first to preview this period's checks.",
                                parent=self)
            return
        cd = self._check_date()
        if cd is None:
            return
        if money.is_closed(self.book, cd):
            messagebox.showwarning("Pay & Checks", money.closed_message(self.book), parent=self)
            return
        items = sorted(self.preview.values(), key=lambda it: it["emp"].display_name.lower())
        if only_selected:
            chosen = set(self.tree.selection())
            items = [it for it in items if it["emp"].employee_id in chosen]
            if not items:
                messagebox.showinfo("Pay & Checks", "Click a name in the list first, then Record & Print Selected. "
                                    "(Hold Ctrl to pick more than one.)", parent=self)
                return
        dups = [it for it in items if it["dup"]]
        reprints: list[PayrollRecord] = []   # checks they already have, printed again; never a second check
        if dups:
            choice = AlreadyPaidDialog(self, [it["emp"].full_name for it in dups]).show()
            if choice is None:
                return
            items = [it for it in items if not it["dup"]]
            if choice == "reprint":
                again = {it["emp"].employee_id for it in dups}
                reprints = [r for r in self.book.records_for_period(*self.preview_period)
                            if not r.voided and r.employee_id in again]
        if not items:
            if reprints:
                reprints.sort(key=lambda r: r.check_number)
                self._print_checks(reprints, f"Checks reprint #{reprints[0].check_number}-"
                                   f"{reprints[-1].check_number}.pdf", f"Reprinted {len(reprints)} check(s).")
            else:
                messagebox.showinfo("Pay & Checks", "There are no checks to record.", parent=self)
            return
        start_no = simpledialog.askinteger("Starting check number", "First check number:", parent=self,
                                           initialvalue=vendor_payments.next_check_number(self.book), minvalue=1)
        if start_no is None:
            return
        numbers = list(range(start_no, start_no + len(items)))
        # one checkbook: payroll and vendor checks never share a number
        clash = sorted(set(numbers) & vendor_payments.used_check_numbers(self.book))
        if clash:
            messagebox.showerror("Pay & Checks", f"Check number(s) already used: {', '.join(map(str, clash))}.",
                                 parent=self)
            return
        records = [self._compute(it, n, cd) for it, n in zip(items, numbers)]
        total = sum((r.net_pay for r in records), ZERO)
        if len(records) == 1:
            what = f"Record check #{numbers[0]} to {items[0]['emp'].full_name} for {fmt_money(total)}"
        else:
            what = (f"Record {len(records)} check(s) totaling {fmt_money(total)}\n"
                    f"numbered {numbers[0]}-{numbers[-1]}")
        also = f"\n\nAlso printing again: {len(reprints)} check(s) already recorded." if reprints else ""
        if not messagebox.askyesno(
                "Record pay", f"{what}, dated {cd:%m/%d/%Y}?{also}\n\n"
                "The workbook will be saved and the checks PDF opened.", parent=self):
            return
        self.book.record_payroll(records)
        self.app.mark_dirty()
        if not self.app.save():
            messagebox.showwarning("Pay & Checks", "The checks were recorded but the workbook is NOT saved yet. "
                                   "Save it before closing.", parent=self)
        p = self.preview_period
        paid = {r.employee_id for r in records}
        waiting = {eid: it for eid, it in self.preview.items() if eid not in paid}
        self.on_period_change()
        self.app.refresh_all()
        # show who is left to pay, with the adjustments, advances and memos already typed for them
        self.preview, self.preview_period = waiting, p
        if not self.locked:   # the PIN's 20 minutes can run out while a question was open; unlocking calculates
            self.calculate(quiet=True)
        done = f"Recorded {len(records)} checks." + (f" Reprinted {len(reprints)}." if reprints else "")
        records = sorted(records + reprints, key=lambda r: r.check_number)
        self._print_checks(records, f"Checks {p[0]:%Y-%m-%d} to {p[1]:%Y-%m-%d} #{numbers[0]}-{numbers[-1]}.pdf",
                           done)

    def _start_position(self, count: int | None) -> int | None:
        """Ask which slot to start at, but only for the 3-per-page layouts."""
        if self.layout in THREE_UP_LAYOUTS:
            return self.app.ask_start_position(count)
        return 1

    def _print_checks(self, records: list[PayrollRecord], filename: str, done_msg: str) -> None:
        pos = self._start_position(len(records))
        if pos is None:
            self.app.status(done_msg + " Printing cancelled - use Reprint Checks to print them.")
            return
        if self.layout == "handwrite":
            filename = filename.replace("Checks", "Checks to Write", 1)
        out = self.app.output_path(filename)
        if out is None:
            return
        path = checks.render_checks(records, self.book, out, start_position=pos)
        self.app.status(f"{done_msg} PDF: {Path(path).name}")
        open_file(Path(path))

    def _selected_records(self) -> list[PayrollRecord]:
        p = self.selected_period()
        if p is None:
            return []
        recs = [r for r in self.book.records_for_period(*p) if not r.voided]
        sel = {int(i) for i in self.rtree.selection()}
        chosen = [r for r in recs if r.check_number in sel]
        return chosen or recs

    def reprint(self) -> None:
        if self.book is None:
            return
        recs = sorted(self._selected_records(), key=lambda r: r.check_number)
        if not recs:
            messagebox.showinfo("Reprint Checks", "No recorded (non-voided) checks for this period.", parent=self)
            return
        self._print_checks(recs, f"Checks reprint #{recs[0].check_number}-{recs[-1].check_number}.pdf",
                           f"Reprinted {len(recs)} check(s).")

    def print_register(self) -> None:
        p = self.selected_period()
        if self.book is None or p is None:
            return
        recs = sorted(self.book.records_for_period(*p), key=lambda r: r.check_number)
        if not recs:
            messagebox.showinfo("Print Register", "No checks recorded for this period yet.", parent=self)
            return
        out = self.app.output_path(f"Check Register {p[0]:%Y-%m-%d} to {p[1]:%Y-%m-%d}.pdf")
        if out is None:
            return
        path = checks.render_register(recs, self.book, out,
                                      title=f"Check Register  {p[0]:%m/%d/%Y} - {p[1]:%m/%d/%Y}")
        self.app.status(f"Register saved: {Path(path).name}")
        open_file(Path(path))

    def void_check(self) -> None:
        if self.book is None:
            return
        sel = self.rtree.selection()
        n = simpledialog.askinteger("Void Check", "Check number to void:", parent=self,
                                    initialvalue=int(sel[0]) if sel else None, minvalue=1)
        if n is None:
            return
        rec = next((r for r in self.book.payroll if r.check_number == n), None)
        if rec is None:
            messagebox.showerror("Void Check", f"Check #{n} was not found in this workbook.", parent=self)
            return
        if rec.voided:
            messagebox.showinfo("Void Check", f"Check #{n} is already voided.", parent=self)
            return
        if money.is_closed(self.book, rec.check_date):
            messagebox.showinfo("Void Check", money.closed_message(self.book), parent=self)
            return
        done = money.cleared_on(self.book, f"chk:{n}")
        if done:
            messagebox.showinfo("Void Check", f"Check #{n} cleared the bank (reconciled with the {done:%m/%d/%Y} "
                                "statement), so it can't be voided. Undo that reconcile on the Accounts tab first.",
                                parent=self)
            return
        if not messagebox.askyesno("Void Check", f"Void check #{n} to {rec.employee_name} for "
                                   f"{fmt_money(rec.net_pay)}?\n\nThe check stays in the log marked Voided.",
                                   parent=self):
            return
        self.book.void_check(n)
        self.app.mark_dirty()
        self.load_recorded()
        self.calculate(quiet=True)   # they're no longer "already paid": the check can be written again
        self.app.status(f"Check #{n} voided.{self.app.save_hint()}")

    def alignment_test(self) -> None:
        if self.book is None:
            return
        if self.layout == "handwrite":
            messagebox.showinfo("Alignment test", "No alignment test is needed when checks are written by hand.",
                                parent=self)
            return
        pos = self._start_position(None)
        if pos is None:
            return
        out = self.app.output_path("Check Alignment Test.pdf")
        if out is None:
            return
        path = checks.render_alignment_test(self.book, out, start_position=pos)
        self.app.status(f"Alignment test saved: {Path(path).name}")
        open_file(Path(path))
