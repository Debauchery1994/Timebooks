"""Sales tab (1.6): the shop's customer receipts (typed in, one receipt or a day's / month's total) and the sales
tax report for a month, quarter or year. See sales.py."""
from __future__ import annotations

import tkinter as tk
from datetime import date
from decimal import Decimal
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING, Callable

from ..calc import ZERO
from .. import (
    alldata_import, calc, invoice_import, money, paths, receipt_printer, receipt_watch, sales,
)
from ..models import Sale
from .common import (
    F, MONTH_NAMES, FlowFrame, ModalDialog, ScrollFrame, fmt_money, grab_open, list_open, log, open_file,
    parse_date, parse_money, scaled, style_tree, window_disabled,
)
from .dialogs import PeriodDialog
from .pin import PinLockable

if TYPE_CHECKING:
    from .app import App


class SaleDialog(ModalDialog):
    """Add or change one customer receipt. result = the Sale (built in apply).

    from_receipt: opened by the receipt pop-up (a receipt was just printed): titled "Save this sale?", with Save /
    Skip, and kept above the browser it was printed from. private: the Sales tab is locked by the PIN, so the dialog
    can add this sale but shows nothing about the others (no customer list, and no "already recorded" question,
    which would tell whether a receipt number is in the locked tab).

    invoice_dir: where invoice PDFs are saved; a new sale gets a "Fill from invoice PDF…" button that starts there.
    fill_from: an invoice PDF to fill the form from as it opens (the pop-up's just-saved invoice). Filling only
    sets the fields: a person checks them and saves."""

    def __init__(self, master, book, sale: Sale, from_receipt: bool = False, private: bool = False,
                 invoice_dir: str = "", fill_from: Path | None = None):
        self.book, self.sale = book, sale
        self.from_receipt, self.private = from_receipt, private
        self.invoice_dir, self.source = invoice_dir, sale.source
        self.read_pdfs: list[Path] = []   # invoice PDFs read into the form: the caller deletes them once it's closed
        self.v_waiting = tk.StringVar()   # "2 more receipts waiting" (1.10)
        self.waiting = 0
        self.turn_off = False             # "Don't Ask Again" on the pop-up
        # the pop-up isn't tied to the main window (a transient window is hidden with a minimized or hidden parent:
        # on 12/7 it was made but never shown), so it shows over Edge with TimeBooks minimized or behind
        super().__init__(master, "Save this sale?" if from_receipt else "Sale", transient=not from_receipt)
        if fill_from is not None:
            self.fill_from(fill_from)
        if from_receipt:
            # hidden or minimized it must not hold the grab: TimeBooks would take no clicks and look frozen (12/18)
            self.bind("<Unmap>", self._hidden)
            self.bind("<Map>", self._shown, add="+")
            self.bring_to_front()
            self.after(800, self._still_shown)

    def _hidden(self, event) -> None:
        if event.widget is self:
            self.grab_release()

    def _shown(self, event) -> None:
        """Back on screen: modal again, unless another window of ours was opened meanwhile (that one keeps it)."""
        if event.widget is self and not grab_open(self):
            self.grab_set()

    def bring_to_front(self, focus: bool = True) -> None:
        """Show it over everything: deiconify, lift, focus, and topmost just long enough to come up over the browser
        (then off, so it can be moved behind other windows like any other). focus=False leaves the cursor alone."""
        try:
            kept = None if focus or not self._typing() else self.focus_get()
            if self.state() != "normal":   # on Windows deiconify moves the cursor to the window, even when it's shown
                self.deiconify()
            self.lift()
            self.attributes("-topmost", True)
            if kept is not None and kept.winfo_exists():
                kept.focus_set()
            if focus:
                self.focus_force()
                (self.initial_focus or self).focus_set()
            self.after(1500, lambda: self.winfo_exists() and self.attributes("-topmost", False))
        except tk.TclError:   # closed meanwhile
            pass

    def _still_shown(self) -> None:
        """A check after it's drawn: if Windows still has it hidden, show it again (and say so in the log)."""
        try:
            if self.winfo_exists() and not self.winfo_viewable():
                log.warning("Receipt pop-up was hidden after opening; showing it again")
                self.bring_to_front()
        except tk.TclError:
            pass

    def set_waiting(self, n: int) -> None:
        """More receipts came in while this one is open: say how many, and bring it to the front. Someone typing in it
        keeps the cursor where it is (the rest of an amount would go into the receipt number), and it's never raised
        over its own list, message or file window."""
        self.waiting = n
        self.v_waiting.set(f"{n} more receipt{'s' if n != 1 else ''} waiting" if n > 0 else "")
        self.form.fit_screen()
        if n > 0 and not list_open(self) and not window_disabled(self):
            self.bring_to_front(focus=not self._typing())

    def _typing(self) -> bool:
        """Whether the cursor is in this window."""
        try:
            w = self.focus_get()
            return w is not None and w.winfo_toplevel() is self
        except (KeyError, tk.TclError):   # a dropped-down list (see grab_open), or another program's window
            return False

    def buttons(self, frame) -> None:
        if not self.from_receipt:
            return super().buttons(frame)
        ttk.Button(frame, text="Skip", command=self.cancel).pack(side="right")
        ttk.Button(frame, text="Save", style="Accent.TButton", command=self.ok).pack(side="right", padx=(0, 8))
        self.b_opt_out = None
        if not self.private:   # turning it off is a Sales setting: behind the PIN when Sales is locked (4.2)
            self.b_opt_out = ttk.Button(frame, text="Don't Ask Again", command=self.opt_out)
            self.b_opt_out.pack(side="left")

    def go_private(self) -> None:
        """Sales was locked while this was open (minimized, the 20 minutes ran out): from now on it shows nothing about
        other sales and offers no Don't Ask Again, as if it had opened locked. The duplicate check reads `private`."""
        self.private = True
        try:
            self.w["customer"].configure(values=[])
            if self.b_opt_out is not None:
                self.b_opt_out.destroy()
                self.b_opt_out = None
        except (KeyError, AttributeError, tk.TclError):   # not built yet, or closed meanwhile
            pass

    def opt_out(self) -> None:
        """Turn the receipt pop-up off on this PC (the caller does it once this closes); this receipt is skipped, and
        so are the ones waiting (the question says how many). Not offered when Sales is locked by the PIN."""
        if self.private:
            return
        n = self.waiting
        others = (f" The {n} receipt{'s' if n != 1 else ''} waiting {'is' if n == 1 else 'are'}n't asked about "
                  "either." if n > 0 else "")
        if messagebox.askyesno(
                "Don't Ask Again", "Stop asking \"Save this sale?\" when a receipt is printed on this PC?\n\n"
                f"This receipt isn't saved.{others} Turn it back on in Settings > Printers > Receipt Pop-up.",
                parent=self):
            self.turn_off = True
            self.cancel()

    def body(self, f):
        s = self.sale
        self.w: dict = {}
        r = 0
        # scrolls when it's taller than the screen (large text on a laptop), so Save and Skip are always reachable
        self.form = ScrollFrame(f, fit_width=True)
        self.form.pack(fill="both", expand=True)
        f = self.form.inner
        self.v_filled = tk.StringVar()
        self.v_card = tk.StringVar()
        self.card_fee = self.book.company.card_fee_percent if self.from_receipt else 0
        if self.from_receipt:   # receipts printed while this one is open (1.10): never queued silently
            ttk.Label(f, textvariable=self.v_waiting, style="Bold.TLabel").grid(row=r, column=0, columnspan=3,
                                                                                sticky="w")
            r += 1
        if self.card_fee:   # big, so it can be read out (or turned toward the customer) before they pay
            ttk.Label(f, textvariable=self.v_card, font=F("big")).grid(row=r, column=0, columnspan=3, sticky="w")
            ttk.Label(f, text=f"Paying by credit card? That's the total plus the {self.card_fee:g}% card fee. "
                      "Debit cards: no fee.", wraplength=760,   # pixels, not scaled: one line at 100%, wraps at 200%
                      style="Muted.TLabel").grid(row=r + 1, column=0, columnspan=3, sticky="w", pady=(0, 8))
            r += 2
        if self.invoice_dir:
            ttk.Button(f, text="Fill from invoice PDF…", command=self.pick_invoice).grid(
                row=r, column=0, sticky="w", pady=(0, 2))
            ttk.Label(f, textvariable=self.v_filled, style="Muted.TLabel", wraplength=scaled(330)).grid(
                row=r, column=1, columnspan=2, sticky="w", padx=(0, 0), pady=(0, 2))
            r += 1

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
        hint = ("A receipt was just printed. Check the figures (or fill them from the invoice PDF) and Save, or "
                "Skip if it isn't a sale (a copy, a quote)." if self.from_receipt else
                "Copy the figures from the customer's receipt. For a day's or month's total, put it in the note "
                "(e.g. \"March total\").")
        ttk.Label(f, text=hint, style="Muted.TLabel", wraplength=scaled(420)).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self._show_total()
        self.form.fit_screen()
        return self.w["number"] if new else self.w["amount"]

    def pick_invoice(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Invoice PDF", initialdir=self.invoice_dir or None,
                                          filetypes=[("PDF", "*.pdf"), ("All files", "*.*")])
        if path:
            self.fill_from(Path(path))

    def fill_from(self, path: Path) -> None:
        """Put the invoice's figures in the form (nothing is saved until Save): read from its text, or with Windows
        OCR when it has none (the TimeBooks printer's capture, 1.10). The PDF is noted in read_pdfs; the caller files
        it in Done or Skipped once the form is closed (never before: Save can still be refused). A PDF that can't be
        read, whatever the reason, leaves the form to be typed in: the receipt is still asked about (12/18)."""
        try:
            self._fill(path)
        except tk.TclError:   # the form itself is gone
            raise
        except Exception:  # noqa: BLE001 - reading a PDF or Windows OCR can fail in ways of its own
            log.exception('Reading "%s" for the receipt pop-up failed', path.name)
            self.v_filled.set(invoice_import.filled_message("", path))
        self.form.fit_screen()   # what it says may have taken another line

    def _fill(self, path: Path) -> None:
        f, how = invoice_import.read_any(path)
        log.info('Receipt pop-up filled from "%s": %s', path.name, {"text": "its text", "ocr": "OCR"}.get(
            how, "nothing readable"))
        if f is None:
            self.v_filled.set(invoice_import.filled_message(how, path))
            return   # not an invoice, as far as TimeBooks can tell: it stays where the owner put it
        self.read_pdfs.append(path)
        s = invoice_import.to_sale(f, self.sale.sale_id, self.book.company)
        for key, val in (("date", s.sale_date.isoformat()), ("number", s.number), ("memo", s.memo)):
            self.w[key].delete(0, "end")
            self.w[key].insert(0, val)
        self.w["customer"].set(s.customer)
        for key, val in (("amount", s.amount), ("taxable", s.taxable), ("tax", s.sales_tax)):
            self.vars[key].set(f"{val:.2f}")
        self.w["paid"].set(s.paid_by)
        self.source = s.source
        self.v_filled.set(invoice_import.filled_message(how, path) + (
            "" if f.adds_up else " Its figures don't add up to the invoice total: check them."))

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
            if self.card_fee:
                self.v_card.set("Credit card total: (check the amounts)")
            return
        taxed = sales.taxable_or_default(amount, tax, taxable)
        rate = f"  (tax = {tax * 100 / taxed:.2f}% of the taxed part)" if taxed > 0 and tax > 0 else ""
        self.v_total.set(f"Customer paid {fmt_money(amount + tax)}{rate}")
        if self.card_fee:
            self.v_card.set(f"Credit card total: {fmt_money(sales.card_total(amount + tax, self.card_fee))}"
                            if amount + tax > 0 else "Credit card total: (enter the sale)")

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
        mine = self.sale.sale_id if any(s is self.sale for s in self.book.sales) else ""   # a new one isn't in the list
        twin = None if self.private else sales.same_number(self.book.sales, number, but=mine)
        if twin is not None and not messagebox.askyesno(
                "Sale", f"Receipt #{number} is already recorded ({twin.sale_date:%m/%d/%Y}, {twin.customer}, "
                f"{fmt_money(twin.total)}). Record it again anyway?", parent=self):
            return False
        self.result = Sale(self.sale.sale_id, d, number, self.w["customer"].get().strip(), calc.money(amount),
                           calc.money(taxable), calc.money(tax), self.w["paid"].get() or "Card",
                           self.w["memo"].get().strip(), self.source)
        return True


