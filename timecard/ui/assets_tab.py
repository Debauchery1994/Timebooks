"""Assets tab (1.9): the equipment and assets list. Each one's purchase record, the depreciation taken on tax
returns, what it's worth now, and when it was sold or gone. It can be filled in from the expense that bought it.
See assets.py."""
from __future__ import annotations

import dataclasses
import tkinter as tk
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING

from .. import assets, expenses, money, reports, sales
from ..calc import ZERO
from ..models import Asset, Expense
from .common import (
    FlowFrame, ModalDialog, ScrollFrame, _appearance, fmt_money, open_file, parse_date, parse_money, scaled,
    scroll_page, style_tree,
)
from .pin import PinLockable

if TYPE_CHECKING:
    from .app import App


def _date_text(d: date | None) -> str:
    return f"{d:%m/%d/%Y}" if d else ""


class AssetDialog(ModalDialog):
    """Add or change one asset. result = the Asset (built in apply); receipt_source = a receipt picked to attach
    (the tab files it once OK is pressed and the workbook has a folder)."""

    def __init__(self, master, book, asset: Asset, title: str = "Asset"):
        self.book, self.a = book, asset
        self.receipt_source = ""
        super().__init__(master, title)

    def body(self, outer):
        a = self.a
        self.w: dict = {}
        # Two columns normally; one at large text (like Company Settings), in a frame that scrolls when it's taller
        # than the screen, so OK and every field can be reached.
        single = _appearance["scale"] >= 150
        sf = ScrollFrame(outer, fit_width=True)
        sf.pack(fill="both", expand=True)
        f = sf.inner
        rows = {0: 0, 2: 0}   # next free row in the left (0) and right (2) column pair

        def place(col: int) -> tuple[int, int]:
            """(grid column, row) for the next line of column pair `col`: in one column, everything goes on."""
            if single:
                return 0, max(rows.values())
            return col, rows[col]

        def taken(col: int, r: int) -> None:
            rows[0 if single else col] = r + 1
            if single:
                rows[2] = r + 1

        def row(col: int, label: str, widget, hint: str = ""):
            col, r = place(col)
            ttk.Label(f, text=label).grid(row=r, column=col, sticky="w", pady=2, padx=(0 if col == 0 else 24, 10))
            widget.grid(row=r, column=col + 1, sticky="w", pady=2)
            if hint:
                r += 1
                ttk.Label(f, text=hint, style="Muted.TLabel", wraplength=scaled(300)).grid(
                    row=r, column=col + 1, sticky="w")
            taken(col, r)
            return widget

        def entry(col: int, key: str, label: str, text: str, width: int = 14, hint: str = ""):
            self.w[key] = row(col, label, ttk.Entry(f, width=width), hint)
            self.w[key].insert(0, text)

        def head(col: int, text: str):
            col, r = place(col)
            ttk.Label(f, text=text, style="Bold.TLabel").grid(row=r, column=col, columnspan=2, sticky="w",
                                                              pady=(0 if not r else 8, 2),
                                                              padx=(0 if col == 0 else 24, 0))
            taken(col, r)

        money_text = lambda x: f"{x:.2f}" if x else ""
        head(0, "Purchase record")
        entry(0, "name", "What it is", a.name, 30)
        self.w["kind"] = row(0, "Kind", ttk.Combobox(f, values=list(assets.KINDS), state="readonly", width=24))
        self.w["kind"].set(a.kind if a.kind in assets.KINDS else "Other")
        entry(0, "bought", "Bought", _date_text(a.bought))
        entry(0, "in_service", "First used", _date_text(a.in_service), hint="Blank = the day it was bought.")
        entry(0, "cost", "Cost", money_text(a.cost), hint="Price, sales tax, delivery and setup.")
        entry(0, "vendor", "Bought from", a.vendor, 30)
        entry(0, "serial", "Serial # / VIN", a.serial, 30)
        entry(0, "location", "Where it's kept", a.location, 30)
        entry(0, "pct", "Business use %", f"{a.business_pct.normalize():f}", 8)
        rf = ttk.Frame(f)
        self.v_receipt = ttk.Label(rf, text=Path(a.receipt_file).name if a.receipt_file else "None",
                                   style="Muted.TLabel")
        self.v_receipt.pack(side="left")
        ttk.Button(rf, text="Attach…", command=self._choose_receipt).pack(side="left", padx=(8, 0))
        row(0, "Receipt", rf)
        paid = next((e for e in self.book.expenses if a.expense_id and e.expense_id == a.expense_id), None)
        if a.expense_id:
            text = (f"{paid.expense_id} on {paid.expense_date:%m/%d/%Y}, {fmt_money(paid.amount)}" if paid
                    and a.bought and a.bought.year == self.book.company.year
                    else f"{a.expense_id} (in the {a.bought.year if a.bought else ''} workbook)")
            row(0, "Paid by expense", ttk.Label(f, text=text))

        head(2, "Now")
        entry(2, "depreciation", "Depreciation taken", money_text(a.depreciation),
              hint="So far, on tax returns. Ask your tax professional each year.")
        entry(2, "value", "Value now", money_text(a.value), hint="An estimate or an appraisal, for insurance or a "
                                                                 "sale. Blank = not known.")
        entry(2, "value_date", "Value as of", _date_text(a.value_date))
        entry(2, "notes", "Notes", a.notes, 30)
        head(2, "Sold or gone")
        self.v_gone = tk.BooleanVar(value=a.gone is not None)
        row(2, "", ttk.Checkbutton(f, text="It's been sold or is gone", variable=self.v_gone,
                                   command=self._show_gone))
        entry(2, "gone", "Date", _date_text(a.gone))
        self.w["how"] = row(2, "How", ttk.Combobox(f, values=list(assets.GONE_HOW), state="readonly", width=22))
        self.w["how"].set(a.gone_how if a.gone_how in assets.GONE_HOW else "")
        entry(2, "sold_for", "Sold for", money_text(a.sold_for), hint="Money received, or the trade-in credit.")
        self._show_gone()
        f.update_idletasks()
        # the screen less the title bar, taskbar and the OK / Cancel row
        sf.canvas.configure(height=min(f.winfo_reqheight(), self.winfo_screenheight() - 180 - scaled(30)))
        for widget in self.w.values():   # Tab to a field below the fold scrolls it into view
            widget.bind("<FocusIn>", lambda e: sf.scroll_into_view(e.widget), add="+")
        return self.w["name"]

    def _show_gone(self) -> None:
        state = "normal" if self.v_gone.get() else "disabled"
        for key in ("gone", "sold_for"):
            self.w[key].configure(state=state)
        self.w["how"].configure(state="readonly" if self.v_gone.get() else "disabled")
        if self.v_gone.get() and not self.w["gone"].get().strip():
            self.w["gone"].insert(0, _date_text(date.today()))

    def _choose_receipt(self) -> None:
        types = " ".join(f"*{s}" for s in expenses.RECEIPT_TYPES)
        path = filedialog.askopenfilename(parent=self, title="Attach a receipt or bill of sale",
                                          filetypes=[("Pictures and PDFs", types), ("All files", "*.*")])
        if path:
            self.receipt_source = path
            self.v_receipt.configure(text=Path(path).name)

    def apply(self) -> bool:
        w = self.w
        text = lambda k: w[k].get().strip()

        def when(key: str, label: str) -> date | None:
            if not text(key):
                return None
            try:
                return parse_date(text(key))
            except ValueError:
                raise ValueError(f"{label}: enter a date like 03/20/2026.") from None

        def amount(key: str, label: str) -> Decimal:
            try:
                return parse_money(text(key))
            except ValueError:
                raise ValueError(f"{label}: enter an amount like 1250.00.") from None

        gone = self.v_gone.get()
        try:
            pct_text = text("pct").rstrip("%").strip() or "100"
            try:
                pct = Decimal(pct_text)
            except InvalidOperation:
                raise ValueError("Business use: enter a percent like 100 or 80.") from None
            if not pct.is_finite():
                raise ValueError("Business use: enter a percent like 100 or 80.")
            a = dataclasses.replace(
                self.a, name=text("name"), kind=w["kind"].get() or "Other", bought=when("bought", "Bought"),
                in_service=when("in_service", "First used"), cost=amount("cost", "Cost"), vendor=text("vendor"),
                serial=text("serial"), location=text("location"), business_pct=pct,
                depreciation=amount("depreciation", "Depreciation taken"), value=amount("value", "Value now"),
                value_date=when("value_date", "Value as of"), notes=text("notes"),
                gone=when("gone", "Sold or gone date") if gone else None,
                gone_how=w["how"].get() if gone else "", sold_for=amount("sold_for", "Sold for") if gone else ZERO)
        except ValueError as exc:
            messagebox.showwarning(self.title(), str(exc), parent=self)
            return False
        if gone and a.gone is None:
            messagebox.showwarning(self.title(), "Enter the day it was sold or gone.", parent=self)
            return False
        if a.in_service == a.bought:
            a.in_service = None
        problems = assets.problems(a)
        if problems:
            messagebox.showwarning(self.title(), "\n".join(problems), parent=self)
            return False
        if a.value and a.value_date is None:
            a.value_date = date.today()
        self.result = a
        return True


