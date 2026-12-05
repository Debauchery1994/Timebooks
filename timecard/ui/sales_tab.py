"""Sales tab (1.6): the shop's customer receipts (typed in, one receipt or a day's / month's total) and the sales
tax report for a month, quarter or year. See sales.py."""
from __future__ import annotations

import tkinter as tk
from datetime import date
from decimal import Decimal
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from ..calc import ZERO
from .. import calc, money, receipt_watch, sales
from ..models import Sale
from .common import MONTH_NAMES, ModalDialog, fmt_money, open_file, parse_date, parse_money, style_tree
from .pin import PinLockable

if TYPE_CHECKING:
    from .app import App


class SaleDialog(ModalDialog):
    """Add or change one customer receipt. result = the Sale (built in apply).

    from_receipt: opened by the receipt pop-up (a receipt was just printed): titled "Save this sale?", with Save /
    Skip, and kept above the browser it was printed from. private: the Sales tab is locked by the PIN, so the dialog
    can add this sale but shows nothing about the others (no customer list, and no "already recorded" question,
    which would tell whether a receipt number is in the locked tab)."""

    def __init__(self, master, book, sale: Sale, from_receipt: bool = False, private: bool = False):
        self.book, self.sale = book, sale
        self.from_receipt, self.private = from_receipt, private
        super().__init__(master, "Save this sale?" if from_receipt else "Sale")
        if from_receipt:
            self.attributes("-topmost", True)
            self.lift()
            self.focus_force()
            (self.initial_focus or self).focus_set()

    def buttons(self, frame) -> None:
        if not self.from_receipt:
            return super().buttons(frame)
        ttk.Button(frame, text="Skip", command=self.cancel).pack(side="right")
        ttk.Button(frame, text="Save", style="Accent.TButton", command=self.ok).pack(side="right", padx=(0, 8))

    def body(self, f):
        s = self.sale
        self.w: dict = {}
        r = 0

        def row(label, widget, hint=""):
            nonlocal r
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2, padx=(0, 10))
            widget.grid(row=r, column=1, sticky="w", pady=2)
            if hint:
                ttk.Label(f, text=hint, style="Muted.TLabel").grid(row=r, column=2, sticky="w", padx=(8, 0))
            r += 1
            return widget

        self.w["date"] = row("Date", ttk.Entry(f, width=14))
        self.w["date"].insert(0, s.sale_date.isoformat())
        self.w["number"] = row("Receipt / invoice #", ttk.Entry(f, width=14))
        self.w["number"].insert(0, s.number)
        self.w["customer"] = row("Customer", ttk.Combobox(
            f, values=[] if self.private else sales.customers(self.book), width=34))
        self.w["customer"].set(s.customer)
        new = not (s.amount or s.sales_tax)
        self.v_total = tk.StringVar()
        self.vars = {}
        for key, label, val, hint in (("amount", "Sale before tax", s.amount, ""),
                                      ("taxable", "Taxed part", s.taxable, "blank = all of it when there's tax"),
                                      ("tax", "Sales tax", s.sales_tax, "")):
            self.vars[key] = tk.StringVar(value="" if new else f"{val:.2f}")
            self.vars[key].trace_add("write", lambda *_: self._show_total())   # typed or pasted
            self.w[key] = row(label, ttk.Entry(f, width=14, textvariable=self.vars[key]), hint)
        ttk.Label(f, textvariable=self.v_total, style="Muted.TLabel").grid(row=r, column=1, columnspan=2, sticky="w")
        r += 1
        self.w["paid"] = row("Paid by", ttk.Combobox(f, values=list(sales.PAID_BY), state="readonly", width=12))
        self.w["paid"].set(s.paid_by if s.paid_by in sales.PAID_BY else "Card")
        self.w["memo"] = row("Note", ttk.Entry(f, width=36))
        self.w["memo"].insert(0, s.memo)
        hint = ("A receipt was just printed. Copy its figures here and Save, or Skip if it isn't a sale (a copy, "
                "a quote). Put the vehicle in the note if you like." if self.from_receipt else
                "Copy the figures from the customer's receipt. For a day's or month's total, put it in the note "
                "(e.g. \"March total\").")
        ttk.Label(f, text=hint, style="Muted.TLabel", wraplength=420).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self._show_total()
        return self.w["number"] if new else self.w["amount"]

    def _values(self) -> tuple[Decimal, Decimal | None, Decimal]:
        amount = parse_money(self.w["amount"].get() or "0")
        txt = self.w["taxable"].get().strip()
        taxable = parse_money(txt) if txt else None
        return amount, taxable, parse_money(self.w["tax"].get() or "0")

    def _show_total(self) -> None:
        try:
            amount, taxable, tax = self._values()
        except ValueError:
            self.v_total.set("")
            return
        taxed = sales.taxable_or_default(amount, tax, taxable)
        rate = f"  (tax = {tax * 100 / taxed:.2f}% of the taxed part)" if taxed > 0 and tax > 0 else ""
        self.v_total.set(f"Customer paid {fmt_money(amount + tax)}{rate}")

    def apply(self) -> bool:
        try:
            d = parse_date(self.w["date"].get())
            amount, taxable, tax = self._values()
        except ValueError as exc:
            messagebox.showwarning("Sale", str(exc), parent=self)
            return False
        taxable = sales.taxable_or_default(amount, tax, taxable)
        number = self.w["number"].get().strip()
        problems = [m for bad, m in ((min(amount, taxable, tax) < 0, "Amounts can't be negative."),
                                     (taxable > amount, "The taxed part can't be more than the sale."),
                                     (not amount and not tax, "Enter the sale amount."),
                                     (d.year != self.book.company.year,
                                      f"This workbook is for {self.book.company.year}; the date is in {d.year}."))
                    if bad]
        if problems:
            messagebox.showwarning("Sale", "\n".join(problems), parent=self)
            return False
        if money.is_closed(self.book, d) or (self.sale.amount or self.sale.sales_tax) and money.is_closed(
                self.book, self.sale.sale_date):
            messagebox.showwarning("Sale", money.closed_message(self.book), parent=self)
            return False
        # with Sales locked, even "this number is already recorded" would tell what's in the locked tab: save
        # without asking (the owner sees both on the Sales tab and can delete one)
        twin = None if self.private else sales.same_number(self.book.sales, number, but=self.sale.sale_id)
        if twin is not None and not messagebox.askyesno(
                "Sale", f"Receipt #{number} is already recorded ({twin.sale_date:%m/%d/%Y}, {twin.customer}, "
                f"{fmt_money(twin.total)}). Record it again anyway?", parent=self):
            return False
        self.result = Sale(self.sale.sale_id, d, number, self.w["customer"].get().strip(), calc.money(amount),
                           calc.money(taxable), calc.money(tax), self.w["paid"].get() or "Card",
                           self.w["memo"].get().strip(), self.sale.source)
        return True


