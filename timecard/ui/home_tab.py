"""Home tab (2.0): this month's money in and out, cash in the accounts, and one to-do list (waiting for review,
coming due, reminders), late first. Only what the unlocked tabs show is here (home.py).

1.10: Open (or double-click) goes straight to the work, not just the tab: the first draft to review, Pay Bills with
the vendor's bills ticked, that account's Reconcile window, that pay period, the repeating expense, an estimated tax
payment filled in. Snooze… hides an item for a day, a week or until a date (until it changes). Notices about this PC
(the drive almost full, the receipt pop-up not working) show under Reminders."""
from __future__ import annotations

import tkinter as tk
from datetime import date, timedelta
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from .. import home
from .common import FlowFrame, ModalDialog, P, fmt_money, parse_date, scroll_page, style_tree

if TYPE_CHECKING:
    from .app import App

SECTIONS = (("waiting", "Waiting for review"), ("coming_due", "Coming due"), ("reminders", "Reminders"))
AREAS = ("dashboard", "expenses", "vendors", "payroll", "accounts", "employees")   # what Home can show from
WHEN = {home.LATE: "Late", home.SOON: "Soon", home.INFO: ""}


def _signed(x) -> str:
    return fmt_money(x) if x >= 0 else f"-{fmt_money(-x)}"