class ExpensePicker(ModalDialog):
    """Pick the expense that paid for an asset: this year's approved expenses, largest first. result = Expense."""

    COLS = (("date", "Date", 85, "w"), ("vendor", "Vendor", 150, "w"), ("category", "Category", 120, "w"),
            ("amount", "Amount", 90, "e"), ("memo", "Memo", 155, "w"))

    def __init__(self, master, book):
        self.book = book
        linked = assets.purchase_expense_ids(book)
        self.items = sorted((e for e in book.expenses if e.status != "Draft" and e.amount > 0
                             and e.category.lower() != sales.TAX_CATEGORY.lower()),
                            key=lambda e: (e.expense_id in linked, -e.amount, e.expense_date))
        self.linked = linked
        super().__init__(master, "Add from an Expense")

    def body(self, f):
        ttk.Label(f, text="Which expense paid for it? Largest first; ones already on the assets list are last.",
                  wraplength=scaled(560)).pack(anchor="w")
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(6, 4))
        ttk.Label(top, text="Find").pack(side="left", padx=(0, 4))
        self.v_find = tk.StringVar()
        find = ttk.Entry(top, textvariable=self.v_find, width=24)
        find.pack(side="left")
        self.v_find.trace_add("write", lambda *_: self._fill())
        self.tree = ttk.Treeview(f, columns=[c[0] for c in self.COLS], show="headings", selectmode="browse",
                                 height=6 if _appearance["scale"] >= 150 else 12)
        for c, h, wd, an in self.COLS:
            self.tree.heading(c, text=h)
            self.tree.column(c, width=wd, anchor=an, stretch=(c in ("vendor", "memo")))
        style_tree(self.tree)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.ok())
        self._fill()
        return find

    def _fill(self) -> None:
        q = self.v_find.get().strip().lower()
        self.tree.delete(*self.tree.get_children())
        for e in self.items:
            vendor = reports.vendor_name(self.book, e)
            if q and q not in f"{vendor} {e.category} {e.memo} {e.amount:.2f}".lower():
                continue
            memo = ("(on the assets list) " if e.expense_id in self.linked else "") + e.memo
            self.tree.insert("", "end", iid=e.expense_id, values=(
                f"{e.expense_date:%m/%d/%Y}", vendor, e.category, fmt_money(e.amount), memo))
        kids = self.tree.get_children()
        if kids:
            self.tree.selection_set(kids[0])

    def apply(self) -> bool:
        sel = self.tree.selection()
        self.result = next((e for e in self.items if sel and e.expense_id == sel[0]), None)
        if self.result is None:
            messagebox.showinfo(self.title(), "Pick an expense, or Cancel.", parent=self)
            return False
        return True


