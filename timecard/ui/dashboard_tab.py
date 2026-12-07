"""Dashboard tab (1.7): revenue, costs and profit over a day, week, month or the year, and who worked. Locked by
the PIN by default (it shows how the business is doing). Figures come from dashboard.py; charts from charts.py."""
from __future__ import annotations

import tkinter as tk
from datetime import date
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from .. import calc, dashboard, esttax, reports, sales, taxpack
from .charts import ColumnChart, RowChart
from .common import FlowFrame, fmt_hours, fmt_money, open_file, scroll_page, style_tree
from .dialogs import PeriodDialog
from .pin import PinLockable

if TYPE_CHECKING:
    from .app import App

MONEY_COLS = (("period", "Period", 150, "w"), ("revenue", "Revenue", 110, "e"), ("expenses", "Expenses", 110, "e"),
              ("payroll", "Payroll", 110, "e"), ("profit", "Profit", 110, "e"), ("tax", "Sales tax collected", 140, "e"),
              ("count", "Sales", 70, "e"))
PEOPLE_COLS = (("name", "Employee", 200, "w"), ("days", "Days worked", 100, "e"), ("hours", "Hours worked", 110, "e"),
               ("off", "PTO / Holiday", 110, "e"), ("sick", "Sick", 70, "e"), ("unpaid", "Unpaid leave", 100, "e"),
               ("noshow", "No call no show", 120, "e"), ("missed", "Missed days", 100, "e"),
               ("full", "Full weeks", 120, "e"), ("avg", "Avg hrs / week", 110, "e"), ("target", "Full week", 80, "e"))


def _table(parent, cols, height: int) -> ttk.Treeview:
    tree = ttk.Treeview(parent, columns=[c[0] for c in cols], show="headings", height=height, selectmode="none")
    for c, h, w, a in cols:
        tree.heading(c, text=h)
        tree.column(c, width=w, anchor=a, stretch=(c in ("period", "name")))
    style_tree(tree)
    return tree