class HomeTab(ttk.Frame):
    TILES = (("in", "Money in"), ("out", "Money out"), ("profit", "Profit"), ("cash", "Cash in accounts"))

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        self.items: dict[str, home.Item] = {}
        page = scroll_page(self, window_wide=True)   # tiles and bar wrap at large text; the list scrolls sideways
        self.v_title = tk.StringVar()
        ttk.Label(page, textvariable=self.v_title, style="Section.TLabel").pack(anchor="w")
        self.tiles = FlowFrame(page, gap=10)
        self.tiles.pack(fill="x", pady=(8, 2))
        self.v_tile: dict[str, tk.StringVar] = {}
        self.v_tile_sub: dict[str, tk.StringVar] = {}
        for key, label in self.TILES:
            box = ttk.Frame(self.tiles.group(), style="Card.TFrame", padding=(14, 8))
            box.pack()
            self.v_tile[key], self.v_tile_sub[key] = tk.StringVar(), tk.StringVar()
            ttk.Label(box, text=label, style="CardMuted.TLabel").pack(anchor="w")
            ttk.Label(box, textvariable=self.v_tile[key], style="CardBig.TLabel", width=11).pack(anchor="w")
            ttk.Label(box, textvariable=self.v_tile_sub[key], style="CardMuted.TLabel").pack(anchor="w")
        self.v_money_note = tk.StringVar()
        ttk.Label(page, textvariable=self.v_money_note, style="Muted.TLabel", wraplength=900).pack(anchor="w")

        bar = FlowFrame(page, gap=12)
        bar.pack(fill="x", pady=(12, 4))
        g = bar.group()
        ttk.Label(g, text="To do", style="Section.TLabel").pack(side="left", padx=(0, 12))
        ttk.Button(g, text="Open", command=self.open_selected).pack(side="left")
        ttk.Button(g, text="Snooze\u2026", command=self.snooze_selected).pack(side="left", padx=(6, 0))
        ttk.Button(g, text="Refresh", command=self.refresh).pack(side="left", padx=(6, 0))
        self.tree = ttk.Treeview(page, columns=("when", "date", "what"), show="tree headings", selectmode="browse",
                                 height=12)
        self.tree.heading("#0", text="")
        self.tree.column("#0", width=28, stretch=False)
        for c, h, w, a, stretch in (("when", "", 60, "w", False), ("date", "Date", 125, "w", False),
                                    ("what", "What", 700, "w", True)):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor=a, stretch=stretch)
        style_tree(self.tree)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.open_selected())
        self.tree.bind("<Return>", lambda e: self.open_selected())
        self.v_hidden = tk.StringVar()
        hidden = ttk.Frame(page)
        hidden.pack(fill="x", pady=(6, 8))
        ttk.Label(hidden, textvariable=self.v_hidden, style="Muted.TLabel", wraplength=900).pack(side="left")
        self.btn_unsnooze = ttk.Button(hidden, text="Show Snoozed", command=self.unsnooze_all)

    @property
    def book(self):
        return self.app.book

    def open_areas(self) -> set[str]:
        """The lock keys of the tabs that are open (not locked by the PIN)."""
        areas = {t.pin_key for t in self.app.lockable_tabs if t.pin_key and not t.locked}
        if not self.app.company_tab.locked:
            areas.add("company")   # the household's income and tax, behind the estimated tax amounts
        return areas

    def refresh(self) -> None:
        if self.book is None:
            return
        areas = self.open_areas()
        exported = (self.app.settings.data.get("statements_exported") or {}).get(str(self.book.path), "")
        h = home.build(self.book, areas, backup_warning=self.app.backup_warning(),
                       last_backup_iso=self.app.settings.data.get("last_backup_iso", ""), statements_exported=exported,
                       notices=self.app.pc_notices(), pc_snoozes=self.app.settings.data.get("home_snoozes") or "")
        late = f"  ·  {h.late} late" if h.late else ""
        self.v_title.set(f"{h.today:%A, %B} {h.today.day}{late}")
        self._money(h)
        self.tree.tag_configure("late", foreground=P["error_fg"])
        self.tree.delete(*self.tree.get_children())
        self.items = {}
        for key, title in SECTIONS:
            items = getattr(h, key)
            sec = self.tree.insert("", "end", iid=key, text="", open=True, tags=("total",),
                                   values=("", "", f"{title} ({len(items)})" if items else f"{title}: nothing"))
            for n, it in enumerate(items):
                iid = f"{key}:{n}"
                self.items[iid] = it
                self.tree.insert(sec, "end", iid=iid, tags=(it.level,), values=(
                    WHEN[it.level], f"{it.when:%m/%d/%Y}" if it.when else "", it.text))
        hidden = [self.app.tab_label(t) for t in self.app.lockable_tabs
                  if t.pin_key in AREAS and t.locked and self.app.tab_shown(t)]
        said = ("Hidden while locked by the PIN: " + "; ".join(hidden) + ". Enter the PIN on any locked tab to see "
                "them here too.") if hidden else ""
        if h.snoozed:   # nothing disappears without a trace
            late = f", {h.snoozed_late} of them late" if h.snoozed_late else ""
            said = (said + " " if said else "") + f"Snoozed: {h.snoozed} item{'s' if h.snoozed != 1 else ''}{late}."
            self.btn_unsnooze.pack(side="left", padx=(10, 0))
        else:
            self.btn_unsnooze.pack_forget()
        self.v_hidden.set(said)

    def _money(self, h: home.Home) -> None:
        m, last = h.month, h.last_month
        if m is None:
            for key in ("in", "out", "profit"):
                self.v_tile[key].set("—")
                self.v_tile_sub[key].set("")
            self.v_money_note.set("Money in and out is hidden while the Dashboard is locked.")
        else:
            self.v_tile["in"].set(fmt_money(m.revenue))
            self.v_tile["out"].set(fmt_money(m.costs))
            self.v_tile["profit"].set(_signed(m.profit))
            so_far = f"{m.start:%B}" + (" so far" if m.end.day < 28 and m.end == h.today else "")
            for key in ("in", "out", "profit"):
                self.v_tile_sub[key].set(so_far)
            self.v_money_note.set(
                "Money in is sales before tax; money out is expenses and pay on checks. "
                + (f"{last.label}: in {fmt_money(last.revenue)}, out {fmt_money(last.costs)}, profit "
                   f"{_signed(last.profit)}." if last else ""))
        if h.balances:
            self.v_tile["cash"].set(_signed(h.cash))
            self.v_tile_sub["cash"].set(", ".join(f"{b.name} {_signed(b.amount)}" for b in h.balances[:3])
                                        + (" ..." if len(h.balances) > 3 else ""))
        else:
            self.v_tile["cash"].set("—")
            self.v_tile_sub["cash"].set("Accounts locked or none" if self.book.company.use_expenses else "")

    def _selected(self) -> home.Item | None:
        sel = self.tree.selection()
        return self.items.get(sel[0]) if sel else None

    def open_selected(self) -> None:
        """Go straight to the work for the item (1.10). Each goes through the tab's own PIN lock (run_unlocked);
        Home only lists items from open tabs, but the 20 minutes may have run out since."""
        it = self._selected()
        if it is None:
            return
        app = self.app
        tab = next((t for t in app.lockable_tabs if t.pin_key == it.tab), None)
        actions = {
            "drafts": lambda: app.expenses_tab.review_drafts(),
            "repeat": lambda: app.expenses_tab.show_repeating(it.ref),
            "vendor_bills": lambda: app.payroll_tab.pay_vendor(it.ref),
            "unpaid_period": lambda: app.payroll_tab.go_to_period(date.fromisoformat(it.ref)),
            "reconcile": lambda: app.accounts_tab.reconcile_account(it.ref),
            "est_tax": lambda: app.accounts_tab.add_estimated_tax(it.ref, it.amount),
        }
        tabs = {"drafts": app.expenses_tab, "repeat": app.expenses_tab, "vendor_bills": app.payroll_tab,
                "unpaid_period": app.payroll_tab, "reconcile": app.accounts_tab, "est_tax": app.accounts_tab}
        if it.kind == "backup":
            app.open_backup()
        elif it.kind == "year_end":
            app.year_end()
        elif it.kind == "disk":
            app.offer_clear_old_copies()
        elif it.kind == "popup":
            app.show_setup_checklist()
        elif it.kind in actions and app.tab_shown(tabs[it.kind]):
            target = tabs[it.kind]
            app.nb.select(target)
            app.run_unlocked(target, actions[it.kind])
        elif tab is not None and app.tab_shown(tab):
            app.nb.select(tab)
        self.refresh()

    def snooze_selected(self) -> None:
        it = self._selected()
        if it is None or self.book is None:
            messagebox.showinfo("Snooze", "Pick an item in the list first.", parent=self)
            return
        if not it.kind:
            return
        until = SnoozeDialog(self, it).show()
        if until is None:
            return
        hint = ""
        if it.kind in home.PC_KINDS:   # about this PC: the workbook may be opened on another one
            st = self.app.settings
            st.data["home_snoozes"] = home.snooze(st.data.get("home_snoozes") or "", it, until, date.today())
            st.save()
        else:
            self.book.company.home_snoozes = home.snooze(self.book.company.home_snoozes, it, until, date.today())
            self.app.mark_dirty()
            hint = self.app.save_hint()
        self.refresh()
        self.app.status(f"Snoozed until {until:%m/%d/%Y}; it comes back sooner if it changes.{hint}")

    def unsnooze_all(self) -> None:
        if self.book is None:
            return
        if self.app.settings.data.get("home_snoozes"):
            self.app.settings.data["home_snoozes"] = ""
            self.app.settings.save()
        if self.book.company.home_snoozes:
            self.book.company.home_snoozes = ""
            self.app.mark_dirty()
        self.refresh()


