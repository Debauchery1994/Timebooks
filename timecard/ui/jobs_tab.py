"""Repair Orders tab (1.6): each job (customer, vehicle, labor, parts, sales tax, how they paid) with each
mechanic's book hours, which pay flat-rate mechanics. Shows what each job brought in and cost. See repairs.py."""
from __future__ import annotations

import tkinter as tk
from datetime import date
from decimal import Decimal
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from ..calc import ZERO
from .. import calc, money, repairs
from ..models import RepairOrder
from .common import MONTH_NAMES, FlowFrame, ModalDialog, fmt_money, parse_date, parse_money, style_tree
from .pin import PinLockable

if TYPE_CHECKING:
    from .app import App


class RepairOrderDialog(ModalDialog):
    """Add or change one repair order. result = the RepairOrder (built in apply)."""

    LINES = 5

    def __init__(self, master, book, ro: RepairOrder):
        self.book, self.ro = book, ro
        super().__init__(master, "Repair Order")

    def body(self, f):
        ro = self.ro
        self.w: dict = {}
        r = 0

        def row(label, widget):
            nonlocal r
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2, padx=(0, 10))
            widget.grid(row=r, column=1, columnspan=3, sticky="w", pady=2)
            r += 1
            return widget

        self.w["date"] = row("Date", ttk.Entry(f, width=14))
        self.w["date"].insert(0, ro.ro_date.isoformat())
        self.w["number"] = row("RO / invoice #", ttk.Entry(f, width=14))
        self.w["number"].insert(0, ro.ro_number)
        self.w["customer"] = row("Customer", ttk.Combobox(f, values=repairs.customers(self.book), width=34))
        self.w["customer"].set(ro.customer)
        self.w["vehicle"] = row("Vehicle", ttk.Entry(f, width=36))
        self.w["vehicle"].insert(0, ro.vehicle)
        for key, label, val in (("labor", "Labor", ro.labor), ("parts", "Parts", ro.parts)):
            self.w[key] = row(label, ttk.Entry(f, width=14))
            self.w[key].insert(0, f"{val:.2f}" if val else "")
        tax = ttk.Frame(f)
        self.w["rate"] = ttk.Entry(tax, width=7)
        self.w["rate"].insert(0, f"{ro.tax_rate:g}" if ro.tax_rate else "")
        self.w["rate"].pack(side="left")
        ttk.Label(tax, text="%  on").pack(side="left", padx=(2, 6))
        self.tax_parts, self.tax_labor = tk.BooleanVar(value=ro.tax_parts), tk.BooleanVar(value=ro.tax_labor)
        for text, var in (("Parts", self.tax_parts), ("Labor", self.tax_labor)):
            ttk.Checkbutton(tax, text=text, variable=var, command=self._show_tax).pack(side="left", padx=(0, 6))
        self.v_tax = tk.StringVar()
        ttk.Label(tax, textvariable=self.v_tax, style="Bold.TLabel").pack(side="left", padx=(6, 0))
        row("Sales tax", tax)
        ttk.Label(f, text="Leave the % blank if this sale isn't taxed. New sales start with the Company Settings "
                  "rate.", style="Muted.TLabel").grid(row=r, column=1, columnspan=3, sticky="w")
        r += 1
        for key in ("labor", "parts", "rate"):
            self.w[key].bind("<KeyRelease>", lambda e: self._show_tax())
        self._show_tax()
        self.w["paid"] = row("Paid by", ttk.Combobox(f, values=list(repairs.PAID_BY), state="readonly", width=12))
        self.w["paid"].set(ro.paid_by if ro.paid_by in repairs.PAID_BY else "Card")
        self.w["memo"] = row("Note", ttk.Entry(f, width=36))
        self.w["memo"].insert(0, ro.memo)
        ttk.Label(f, text="Mechanics and book hours (flat-rate mechanics are paid these hours)",
                  style="Bold.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(10, 2))
        r += 1
        people = sorted((e for e in self.book.employees.values()
                         if (e.active and not calc.is_owner(e)) or any(e.employee_id == eid for eid, _h in ro.lines)),
                        key=lambda e: e.display_name.lower())
        self.people = [("", "")] + [(e.employee_id, e.display_name + ("  (flat rate)" if calc.is_flat_rate(e) else ""))
                                    for e in people]
        self.lines = []
        for i in range(self.LINES):
            cb = ttk.Combobox(f, values=[n for _i, n in self.people], state="readonly", width=30)
            e = ttk.Entry(f, width=8)
            cb.grid(row=r, column=1, sticky="w", pady=1)
            e.grid(row=r, column=2, sticky="w", padx=(8, 0), pady=1)
            if i < len(ro.lines):
                eid, hrs = ro.lines[i]
                cb.current(next((k for k, (pid, _n) in enumerate(self.people) if pid == eid), 0))
                e.insert(0, f"{hrs:.2f}")
            self.lines.append((cb, e))
            r += 1
        ttk.Label(f, text="hours", style="Muted.TLabel").grid(row=r - self.LINES, column=3, sticky="w", padx=(4, 0))
        return self.w["number"] if not ro.ro_number else self.w["labor"]

    def _money(self, key: str) -> Decimal:
        try:
            return parse_money(self.w[key].get() or "0")
        except ValueError:
            return ZERO

    def _rate(self) -> Decimal:
        txt = self.w["rate"].get().strip().rstrip("%").strip()
        return Decimal(txt) if txt else ZERO

    def _show_tax(self) -> None:
        try:
            rate = self._rate()
        except ArithmeticError:
            self.v_tax.set("= ?")
            return
        self.v_tax.set("= " + fmt_money(repairs.tax_on(rate, self._money("labor"), self._money("parts"),
                                                        self.tax_parts.get(), self.tax_labor.get())))

    def apply(self) -> bool:
        try:
            d = parse_date(self.w["date"].get())
            labor, parts = (parse_money(self.w[k].get() or "0") for k in ("labor", "parts"))
        except ValueError as exc:
            messagebox.showwarning("Repair Order", str(exc), parent=self)
            return False
        try:
            rate = self._rate()
        except ArithmeticError:
            rate = Decimal("-1")
        if not rate.is_finite() or not ZERO <= rate <= 20:
            messagebox.showwarning("Repair Order", "Enter the sales tax as a percent from 0 to 20 (e.g. 7 or 6.25), "
                                   "or leave it blank.", parent=self)
            return False
        on_parts, on_labor = self.tax_parts.get(), self.tax_labor.get()
        tax = repairs.tax_on(rate, labor, parts, on_parts, on_labor)
        lines = []
        for cb, e in self.lines:
            pid = self.people[cb.current()][0] if cb.current() > 0 else ""
            txt = e.get().strip()
            if not pid and not txt:
                continue
            try:
                hrs = calc.parse_hours(txt) if txt else None
            except ValueError:
                hrs = None
            if not pid or hrs is None or hrs <= 0:
                messagebox.showwarning("Repair Order", "Each mechanic line needs a person and their book hours "
                                       "(e.g. 2.5).", parent=self)
                return False
            lines.append((pid, hrs))
        problems = [m for bad, m in ((min(labor, parts, tax) < 0, "Amounts can't be negative."),
                                     (not self.w["customer"].get().strip() and not self.w["number"].get().strip(),
                                      "Enter the customer or the RO number.")) if bad]
        if problems:
            messagebox.showwarning("Repair Order", "\n".join(problems), parent=self)
            return False
        if money.is_closed(self.book, d) or (self.ro.customer or self.ro.labor) and money.is_closed(self.book,
                                                                                                    self.ro.ro_date):
            messagebox.showwarning("Repair Order", money.closed_message(self.book), parent=self)
            return False
        self.result = RepairOrder(self.ro.ro_id, d, self.w["number"].get().strip(), self.w["customer"].get().strip(),
                                  self.w["vehicle"].get().strip(), calc.money(labor), calc.money(parts),
                                  tax, self.w["paid"].get() or "Card", self.w["memo"].get().strip(),
                                  lines, rate, on_parts, on_labor)
        return True


class JobsTab(PinLockable, ttk.Frame):
    pin_key = "jobs"
    pin_what = "Repair orders"
    pin_purpose = "see or change repair orders and job costs"

    COLS = (("date", "Date", 85, "w"), ("num", "RO #", 70, "w"), ("customer", "Customer", 170, "w"),
            ("vehicle", "Vehicle", 150, "w"), ("labor", "Labor", 90, "e"), ("parts", "Parts", 90, "e"),
            ("tax", "Tax", 75, "e"), ("total", "Total", 95, "e"), ("hours", "Book hrs", 70, "e"),
            ("paid", "Paid by", 65, "w"), ("profit", "Job profit", 95, "e"))

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        bar = FlowFrame(self, gap=12)   # wraps at large text instead of cutting buttons off
        bar.pack(fill="x")
        g = bar.group()
        ttk.Button(g, text="New Repair Order…", style="Accent.TButton", command=self.add).pack(side="left")
        ttk.Button(g, text="Edit…", command=self.edit).pack(side="left", padx=6)
        ttk.Button(g, text="Delete", command=self.delete).pack(side="left")
        g = bar.group()
        ttk.Label(g, text="Month").pack(side="left", padx=(6, 4))
        self.cb_month = ttk.Combobox(g, values=["All months"] + list(MONTH_NAMES), state="readonly", width=12)
        self.cb_month.current(0)
        self.cb_month.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.cb_month.pack(side="left")
        g = bar.group()
        ttk.Label(g, text="Customer / vehicle").pack(side="left", padx=(0, 4))
        self.v_find = tk.StringVar()
        ttk.Entry(g, textvariable=self.v_find, width=20).pack(side="left")
        self.v_find.trace_add("write", lambda *_: self.refresh())
        self.tree = ttk.Treeview(self, columns=[c[0] for c in self.COLS], show="headings", selectmode="browse")
        for c, h, w, a in self.COLS:
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor=a, stretch=(c in ("customer", "vehicle")))
        style_tree(self.tree)
        self.tree.pack(fill="both", expand=True, pady=(8, 0))
        self.tree.bind("<Double-1>", lambda e: self.edit())
        self.v_hours = tk.StringVar()
        ttk.Label(self, textvariable=self.v_hours, style="Muted.TLabel", wraplength=900).pack(anchor="w", pady=(6, 0))
        ttk.Label(self, text="Sales here don't change account balances: record the bank deposit under Accounts > "
                  "Money In / Out. Job profit = labor + parts - parts bought for the job (expenses tagged with "
                  "it) - flat-rate pay for its book hours.", style="Muted.TLabel", wraplength=900).pack(anchor="w")

    @property
    def book(self):
        return self.app.book

    def pin_required(self, company) -> bool:
        """Locked when Repair Orders is, and also when Pay & Checks is: job profit takes off flat-rate pay, so with
        the book hours next to it a pay rate could be worked out."""
        return any(getattr(company, f"lock_{k}", False) for k in ("jobs", "payroll"))

    def on_pin_unlock(self, quiet: bool) -> None:
        self.refresh()
        super().on_pin_unlock(quiet)

    def shown(self) -> list[RepairOrder]:
        m = self.cb_month.current()
        q = self.v_find.get().strip().lower()
        return [ro for ro in self.book.repair_orders if (not m or ro.ro_date.month == m)
                and (not q or q in f"{ro.customer} {ro.vehicle} {ro.ro_number}".lower())]

    def refresh(self) -> None:
        if self.book is None or self.locked:
            return
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        items = sorted(self.shown(), key=lambda ro: (ro.ro_date, ro.ro_id), reverse=True)
        tot = {k: ZERO for k in ("labor", "parts", "tax", "total", "hours", "profit")}
        by_person: dict[str, Decimal] = {}
        for ro in items:
            hrs = sum((h for _e, h in ro.lines), ZERO)
            jc = repairs.job_cost(self.book, ro)
            for eid, h in ro.lines:
                by_person[eid] = by_person.get(eid, ZERO) + h
            for k, v in (("labor", ro.labor), ("parts", ro.parts), ("tax", ro.sales_tax), ("total", ro.total),
                         ("hours", hrs), ("profit", jc.profit)):
                tot[k] += v
            self.tree.insert("", "end", iid=ro.ro_id, values=(
                f"{ro.ro_date:%m/%d/%Y}", ro.ro_number, ro.customer, ro.vehicle, fmt_money(ro.labor),
                fmt_money(ro.parts), fmt_money(ro.sales_tax), fmt_money(ro.total), f"{hrs:.2f}", ro.paid_by,
                fmt_money(jc.profit) if jc.profit >= 0 else f"-{fmt_money(-jc.profit)}"))
        self.tree.insert("", "end", iid="__total__", tags=("total",), values=(
            f"{len(items)} shown", "", "", "", fmt_money(tot["labor"]), fmt_money(tot["parts"]),
            fmt_money(tot["tax"]), fmt_money(tot["total"]), f"{tot['hours']:.2f}", "",
            fmt_money(tot["profit"]) if tot["profit"] >= 0 else f"-{fmt_money(-tot['profit'])}"))
        names = {e.employee_id: e.display_name for e in self.book.employees.values()}
        self.v_hours.set("Book hours (shown): " + (", ".join(f"{names.get(eid, eid)} {h:.2f}" for eid, h in
                                                             sorted(by_person.items(), key=lambda kv: -kv[1]))
                                                   or "none"))
        for iid in keep:
            if self.tree.exists(iid):
                self.tree.selection_set(iid)

    def _selected(self) -> RepairOrder | None:
        sel = [i for i in self.tree.selection() if i != "__total__"]
        return next((ro for ro in self.book.repair_orders if sel and ro.ro_id == sel[0]), None)

    def _paid_warning(self, before: RepairOrder | None, after: RepairOrder | None) -> str:
        """Mechanics already paid (a recorded check) for a pay period whose book hours this change alters: hours
        added, removed or changed, or the repair order's date moved into or out of the period."""
        def hours_in(ro: RepairOrder | None, r) -> Decimal:   # the person's book hours on `ro` that check `r` covers
            if ro is None or not r.period_start <= ro.ro_date <= r.period_end:
                return ZERO
            return sum((h for eid, h in ro.lines if eid == r.employee_id), ZERO)

        paid = [f"{r.employee_name} (check #{r.check_number}, {r.period_start:%m/%d}-{r.period_end:%m/%d})"
                for r in self.book.payroll if not r.voided and hours_in(before, r) != hours_in(after, r)]
        return ", ".join(dict.fromkeys(paid))

    def _save(self, before: RepairOrder | None, after: RepairOrder | None) -> bool:
        warn = self._paid_warning(before, after)
        if warn and not messagebox.askyesno("Repair Order", f"Already paid for that period: {warn}. Changing "
                                            "book hours or the date here won't change a check that's been written (an "
                                            "adjustment on the next check can). Save anyway?", parent=self):
            return False
        return True

    def add(self) -> None:
        if self.book is None or self.locked:
            return
        rate, on_parts, on_labor = repairs.default_tax(self.book.company)
        ro = RepairOrder(repairs.next_ro_id(self.book.repair_orders), date.today(), tax_rate=rate, tax_parts=on_parts,
                         tax_labor=on_labor)
        r = RepairOrderDialog(self, self.book, ro).show()
        if r is not None and self._save(None, r):
            self.book.repair_orders.append(r)
            self._changed(f"Added repair order {r.ro_number or r.ro_id} for {r.customer}.")

    def edit(self) -> None:
        ro = self._selected() if self.book is not None and not self.locked else None
        if ro is None:
            return
        r = RepairOrderDialog(self, self.book, ro).show()
        if r is not None and self._save(ro, r):
            self.book.repair_orders[self.book.repair_orders.index(ro)] = r
            self._changed(f"Saved repair order {r.ro_number or r.ro_id}.")

    def delete(self) -> None:
        ro = self._selected() if self.book is not None and not self.locked else None
        if ro is None:
            return
        if money.is_closed(self.book, ro.ro_date):
            messagebox.showinfo("Repair Order", money.closed_message(self.book), parent=self)
            return
        if not messagebox.askyesno("Repair Order", f"Delete repair order {ro.ro_number or ro.ro_id} for "
                                   f"{ro.customer} ({fmt_money(ro.total)})?", parent=self):
            return
        if not self._save(ro, None):
            return
        self.book.repair_orders.remove(ro)
        for e in self.book.expenses:   # parts bought for it are no longer tagged to a job that's gone
            if e.ro_id == ro.ro_id:
                e.ro_id = ""
        self._changed("Deleted.")

    def _changed(self, msg: str) -> None:
        self.app.mark_dirty()
        self.refresh()
        self.app.status(msg + self.app.save_hint())