class TaxReportDialog(ModalDialog):
    """Pick the filing period (a month, quarter or the year) for the sales tax report. result = (kind, n)."""

    def __init__(self, master, year: int):
        self.year = year
        super().__init__(master, "Sales Tax Report")

    def body(self, f):
        today = date.today()
        month = today.month if today.year == self.year else 12
        ttk.Label(f, text=f"Sales tax for {self.year}, by how often you file:").grid(row=0, column=0, columnspan=3,
                                                                                    sticky="w", pady=(0, 8))
        self.v_kind = tk.StringVar(value="Month")
        self.cb = {}
        choices = {"Month": list(MONTH_NAMES), "Quarter": ["Q1 (Jan-Mar)", "Q2 (Apr-Jun)", "Q3 (Jul-Sep)",
                                                           "Q4 (Oct-Dec)"], "Year": [str(self.year)]}
        start = {"Month": month - 1, "Quarter": (month - 1) // 3, "Year": 0}
        for i, kind in enumerate(sales.PERIODS, start=1):
            ttk.Radiobutton(f, text=kind, value=kind, variable=self.v_kind, command=self._enable).grid(
                row=i, column=0, sticky="w", pady=2)
            cb = ttk.Combobox(f, values=choices[kind], state="readonly", width=16)
            cb.current(start[kind])
            cb.grid(row=i, column=1, sticky="w", padx=(8, 0), pady=2)
            self.cb[kind] = cb
        ttk.Label(f, text="The report is saved as a PDF next to the workbook.", style="Muted.TLabel").grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self._enable()
        return self.cb["Month"]

    def _enable(self) -> None:
        for kind, cb in self.cb.items():
            cb.configure(state="readonly" if kind == self.v_kind.get() else "disabled")

    def apply(self) -> bool:
        kind = self.v_kind.get()
        self.result = (kind, self.cb[kind].current() + 1)
        return True


class ReceiptPopupDialog(ModalDialog):
    """On / off and the printer for the receipt pop-up (this PC's settings). result = (on, printer)."""

    def __init__(self, master, on: bool, printer: str):
        self.on, self.printer = on, printer
        super().__init__(master, "Receipt Pop-up")

    def body(self, f):
        self.v_on = tk.BooleanVar(value=self.on)
        ttk.Checkbutton(f, text="Ask \"Save this sale?\" when a receipt is printed", variable=self.v_on).grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="Receipt printer").grid(row=1, column=0, sticky="w", pady=(10, 2), padx=(0, 10))
        names = receipt_watch.printers()
        self.cb = ttk.Combobox(f, values=names, width=40)
        self.cb.set(self.printer or next((n for n in names if "receipt" in n.lower()), ""))
        self.cb.grid(row=1, column=1, sticky="w", pady=(10, 2))
        ttk.Label(f, text="Only jobs on this printer bring up the pop-up, so use the printer (or the printer "
                  "setting) that prints receipts, not the one for checks. TimeBooks must be open with this year's "
                  "workbook. It's a setting for this PC.", style="Muted.TLabel", wraplength=440).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        return self.cb

    def apply(self) -> bool:
        printer = self.cb.get().strip()
        if self.v_on.get() and not printer:
            messagebox.showwarning("Receipt Pop-up", "Pick the receipt printer.", parent=self)
            return False
        self.result = (bool(self.v_on.get()), printer)
        return True