class AssetsTab(PinLockable, ttk.Frame):
    pin_key = "assets"
    pin_what = "The equipment and assets list"
    pin_purpose = "see or change the equipment and assets list"

    COLS = (("name", "Asset", 190, "w"), ("kind", "Kind", 150, "w"), ("serial", "Serial # / VIN", 120, "w"),
            ("service", "In service", 90, "w"), ("cost", "Cost", 100, "e"), ("use", "Use %", 60, "e"),
            ("depr", "Depreciation", 100, "e"), ("value", "Value now", 100, "e"), ("status", "Status", 175, "w"))

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        page = scroll_page(self, window_wide=True)   # at large text the bar wraps and the list scrolls sideways
        bar = FlowFrame(page, gap=12)   # wraps at large text instead of cutting buttons off
        bar.pack(fill="x")
        g = bar.group()
        ttk.Button(g, text="New Asset…", style="Accent.TButton", command=self.add).pack(side="left")
        ttk.Button(g, text="Add from an Expense…", command=self.add_from_expense).pack(side="left", padx=(6, 0))
        g = bar.group()
        for text, cmd in (("Edit…", self.edit), ("View Receipt", self.view_receipt), ("Delete", self.delete)):
            ttk.Button(g, text=text, command=cmd).pack(side="left", padx=(0, 6))
        g = bar.group()
        ttk.Button(g, text="Print List…", command=self.print_list).pack(side="left")
        g = bar.group()
        ttk.Label(g, text="Show").pack(side="left", padx=(0, 4))
        self.cb_show = ttk.Combobox(g, values=["Owned", "Sold or gone", "All"], state="readonly", width=12)
        self.cb_show.current(0)
        self.cb_show.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.cb_show.pack(side="left")
        g = bar.group()
        ttk.Label(g, text="Find").pack(side="left", padx=(0, 4))
        self.v_find = tk.StringVar()
        ttk.Entry(g, textvariable=self.v_find, width=20).pack(side="left")
        self.v_find.trace_add("write", lambda *_: self.refresh())
        self.tree = ttk.Treeview(page, columns=[c[0] for c in self.COLS], show="headings", selectmode="browse",
                                 height=8)
        for c, h, w, a in self.COLS:
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor=a, stretch=(c in ("name", "kind")))
        style_tree(self.tree)
        self.tree.pack(fill="both", expand=True, pady=(8, 0))
        self.tree.bind("<Double-1>", lambda e: self.edit())
        self.v_summary = tk.StringVar()
        ttk.Label(page, textvariable=self.v_summary, style="Muted.TLabel", wraplength=900).pack(anchor="w",
                                                                                              pady=(6, 0))
        ttk.Label(page, text="For anything the business owns and uses for more than a year. Your tax professional "
                  "decides how each one is deducted; Print List gives them the purchase records. Assets still owned "
                  "carry into next year's workbook.", style="Muted.TLabel", wraplength=900).pack(anchor="w")

    @property
    def book(self):
        return self.app.book

    def on_pin_unlock(self, quiet: bool) -> None:
        self.refresh()
        super().on_pin_unlock(quiet)

    def on_pin_lock(self) -> None:   # nothing of it stays behind the lock screen
        self.tree.delete(*self.tree.get_children())
        self.v_summary.set("")

    def refresh(self) -> None:
        if self.book is None or self.locked:
            return
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        show = assets.SHOW[self.cb_show.current()]
        items = assets.shown(self.book.assets, show, self.v_find.get())
        cost = value = ZERO
        for a in items:
            cost += a.cost
            value += a.value
            status = f"{a.gone_how or 'Gone'} {a.gone:%m/%d/%Y}" if a.gone else "Owned"
            self.tree.insert("", "end", iid=a.asset_id, values=(
                a.name, a.kind, a.serial, _date_text(assets.in_service(a)), fmt_money(a.cost),
                f"{a.business_pct.normalize():f}%", fmt_money(a.depreciation) if a.depreciation else "",
                fmt_money(a.value) if a.value else "", status))
        self.tree.insert("", "end", iid="__total__", tags=("total",), values=(
            f"{len(items)} shown", "", "", "", fmt_money(cost), "", "", fmt_money(value) if value else "", ""))
        s = assets.year_summary(self.book)
        self.v_summary.set(
            f"Owned on {s.as_of:%m/%d/%Y}: {len(s.owned)}, cost {fmt_money(s.owned_cost)}"
            + (f", value now {fmt_money(s.owned_value)}" if s.owned_value else "")
            + (f" ({s.unvalued} without a value)" if s.unvalued and s.owned_value else "")
            + f". Bought in {s.year}: {len(s.bought)} ({fmt_money(s.bought_cost)}). Sold or gone in {s.year}: "
            f"{len(s.gone)}" + (f" ({fmt_money(s.sold_for)} received)." if s.sold_for else "."))
        for iid in keep:
            if self.tree.exists(iid):
                self.tree.selection_set(iid)

    def _selected(self) -> Asset | None:
        if self.book is None or self.locked:
            return None
        sel = [i for i in self.tree.selection() if i != "__total__"]
        return next((a for a in self.book.assets if sel and a.asset_id == sel[0]), None)

    def _open(self, asset: Asset, title: str) -> Asset | None:
        """The dialog, then its receipt filed next to the workbook. The asset as saved, or None (cancelled)."""
        dlg = AssetDialog(self, self.book, asset, title)
        result = dlg.show()
        if result is None:
            return None
        if dlg.receipt_source:
            if self.book.path is None and not self.app.save_as():
                return None
            try:
                result.receipt_file = assets.file_receipt(dlg.receipt_source, result, self.book.path)
            except (OSError, ValueError) as exc:
                messagebox.showerror(title, f"The receipt couldn't be copied: {exc}", parent=self)
                return None
        return result

    def add(self) -> None:
        if self.book is None or self.locked:
            return
        a = self._open(Asset(assets.next_asset_id(self.book.assets), "", bought=date.today()), "New Asset")
        if a is not None:
            self.book.assets.append(a)
            self._changed(f"Added {a.name} to the assets list.")

    def add_from_expense(self) -> None:
        """Fill in a new asset from the expense that bought it. The expense list needs the Expenses tab unlocked."""
        if self.book is None or self.locked:
            return
        if self.app.expenses_tab.locked:
            messagebox.showinfo("Add from an Expense", "This lists your expenses. Unlock the Expenses tab first, "
                                "then try again.", parent=self)
            return
        e: Expense | None = ExpensePicker(self, self.book).show()
        if e is None:
            return
        if money.is_closed(self.book, e.expense_date):
            messagebox.showinfo("Add from an Expense", money.closed_message(self.book) + " Linking an expense to an "
                                "asset changes the tax pack, so it can't be done in a closed month. Use New Asset "
                                "instead.", parent=self)
            return
        already = assets.for_expense(self.book, e.expense_id)
        if already and not messagebox.askyesno(
                "Add from an Expense", f"This expense already paid for {', '.join(a.name for a in already)}. Add "
                "another asset for it? (Only when one purchase bought several things; split the cost between "
                "them.)", parent=self):
            return
        a = self._open(assets.from_expense(self.book, e), "New Asset")
        if a is not None:
            self.book.assets.append(a)
            self._changed(f"Added {a.name} to the assets list, paid by expense {e.expense_id}.")

    def edit(self) -> None:
        a = self._selected()
        if a is None:
            return
        r = self._open(a, "Asset")
        if r is not None:
            self.book.assets[self.book.assets.index(a)] = r
            self._changed(f"Saved {r.name}.")

    def view_receipt(self) -> None:
        a = self._selected()
        if a is None:
            return
        paid = next((e for e in self.book.expenses if e.expense_id == a.expense_id), None) if a.expense_id else None
        p = expenses.receipt_path(a, self.book.path) or (expenses.receipt_path(paid, self.book.path) if paid else None)
        if p is None:
            self.app.status("No receipt attached. Edit the asset to attach one.", error=True)
        elif not p.is_file():
            self.app.status(f"The receipt file is missing: {p.name} (was the Receipts folder moved?)", error=True)
        else:
            open_file(p)

    def delete(self) -> None:
        a = self._selected()
        if a is None:
            return
        paid = next((e for e in self.book.expenses if a.expense_id and e.expense_id == a.expense_id), None)
        if paid is not None and assets.for_expense(self.book, a.expense_id) and money.is_closed(self.book,
                                                                                              paid.expense_date):
            messagebox.showinfo("Delete Asset", money.closed_message(self.book), parent=self)
            return
        if not messagebox.askyesno("Delete Asset", f"Delete {a.name} from the list?\n\nOnly for one added by "
                                   "mistake. For something sold, traded in or scrapped, Edit it and fill in Sold or "
                                   "gone instead, so this year's list still shows it.", parent=self):
            return
        self.book.assets.remove(a)
        self._changed(f"Deleted {a.name}.")

    def print_list(self) -> None:
        if self.book is None or self.locked:
            return
        out = self.app.output_path(f"Equipment & Assets {self.book.company.year}.pdf")
        if out is None:
            return
        open_file(assets.render(self.book, out))
        self.app.status(f"Equipment & assets list saved: {out.name}")

    def _changed(self, msg: str) -> None:
        self.app.mark_dirty()
        self.refresh()
        self.app.status(msg + self.app.save_hint())