class ReceiptPopupDialog(ModalDialog):
    """On / off, the printer, and the invoice PDF folder for the receipt pop-up (this PC's settings), and the
    TimeBooks printer (1.8): its state, and a button that sets it up (that happens at once, not on OK).
    result = (on, printer, invoice folder)."""

    STATES = {"ok": "Ready: print receipts to \"{name}\".",
              "missing": "Not set up on this PC.",
              "moved": "Saves receipts to an old folder (did the drive letter change?). Set it up again.",
              "unknown": "Windows can't say whether it's set up."}

    def __init__(self, master, on: bool, printer: str, invoice_dir: str, printer_state: str = "",
                 setup: Callable[["ReceiptPopupDialog"], None] | None = None):
        self.on, self.printer, self.invoice_dir = on, printer, invoice_dir
        self.printer_state, self.setup = printer_state, setup
        super().__init__(master, "Receipt Pop-up")

    def body(self, f):
        self.v_on = tk.BooleanVar(value=self.on)
        ttk.Checkbutton(f, text="Ask \"Save this sale?\" when a receipt is printed", variable=self.v_on).grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="Receipt printer").grid(row=1, column=0, sticky="w", pady=(10, 2), padx=(0, 10))
        names = [n for n in receipt_watch.printers() if n.lower() != receipt_printer.PRINTER_NAME.lower()]
        self.cb = ttk.Combobox(f, values=names, width=40)
        self.cb.set(self.printer or next((n for n in names if "receipt" in n.lower()), ""))
        self.cb.grid(row=1, column=1, sticky="w", pady=(10, 2))
        ttk.Label(f, text="Invoice PDFs").grid(row=2, column=0, sticky="w", pady=2, padx=(0, 10))
        box = ttk.Frame(f)
        box.grid(row=2, column=1, sticky="w", pady=2)
        self.v_dir = tk.StringVar(value=self.invoice_dir)
        ttk.Entry(box, textvariable=self.v_dir, width=32).pack(side="left")
        ttk.Button(box, text="Browse…", command=self._browse).pack(side="left", padx=(6, 0))
        ttk.Label(f, text="Only jobs on this printer bring up the pop-up, so use the printer (or the printer "
                  "setting) that prints receipts, not the one for checks. Save the invoice as a PDF into the "
                  "invoice folder before printing it, and the pop-up fills itself in from it. The PDF is then moved "
                  "to a Done or Skipped folder there and removed after 90 days. TimeBooks must be "
                  "open with this year's workbook. These are settings for this PC.", style="Muted.TLabel",
                  wraplength=scaled(560)).grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        if self.setup is not None:
            ttk.Label(f, text="TimeBooks printer").grid(row=4, column=0, sticky="nw", pady=(14, 2), padx=(0, 10))
            box = ttk.Frame(f)
            box.grid(row=4, column=1, sticky="w", pady=(14, 2))
            self.v_state = tk.StringVar(value=self.state_text(self.printer_state))
            ttk.Label(box, textvariable=self.v_state, wraplength=scaled(400)).pack(anchor="w")
            self.b_setup = ttk.Button(box, text="Set Up…" if self.printer_state != "ok" else "Set Up Again…",
                                      command=lambda: self.setup(self))
            self.b_setup.pack(anchor="w", pady=(4, 0))
            ttk.Label(f, text="Print receipts to it instead: TimeBooks prints each on the receipt printer above "
                      "and fills in \"Save this sale?\" itself, no PDF to save. Setting it up needs an "
                      "administrator's OK.", style="Muted.TLabel", wraplength=scaled(560)).grid(
                row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        return self.cb

    @classmethod
    def state_text(cls, state: str) -> str:
        return cls.STATES.get(state, cls.STATES["unknown"]).format(name=receipt_printer.PRINTER_NAME)

    def printer_set_up(self, ok: bool, state: str, invoice_dir: str = "") -> None:
        """The setup started from this dialog is over (the dialog may be gone by then). `invoice_dir`: the invoice
        folder as it is now; setting up can change it, and OK mustn't put the old one back."""
        try:
            if not self.winfo_exists():
                return
            self.v_state.set(self.state_text(state))
            self.b_setup.config(text="Set Up Again…" if state == "ok" else "Set Up…")
            if ok:   # a TimeBooks printer is only any use with the pop-up on
                self.v_on.set(True)
                if invoice_dir and self.v_dir.get() == self.invoice_dir:   # not changed in this window meanwhile
                    self.v_dir.set(invoice_dir)
                    self.invoice_dir = invoice_dir
        except tk.TclError:
            pass

    def _browse(self) -> None:
        d = filedialog.askdirectory(parent=self, title="Invoice PDFs", initialdir=self.v_dir.get() or None)
        if d:
            self.v_dir.set(d)

    def apply(self) -> bool:
        printer = self.cb.get().strip()
        if self.v_on.get() and not printer:
            messagebox.showwarning("Receipt Pop-up", "Pick the receipt printer.", parent=self)
            return False
        if printer.lower() == receipt_printer.PRINTER_NAME.lower():
            messagebox.showwarning("Receipt Pop-up", "Pick the printer receipts come out of, not the TimeBooks "
                                   "printer.", parent=self)
            return False
        folder = self.v_dir.get().strip()
        if folder and not Path(folder).is_dir():
            messagebox.showwarning("Receipt Pop-up", f"There's no folder {folder}.", parent=self)
            return False
        self.result = (bool(self.v_on.get()), printer, folder)
        return True


class SalesTab(PinLockable, ttk.Frame):
    pin_key = "sales"
    pin_what = "Sales"
    pin_purpose = "see or change sales and the sales tax report"

    def on_pin_lock(self) -> None:
        """An open "Save this sale?" pop-up follows the lock (1.10: it can outlive one, minimized without the grab)."""
        popup = getattr(self, "popup", None)
        if popup is not None:
            popup.go_private()

    COLS = (("date", "Date", 85, "w"), ("num", "Receipt #", 80, "w"), ("customer", "Customer", 200, "w"),
            ("amount", "Sale", 95, "e"), ("taxable", "Taxed", 95, "e"), ("tax", "Sales tax", 85, "e"),
            ("total", "Total", 95, "e"), ("paid", "Paid by", 65, "w"), ("memo", "Note", 200, "w"))

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        self._used_invoices: set[tuple[str, float]] = set()   # invoice PDFs that already filled a pop-up
        self.popup: SaleDialog | None = None   # the "Save this sale?" pop-up while it's open (1.10)
        bar = FlowFrame(self, gap=12)   # wraps at large text instead of cutting buttons off
        bar.pack(fill="x")
        g = bar.group()
        ttk.Button(g, text="New Sale…", style="Accent.TButton", command=self.add).pack(side="left")
        ttk.Button(g, text="Edit…", command=self.edit).pack(side="left", padx=6)
        ttk.Button(g, text="Delete", command=self.delete).pack(side="left")
        g = bar.group()
        ttk.Label(g, text="Month").pack(side="left", padx=(6, 4))
        self.cb_month = ttk.Combobox(g, values=["All months"] + list(MONTH_NAMES), state="readonly", width=12)
        self.cb_month.current(0)
        self.cb_month.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.cb_month.pack(side="left")
        g = bar.group()
        ttk.Label(g, text="Customer / receipt #").pack(side="left", padx=(0, 4))
        self.v_find = tk.StringVar()
        ttk.Entry(g, textvariable=self.v_find, width=20).pack(side="left")
        self.v_find.trace_add("write", lambda *_: self.refresh())
        g = bar.group()
        ttk.Button(g, text="Sales Tax Report…", command=self.tax_report).pack(side="left")
        ttk.Button(g, text="Check ALLDATA Export…", command=self.check_export).pack(side="left", padx=(6, 0))
        if receipt_watch.available():
            ttk.Button(g, text="Receipt Pop-up…", command=self.receipt_settings).pack(side="left", padx=(6, 0))
        # whether the receipt pop-up is on, always in view (12/5: it was off and nothing said so)
        self.v_receipt = tk.StringVar()
        if receipt_watch.available():
            state = ttk.Label(self, textvariable=self.v_receipt, style="Muted.TLabel")
            state.pack(fill="x", pady=(6, 0))
            state.bind("<Configure>", lambda e: state.configure(wraplength=max(e.width - 8, 200)))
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
        dlg = SaleDialog(self, self.book, Sale(sales.next_sale_id(self.book.sales), d),
                         invoice_dir=self.app.settings.invoice_dir)
        r = dlg.show()
        if r is not None:
            sales.add_sale(self.book.sales, r)
            sales.ensure_tax_category(self.book)
            self._changed(f"Added sale {r.number or r.sale_id} ({fmt_money(r.total)}).")
        self._file_pdfs(dlg, saved=r is not None)

    def show_receipt_state(self, popup: str, timebooks_printer: bool) -> None:
        """The line under the buttons: popup = the printer being watched ("" = off)."""
        text = (f"Receipt pop-up on: receipts printed to {popup} ask \"Save this sale?\"." if popup
                else "Receipt pop-up off on this PC (Receipt Pop-up… turns it on).")
        if timebooks_printer:
            text += f" TimeBooks printer ready: print to \"{receipt_printer.PRINTER_NAME}\" to fill it in."
        self.v_receipt.set(text)

    def receipt_settings(self, turn_on: bool = False) -> None:
        """turn_on: tick the pop-up (just after the TimeBooks printer was set up)."""
        if self.locked:
            return
        settings = self.app.settings
        st = settings.data
        app = self.app

        def setup(dlg: ReceiptPopupDialog) -> None:
            app.setup_timebooks_printer(dlg, lambda ok: dlg.printer_set_up(ok, app.timebooks_printer_state(),
                                                                                settings.invoice_dir))

        r = ReceiptPopupDialog(self, turn_on or bool(st.get("receipt_popup")), st.get("receipt_printer") or "",
                               settings.invoice_dir, *((app.timebooks_printer_state(), setup)
                                                       if receipt_printer.available() else ())).show()
        if r is None:
            return
        st["receipt_popup"], st["receipt_printer"], settings.invoice_dir = r
        settings.save()
        self.app.start_receipt_watch()
        self.app.status(f"Receipt pop-up on: printing to {r[1]} asks \"Save this sale?\"." if r[0]
                        else "Receipt pop-up off.")

    def receipt_printed(self, pdf: Path | None = None) -> str:
        """A receipt was printed: ask whether to save it as a sale (today's date). It's add-only, so it works when
        the tab is locked too, without showing anything about other sales. `pdf`: the receipt itself, printed to
        the TimeBooks printer (1.8), to fill the form from; the caller deletes it. Without one, an invoice PDF saved
        to the invoice folder in the last few minutes fills it.

        Returns "saved", "skipped", "off" (no workbook, or no Sales tab), "wrong_year" or "closed" (the workbook, or
        TimeBooks itself, was closed while asking).

        Only when today is in the open workbook's year. Unlike New Sale it never falls back to Dec 31: a receipt
        printed today is today's sale, so with last year's workbook still open in January, or next year's opened
        early in December, it says which workbook to open instead of saving it under the wrong year."""
        book = self.book
        if book is None or not book.company.use_sales:
            return "off"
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
                "Workbook) and add it on the Sales tab with New Sale." + (
                    f"\n\nThe receipt is kept in {pdf.parent} (Fill from invoice PDF on New Sale reads it)."
                    if pdf is not None else ""), parent=top)
            return "wrong_year"
        folder = self.app.settings.invoice_dir
        name = f'"{pdf.name}"' if pdf is not None else "a receipt printed to the receipt printer"
        dlg = SaleDialog(top, book, Sale(sales.next_sale_id(book.sales), today), from_receipt=True,
                         private=self.locked, invoice_dir=folder, fill_from=self._choose_invoice(pdf, folder))
        log.info("Receipt pop-up shown for %s", name)
        self.popup = dlg
        try:
            r = dlg.show()
        finally:
            self.popup = None
        if top.closing or self.book is not book:   # TimeBooks or the workbook was closed meanwhile: not answered
            log.info("Receipt pop-up for %s closed without saving: %s", name,
                     "TimeBooks was closed" if top.closing else "the workbook was closed")
            return "closed"
        if r is not None:
            sales.add_sale(book.sales, r)
            sales.ensure_tax_category(book)
            log.info("Receipt %s saved as sale %s", name, r.sale_id)
            self._changed(f"Saved the printed receipt as sale {r.number or r.sale_id} ({fmt_money(r.total)}).")
        else:
            log.info("Receipt %s skipped", name)
        self._file_pdfs(dlg, saved=r is not None, keep=pdf)
        if dlg.turn_off:
            self.app.settings.data["receipt_popup"] = False
            self.app.settings.save()
            log.info("Receipt pop-up turned off from the pop-up (Don't Ask Again)")
            self.app.after_idle(self.app.start_receipt_watch)   # not from inside the receipt poll that asked
            self.app.status("Receipt pop-up off. Turn it back on in Settings > Printers > Receipt Pop-up.")
        return "saved" if r is not None else "skipped"

    def _file_pdfs(self, dlg: SaleDialog, saved: bool, keep: Path | None = None) -> None:
        """Move the invoice PDFs the form was filled from into Done (saved) or Skipped beside them, now it's closed
        (1.10: kept, no longer deleted, so a pop-up that didn't fill can be looked into). `keep`: the TimeBooks
        printer's capture, which the app files itself. Only PDFs in the invoice folder or the inbox are moved."""
        folders = [dlg.invoice_dir, str(paths.receipt_inbox_dir())]
        for path in dlg.read_pdfs:
            if keep is not None and path == keep:
                continue
            moved = invoice_import.file_away(path, folders, saved)
            if moved is not None:
                log.info('Invoice "%s" moved to %s', path.name, moved.parent.name)

    def _choose_invoice(self, capture: Path | None, folder: str) -> Path | None:
        """The PDF to fill the pop-up from (invoice_import.choose): a text PDF saved in the last few minutes beats the
        printer's capture; one that filled a pop-up already isn't used again (printing twice mustn't fill both)."""
        path = invoice_import.choose(capture, folder, used=self._used_invoices)
        if path is not None and path != capture:
            try:
                self._used_invoices.add((str(path), path.stat().st_mtime))
            except OSError:
                return capture
        return path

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
        pick = PeriodDialog(self, self.book.company.year, "Sales Tax Report",
                            "Sales tax for {year}, by how often you file:").show()
        if pick is None:
            return
        kind, n = pick
        out = self.app.output_path(f"Sales Tax {sales.period_name(self.book.company.year, kind, n)}.pdf")
        if out is None:
            return
        open_file(sales.render_tax_report(self.book, out, kind, n))
        self.app.status(f"Sales tax report saved: {out.name}")

    def check_export(self) -> None:
        """Check ALLDATA's sales export against this tab and offer each sale that was missed, one at a time."""
        if self.book is None or self.locked:
            return
        path = filedialog.askopenfilename(parent=self, title="ALLDATA sales export",
                                          initialdir=str(paths.downloads_dir()),
                                          filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            rows, problems = alldata_import.read_export(path)
        except (OSError, alldata_import.ExportError) as exc:
            messagebox.showerror("ALLDATA export", str(exc), parent=self)
            return
        book = self.book
        found = alldata_import.check(book, rows, problems)
        summary = (f"{found.rows} sale{'s' * (found.rows != 1)} in the export for {book.company.year}: "
                   f"{found.found} already in TimeBooks, {len(found.missed)} missed.")
        if found.other_year:
            summary += f"\n{found.other_year} from other years weren't checked."
        if found.problems:
            summary += f"\n\nNot checked ({len(found.problems)}):\n" + "\n".join(found.problems[:8]) + (
                f"\n…and {len(found.problems) - 8} more" if len(found.problems) > 8 else "")
        if not found.missed:
            messagebox.showinfo("ALLDATA export", summary + "\n\nEvery sale is in TimeBooks.", parent=self)
            return
        if not messagebox.askyesno("ALLDATA export", summary + "\n\nGo through the missed sales now? Each one "
                                   "asks before it's added.", parent=self):
            return
        added, closed, name = 0, 0, Path(path).name
        for i, row in enumerate(found.missed, start=1):
            if money.is_closed(book, row.sale_date):
                closed += 1
                continue
            answer = messagebox.askyesnocancel(
                "Missed sale", f"Missed sale {i} of {len(found.missed)}\n\n"
                f"Invoice {row.number}, {row.sale_date:%m/%d/%Y}\n{row.customer or 'No customer'}\n"
                f"Sale {fmt_money(row.goods)} + tax {fmt_money(row.tax)} = {fmt_money(row.gross)}"
                + ("\nUNPAID in ALLDATA" if row.unpaid else "")
                + "\n\nThis sale isn't in TimeBooks. Add it?\n\nYes: add it.   No: skip it.   Cancel: stop here.",
                parent=self)
            if answer is None:
                break
            if answer:
                sales.add_sale(book.sales, alldata_import.to_sale(row, sales.next_sale_id(book.sales), book.company,
                                                                  name))
                added += 1
        note = f" {closed} in closed months weren't offered." if closed else ""
        if added:
            sales.ensure_tax_category(book)
            self._changed(f"Added {added} missed sale{'s' * (added != 1)} from the ALLDATA export (paid by "
                          f"\"Other\": the export doesn't say).{note}")
        else:
            self.app.status(f"No missed sales added.{note}")

    def _changed(self, msg: str) -> None:
        self.app.mark_dirty()
        self.refresh()
        self.app.status(msg + self.app.save_hint())