class SnoozeDialog(ModalDialog):
    """Hide a to-do item for 1 day, 1 week, or until a date. result = the date it comes back."""

    def __init__(self, master, item: home.Item):
        self.item = item
        super().__init__(master, "Snooze")

    def body(self, f):
        ttk.Label(f, text=self.item.text, wraplength=420).pack(anchor="w")
        self.v = tk.StringVar(value="1")
        for label, days in home.SNOOZE_CHOICES:
            ttk.Radiobutton(f, text=f"For {label}", value=str(days), variable=self.v).pack(anchor="w", pady=(4, 0))
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(4, 0))
        ttk.Radiobutton(row, text="Until", value="date", variable=self.v).pack(side="left")
        self.e_date = ttk.Entry(row, width=12)
        self.e_date.insert(0, f"{date.today() + timedelta(days=14):%m/%d/%Y}")
        self.e_date.pack(side="left", padx=(6, 0))
        self.e_date.bind("<FocusIn>", lambda e: self.v.set("date"))
        ttk.Label(f, text="It comes back sooner if it changes (a new amount or due date).", style="Muted.TLabel",
                  wraplength=420).pack(anchor="w", pady=(8, 0))
        return None

    def apply(self) -> bool:
        choice = self.v.get()
        if choice == "date":
            try:
                until = parse_date(self.e_date.get())
            except ValueError as exc:
                messagebox.showerror("Snooze", str(exc), parent=self)
                return False
            if until <= date.today():
                messagebox.showerror("Snooze", "Choose a date after today.", parent=self)
                return False
        else:
            until = date.today() + timedelta(days=int(choice))
        self.result = until
        return True