class DashboardTab(PinLockable, ttk.Frame):
    pin_key = "dashboard"
    pin_what = "The dashboard"
    pin_purpose = "see the dashboard"
    pin_locked_by_default = True

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        self.anchor: date | None = None
        # filters: one row above the charts, shared by both pages
        bar = FlowFrame(self, gap=16)
        bar.pack(fill="x")
        g = bar.group()
        ttk.Label(g, text="Show").pack(side="left", padx=(0, 6))
        self.v_range = tk.StringVar(value="Month")
        for kind in dashboard.RANGES:
            ttk.Radiobutton(g, text=kind, value=kind, variable=self.v_range, style="Toolbutton",
                            command=self.refresh).pack(side="left", padx=1)
        g = bar.group()
        ttk.Button(g, text="◀", width=3, command=lambda: self.move(-1)).pack(side="left")
        self.v_label = tk.StringVar()
        ttk.Label(g, textvariable=self.v_label, style="Section.TLabel", width=24, anchor="center").pack(
            side="left", padx=6)
        ttk.Button(g, text="▶", width=3, command=lambda: self.move(1)).pack(side="left")
        ttk.Button(g, text="Today", command=self.go_today).pack(side="left", padx=(8, 0))
        g = bar.group()
        reports_btn = ttk.Menubutton(g, text="Reports")   # the button draws its own arrow
        menu = tk.Menu(reports_btn, tearoff=0)
        menu.add_command(label="Profit & Loss…", command=self.profit_loss)
        menu.add_command(label="Spending…", command=self.spending)
        menu.add_command(label="Sales…", command=self.sales_report)
        menu.add_separator()
        menu.add_command(label="Estimated Tax", command=self.estimated_tax)
        menu.add_command(label="1099 Reference Sheet", command=self.sheet_1099)
        menu.add_command(label="Tax Pack…", command=self.tax_pack)
        reports_btn["menu"] = menu
        reports_btn.pack(side="left")

        self.views = ttk.Notebook(self)
        self.views.pack(fill="both", expand=True, pady=(8, 0))
        self.views.bind("<<NotebookTabChanged>>", lambda e: self.refresh())
        money_page = ttk.Frame(self.views, padding=4)
        people_page = ttk.Frame(self.views, padding=4)
        self.views.add(money_page, text="  Revenue  ")
        self.views.add(people_page, text="  Employees  ")

        # ---- revenue
        mp = scroll_page(money_page)
        self.tiles = FlowFrame(mp, gap=10)
        self.tiles.pack(fill="x", pady=(0, 8))
        self.v_tile: dict[str, tk.StringVar] = {}
        self.v_tile_label: dict[str, tk.StringVar] = {}
        for key, label in (("revenue", "Revenue (before tax)"), ("expenses", "Expenses"), ("payroll", "Payroll"),
                           ("profit", "Profit"), ("tax", "Sales tax collected"), ("count", "Sales")):
            box = ttk.Frame(self.tiles.group(), style="Card.TFrame", padding=(14, 8))
            box.pack()
            self.v_tile_label[key] = tk.StringVar(value=label)
            self.v_tile[key] = tk.StringVar(value="")
            ttk.Label(box, textvariable=self.v_tile_label[key], style="CardMuted.TLabel").pack(anchor="w")
            ttk.Label(box, textvariable=self.v_tile[key], style="CardBig.TLabel", width=11).pack(anchor="w")
        self.chart = ColumnChart(mp, ("Revenue", "Expenses", "Payroll"), bars=((0,), (1, 2)))
        self.chart.empty_text = "No sales, expenses or paychecks in this range."
        self.chart.pack(fill="both", expand=True)
        ttk.Label(mp, text="Each period: Revenue on the left; Expenses with Payroll stacked on top on the right. The gap "
                  "between them is the profit. Hover over a period for its figures.", style="Muted.TLabel",
                  wraplength=900).pack(anchor="w", pady=(4, 6))
        self.money_tree = _table(mp, MONEY_COLS, 6)
        self.money_tree.pack(fill="x")

        # ---- employees
        pp = scroll_page(people_page)
        ttk.Label(pp, text="Hours worked", style="Section.TLabel").pack(anchor="w")
        self.people_chart = RowChart(pp)
        self.people_chart.empty_text = "No hours on the Time Card in this range."
        self.people_chart.pack(fill="x", pady=(4, 8))
        self.people_tree = _table(pp, PEOPLE_COLS, 8)
        self.people_tree.pack(fill="both", expand=True)
        ttk.Label(pp, text="Days worked = days with hours worked. Missed days = Sick + Unpaid leave + No call no show "
                  "(PTO, Holidays and days the shop was closed aren't missed days). Full weeks: whole workweeks that "
                  "are over, with at least the person's Full week hours worked (Employees tab; 36 unless changed). "
                  "Weeks with nothing on their time card don't count.", style="Muted.TLabel",
                  wraplength=900).pack(anchor="w", pady=(4, 0))

    @property
    def book(self):
        return self.app.book

    # ----- filters
    def _anchor(self) -> date:
        if self.anchor is None or self.anchor.year != self.book.company.year:
            self.anchor = dashboard.anchor_date(self.book)
        return self.anchor

    def move(self, n: int) -> None:
        if self.book is None or self.locked:
            return
        self.anchor = dashboard.step(self.v_range.get(), self._anchor(), n, self.book)
        self.refresh()

    def go_today(self) -> None:
        if self.book is None or self.locked:
            return
        self.anchor = dashboard.anchor_date(self.book)
        self.refresh()

    # ----- drawing
    def on_pin_unlock(self, quiet: bool) -> None:
        self.refresh()
        super().on_pin_unlock(quiet)

    def on_pin_lock(self) -> None:   # nothing of it stays behind the lock screen
        self.money_tree.delete(*self.money_tree.get_children())
        self.people_tree.delete(*self.people_tree.get_children())
        for v in self.v_tile.values():
            v.set("")
        self.chart.set_data([], lambda i: [])
        self.people_chart.set_data([], lambda i: [])

    def refresh(self) -> None:
        if self.book is None or self.locked:
            return
        kind = self.v_range.get()
        start, end = dashboard.range_for(kind, self._anchor(), self.book)
        self.v_label.set(dashboard.range_label(kind, start, end))
        if self.views.index(self.views.select()) == 0:
            self._show_money(kind, start, end)
        else:
            self._show_people(start, end)

    def _show_money(self, kind: str, start: date, end: date) -> None:
        tot = dashboard.money_between(self.book, start, end)
        for key, val in (("revenue", fmt_money(tot.revenue)), ("expenses", fmt_money(tot.expenses)),
                         ("payroll", fmt_money(tot.payroll)), ("tax", fmt_money(tot.sales_tax)),
                         ("count", str(tot.sales_count))):
            self.v_tile[key].set(val)
        self.v_tile_label["profit"].set("Profit" if tot.profit >= 0 else "Loss")
        self.v_tile["profit"].set(fmt_money(abs(tot.profit)))
        bars = dashboard.bars(self.book, kind, self._anchor())

        def tip(i: int) -> list[str]:
            b = bars[i]
            when = f"{b.start:%B %Y}" if kind == "Year" else f"{b.start:%a %m/%d/%Y}"
            return [when, f"Revenue: {fmt_money(b.revenue)}", f"Expenses: {fmt_money(b.expenses)}",
                    f"Payroll: {fmt_money(b.payroll)}",
                    f"{'Profit' if b.profit >= 0 else 'Loss'}: {fmt_money(abs(b.profit))}"]
        self.chart.set_data([(b.label, [b.revenue, b.expenses, b.payroll]) for b in bars], tip)
        t = self.money_tree
        t.delete(*t.get_children())
        for b in bars:
            if b.revenue or b.costs or b.sales_tax:
                when = f"{b.start:%B}" if kind == "Year" else f"{b.start:%a %m/%d}"
                t.insert("", "end", values=(when, fmt_money(b.revenue), fmt_money(b.expenses), fmt_money(b.payroll),
                                            fmt_money(b.profit), fmt_money(b.sales_tax), b.sales_count))
        t.insert("", "end", tags=("total",), values=(
            "Total" if kind != "Day" else f"{start:%a %m/%d} (this day)", fmt_money(tot.revenue),
            fmt_money(tot.expenses), fmt_money(tot.payroll), fmt_money(tot.profit), fmt_money(tot.sales_tax),
            tot.sales_count))

    def _show_people(self, start: date, end: date) -> None:
        rows = dashboard.people(self.book, start, end)

        def tip(i: int) -> list[str]:
            r = rows[i]
            full = f"{r.full_weeks} of {r.weeks} ({r.full_pct}%)" if r.weeks else "no finished weeks"
            return [r.name, f"Days worked: {r.days_worked}", f"Hours worked: {fmt_hours(r.hours)}",
                    f"Missed days: {r.missed_days}", f"Full weeks ({fmt_hours(r.full_week_hours)} h+): {full}",
                    f"Average a week: {fmt_hours(r.avg_week_hours)} h"]
        self.people_chart.set_data([(r.name, float(r.hours), fmt_hours(r.hours)) for r in rows], tip)
        t = self.people_tree
        t.delete(*t.get_children())
        for r in rows:
            t.insert("", "end", values=(r.name, r.days_worked, fmt_hours(r.hours), r.time_off_days or "",
                                        r.missed.get("Sick", "") or "", r.missed.get(calc.UNPAID_LEAVE, "") or "",
                                        r.missed.get(calc.NO_SHOW, "") or "", r.missed_days or "",
                                        f"{r.full_weeks} of {r.weeks} ({r.full_pct}%)" if r.weeks else "",
                                        fmt_hours(r.avg_week_hours) if r.weeks else "", fmt_hours(r.full_week_hours)))

    def profit_loss(self) -> None:
        """The profit & loss PDF for a month, quarter or the year (reports.py)."""
        self._report("Profit & Loss", "Profit & loss", "Profit and Loss", reports.render_profit_loss)

    def spending(self) -> None:
        """Spending by category, vendor and month as a PDF (reports.py, 1.9)."""
        self._report("Spending", "Spending", "Spending", reports.render_spending)

    def sales_report(self) -> None:
        """Sales by month, customer and how they paid as a PDF (reports.py, 1.9)."""
        self._report("Sales", "Sales", "Sales", reports.render_sales_report)

    def estimated_tax(self) -> None:
        """This year's quarterly estimated tax as a PDF (esttax.py, 1.9). Rates are set in Company Settings (Pay);
        payments are Accounts > Money Out entries of kind "Estimated tax"."""
        book = self.book
        if book is None or self.locked:
            return
        if self.app.company_tab.locked:
            messagebox.showinfo("Estimated Tax", "The estimate shows your household's income and tax from Company "
                                "Settings. Enter the PIN on a locked tab first, then try again.", parent=self)
            return
        out = self.app.output_path(f"Estimated Tax {book.company.year}.pdf")
        if out is None:
            return
        open_file(esttax.render(book, out))
        self.app.status(f"Estimated tax saved: {out.name}")

    def sheet_1099(self) -> None:
        """Who may need a 1099-NEC this year, as a PDF (taxpack.py, 1.9). It shows what contractors were paid, so
        it needs the Employees tab unlocked."""
        book = self.book
        if book is None or self.locked:
            return
        if self.app.employees_tab.locked:
            messagebox.showinfo("1099 Reference Sheet", "The sheet shows what each contractor was paid. Unlock the "
                                "Employees tab first, then try again.", parent=self)
            return
        out = self.app.output_path(f"1099 Reference Sheet {book.company.year}.pdf")
        if out is None:
            return
        open_file(taxpack.render_1099_sheet(book, out))
        self.app.status(f"1099 reference sheet saved: {out.name}")

    def tax_pack(self) -> None:
        """The year's folder for a tax professional (taxpack.py, 1.9), then open it. Annual statements show what
        each person was paid, so they're only included while the Employees tab is unlocked."""
        book = self.book
        if book is None or self.locked:
            return
        folder = self.app.output_dir()
        if folder is None:
            return
        with_statements = not self.app.employees_tab.locked
        with_assets = not self.app.assets_tab.locked
        with_estimate = not self.app.company_tab.locked
        assets_note = ("" if with_assets or not book.assets else
                       "\n\nThe equipment and assets list is left out while the Assets tab is locked; unlock it "
                       "first to include it.")
        if not with_estimate:
            assets_note += ("\n\nThe estimated tax is left out while Company Settings is locked (it shows your "
                            "household's income); enter the PIN first to include it.")
        if not messagebox.askokcancel(
                "Tax Pack",
                f"Make the {book.company.year} tax pack for your tax professional?\n\n"
                f"A folder \"{taxpack.folder_name(book)}\" in the output folder with a summary, Profit & Loss, "
                "Spending and Sales reports and an Excel workbook"
                + (", and the annual statements." if with_statements else
                   ".\n\nThe annual statements and contractors' 1099 amounts are left out while the Employees tab "
                   "is locked; unlock it first to include them.")
                + assets_note + "\n\nMaking it again replaces the files in that folder.", parent=self):
            return
        try:
            files = taxpack.export(book, folder, include_statements=with_statements, include_assets=with_assets,
                                   include_estimate=with_estimate)
        except PermissionError:
            messagebox.showerror("Tax Pack", "A file in the tax pack folder is open in another program. Close it "
                                 "and try again.", parent=self)
            return
        pack = taxpack.build(book, contractors=with_statements)
        if pack.to_finish:
            messagebox.showinfo("Tax Pack", "The tax pack is ready. Before handing it over:\n\n"
                                + "\n\n".join("• " + t for t in pack.to_finish), parent=self)
        open_file(files[0].parent)
        self.app.status(f"Tax pack saved: {files[0].parent.name} ({len(files)} files)")

    def _report(self, title: str, what: str, file_name: str, render) -> None:
        """Ask for a month, quarter or the year, save the report PDF to the output folder and open it."""
        book = self.book
        if book is None or self.locked:
            return
        pick = PeriodDialog(self, book.company.year, title,
                            what + " for {year}: a month, a quarter or the whole year:").show()
        if pick is None:
            return
        kind, n = pick
        out = self.app.output_path(f"{file_name} {sales.period_name(book.company.year, kind, n)}.pdf")
        if out is None:
            return
        open_file(render(book, out, kind, n))
        self.app.status(f"{what} saved: {out.name}")
