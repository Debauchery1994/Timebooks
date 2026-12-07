"""Home tab (2.0): this month's money in and out, cash in the accounts, and one to-do list (waiting for review,
coming due, reminders), late first. Double-click an item, or select it and press Open, to go where it's handled.
Only what the unlocked tabs show is here (home.py)."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING

from .. import home
from .common import FlowFrame, P, fmt_money, scroll_page, style_tree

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
        ttk.Button(g, text="Refresh", command=self.refresh).pack(side="left", padx=(6, 0))
        self.tree = ttk.Treeview(page, columns=("when", "date", "what"), show="tree headings", selectmode="browse",
                                 height=12)
        self.tree.heading("#0", text="")
        self.tree.column("#0", width=28, stretch=False)
        for c, h, w, a, stretch in (("when", "", 60, "w", False), ("date", "Date", 95, "w", False),
                                    ("what", "What", 700, "w", True)):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor=a, stretch=stretch)
        style_tree(self.tree)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.open_selected())
        self.tree.bind("<Return>", lambda e: self.open_selected())
        self.v_hidden = tk.StringVar()
        ttk.Label(page, textvariable=self.v_hidden, style="Muted.TLabel", wraplength=900).pack(anchor="w",
                                                                                             pady=(6, 8))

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
                       last_backup_iso=self.app.settings.data.get("last_backup_iso", ""), statements_exported=exported)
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
        self.v_hidden.set(("Hidden while locked by the PIN: " + "; ".join(hidden) + ". Enter the PIN on any locked tab "
                           "to see them here too.") if hidden else "")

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

    def open_selected(self) -> None:
        sel = self.tree.selection()
        it = self.items.get(sel[0]) if sel else None
        if it is None:
            return
        if it.tab == "backup":
            self.app.open_backup()
        elif it.tab == "year_end":
            self.app.year_end()
        else:
            tab = next((t for t in self.app.lockable_tabs if t.pin_key == it.tab), None)
            if tab is not None and self.app.tab_shown(tab):
                self.app.nb.select(tab)
        self.refresh()