class SalesTab(PinLockable, ttk.Frame):
    pin_key = "sales"
    pin_what = "Sales"
    pin_purpose = "see or change sales and the sales tax report"

    COLS = (("date", "Date", 85, "w"), ("num", "Receipt #", 80, "w"), ("customer", "Customer", 200, "w"),
            ("amount", "Sale", 95, "e"), ("taxable", "Taxed", 95, "e"), ("tax", "Sales tax", 85, "e"),
            ("total", "Total", 95, "e"), ("paid", "Paid by", 65, "w"), ("memo", "Note", 200, "w"))

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Button(bar, text="New Sale…", style="Accent.TButton", command=self.add).pack(side="left")
        ttk.Button(bar, text="Edit…", command=self.edit).pack(side="left", padx=6)
        ttk.Button(bar, text="Delete", command=self.delete).pack(side="left")
        ttk.Label(bar, text="Month").pack(side="left", padx=(18, 4))
        self.cb_month = ttk.Combobox(bar, values=["All months"] + list(MONTH_NAMES), state="readonly", width=12)
        self.cb_month.current(0)
        self.cb_month.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.cb_month.pack(side="left")
        ttk.Label(bar, text="Customer / receipt #").pack(side="left", padx=(12, 4))
        self.v_find = tk.StringVar()
        ttk.Entry(bar, textvariable=self.v_find, width=20).pack(side="left")
        self.v_find.trace_add("write", lambda *_: self.refresh())
        ttk.Button(bar, text="Sales Tax Report…", command=self.tax_report).pack(side="right")
        if receipt_watch.available():
            ttk.Button(bar, text="Receipt Pop-up…", command=self.receipt_settings).pack(side="right", padx=(0, 6))
        self.tree = ttk.Treeview(self, columns=[c[0] for c in self.COLS], show="headings", selectmode="browse")
        for c, h, w, a in self.COLS:
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor=a, stretch=(c in ("customer", "memo")))
        style_tree(self.tree)
        self.tree.pack(fill="both", expand=True, pady=(8, 0))
        self.tree.bind("<Double-1>", lambda e: self.edit())
        ttk.Label(self, text="Customer receipts from your billing software. Sales tax collected is owed to the state; "
                  f"record what you pay the state as an expense in the \"{sales.TAX_CATEGORY}\" category, and the "
                  "report sets it against what you collected. Sales here don't change account balances: record the "
                  "bank deposit under Accounts > Money In / Out.", style="Muted.TLabel",
                  wraplength=900).pack(anchor="w", pady=(6, 0))

    @property
    def book(self):
        return self.app.book

    def on_pin_unlock(self, quiet: bool) -> None:
        self.refresh()
        super().on_pin_unlock(quiet)

    def shown(self) -> list[Sale]:
        m = self.cb_month.current()
        q = self.v_find.get().strip().lower()
        return [s for s in self.book.sales if (not m or s.sale_date.month == m)
                and (not q or q in f"{s.customer} {s.number} {s.memo}".lower())]

    def refresh(self) -> None:
        if self.book is None or self.locked:
            return
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        items = sorted(self.shown(), key=lambda s: (s.sale_date, s.sale_id), reverse=True)
        tot = {k: ZERO for k in ("amount", "taxable", "tax", "total")}
        for s in items:
            for k, v in (("amount", s.amount), ("taxable", s.taxable), ("tax", s.sales_tax), ("total", s.total)):
                tot[k] += v
            self.tree.insert("", "end", iid=s.sale_id, values=(
                f"{s.sale_date:%m/%d/%Y}", s.number, s.customer, fmt_money(s.amount), fmt_money(s.taxable),
                fmt_money(s.sales_tax), fmt_money(s.total), s.paid_by, s.memo))
        self.tree.insert("", "end", iid="__total__", tags=("total",), values=(
            f"{len(items)} shown", "", "", fmt_money(tot["amount"]), fmt_money(tot["taxable"]),
            fmt_money(tot["tax"]), fmt_money(tot["total"]), "", ""))
        for iid in keep:
            if self.tree.exists(iid):
                self.tree.selection_set(iid)

    def _selected(self) -> Sale | None:
        sel = [i for i in self.tree.selection() if i != "__total__"]
        return next((s for s in self.book.sales if sel and s.sale_id == sel[0]), None)

    def add(self) -> None:
        if self.book is None or self.locked:
            return
        d = sales.default_sale_date(self.book.company.year)
        r = SaleDialog(self, self.book, Sale(sales.next_sale_id(self.book.sales), d)).show()
        if r is not None:
            self.book.sales.append(r)
            sales.ensure_tax_category(self.book)
            self._changed(f"Added sale {r.number or r.sale_id} ({fmt_money(r.total)}).")

    def receipt_settings(self) -> None:
        if self.locked:
            return
        st = self.app.settings.data
        r = ReceiptPopupDialog(self, bool(st.get("receipt_popup")), st.get("receipt_printer") or "").show()
        if r is None:
            return
        st["receipt_popup"], st["receipt_printer"] = r
        self.app.settings.save()
        self.app.start_receipt_watch()
        self.app.status(f"Receipt pop-up on: printing to {r[1]} asks \"Save this sale?\"." if r[0]
                        else "Receipt pop-up off.")

    def receipt_printed(self) -> None:
        """A receipt was printed: ask whether to save it as a sale (today's date). It's add-only, so it works when
        the tab is locked too, without showing anything about other sales.

        Only when today is in the open workbook's year. Unlike New Sale it never falls back to Dec 31: a receipt
        printed today is today's sale, so with last year's workbook still open in January, or next year's opened
        early in December, it says which workbook to open instead of saving it under the wrong year."""
        book = self.book
        if book is None or not book.company.use_sales:
            return
        today = date.today()
        top = self.app
        if top.state() == "iconic":
            top.deiconify()
        if today.year != book.company.year:   # say so out loud: never only a status line
            top.lift()
            top.focus_force()
            messagebox.showwarning(
                "Save this sale?", f"A receipt was just printed, but the open workbook is for {book.company.year}, "
                f"so it can't be saved as a sale.\n\nOpen the {today.year} workbook (File > Open or New Year "
                "Workbook) and add it on the Sales tab with New Sale.", parent=top)
            return
        r = SaleDialog(top, book, Sale(sales.next_sale_id(book.sales), today), from_receipt=True,
                       private=self.locked).show()
        if r is None or self.book is not book:   # skipped, or the workbook was closed meanwhile
            return
        book.sales.append(r)
        sales.ensure_tax_category(book)
        self._changed(f"Saved the printed receipt as sale {r.number or r.sale_id} ({fmt_money(r.total)}).")

    def edit(self) -> None:
        s = self._selected() if self.book is not None and not self.locked else None
        if s is None:
            return
        r = SaleDialog(self, self.book, s).show()
        if r is not None:
            self.book.sales[self.book.sales.index(s)] = r
            self._changed(f"Saved sale {r.number or r.sale_id}.")

    def delete(self) -> None:
        s = self._selected() if self.book is not None and not self.locked else None
        if s is None:
            return
        if money.is_closed(self.book, s.sale_date):
            messagebox.showinfo("Sale", money.closed_message(self.book), parent=self)
            return
        if not messagebox.askyesno("Sale", f"Delete sale {s.number or s.sale_id} for {s.customer or 'no customer'} "
                                   f"({fmt_money(s.total)})?", parent=self):
            return
        self.book.sales.remove(s)
        self._changed("Deleted.")

    def tax_report(self) -> None:
        if self.book is None or self.locked:
            return
        pick = TaxReportDialog(self, self.book.company.year).show()
        if pick is None:
            return
        kind, n = pick
        out = self.app.output_path(f"Sales Tax {sales.period_name(self.book.company.year, kind, n)}.pdf")
        if out is None:
            return
        open_file(sales.render_tax_report(self.book, out, kind, n))
        self.app.status(f"Sales tax report saved: {out.name}")

    def _changed(self, msg: str) -> None:
        self.app.mark_dirty()
        self.refresh()
        self.app.status(msg + self.app.save_hint())
