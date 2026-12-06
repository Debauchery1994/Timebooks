"""Profit & loss (1.8): what the business took in, spent and paid people over a month, a quarter or the year.

The first of the reports for a tax professional. Same rules as the Dashboard (dashboard.money_between), so the two
always agree:

  * income = sales before tax (Sales tab); the sales tax collected is the state's money: shown, not counted
  * expenses = approved expenses by category (drafts don't count); what was paid to the state for sales tax
    ("Sales tax" category) is left out, as it was never income
  * payroll = gross pay on the checks written, by check date (voided checks don't count). Paychecks aren't expenses,
    so nothing is counted twice; vendor checks are already expenses
  * profit = income - expenses - payroll (cash basis, like the rest of the books)
  * owner draws, contributions, loans and transfers (Accounts > Money In / Out) aren't income or costs
  * a quarter or the year also gets a month-by-month table
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from .calc import ZERO
from . import dashboard, expenses as expenses_mod, sales

if TYPE_CHECKING:
    from .storage import TimecardBook


@dataclass
class ProfitLoss:
    year: int
    name: str
    start: date
    end: date
    income: Decimal = ZERO
    sales_count: int = 0
    sales_tax: Decimal = ZERO
    categories: list[tuple[str, Decimal]] = field(default_factory=list)   # largest first
    payroll: Decimal = ZERO
    months: list[dashboard.Money] = field(default_factory=list)          # a quarter's or year's months

    @property
    def expenses(self) -> Decimal:
        return sum((a for _c, a in self.categories), ZERO)

    @property
    def profit(self) -> Decimal:
        return self.income - self.expenses - self.payroll


def profit_loss(book: "TimecardBook", kind: str, n: int) -> ProfitLoss:
    """The P&L for month n (1-12), quarter n (1-4) or the workbook's year (kind = sales.PERIODS)."""
    year = book.company.year
    start, end = sales.period_range(year, kind, n)
    r = ProfitLoss(year, sales.period_name(year, kind, n), start, end)
    for s in book.sales:
        if start <= s.sale_date <= end:
            r.income += s.amount
            r.sales_tax += s.sales_tax
            r.sales_count += 1
    cats: dict[str, Decimal] = {}
    for e in book.expenses:
        if e.status == "Draft" or not start <= e.expense_date <= end:
            continue
        for cat, amount in expenses_mod.parts(e):
            if cat.strip().lower() != sales.TAX_CATEGORY.lower():
                cats[cat or "Other"] = cats.get(cat or "Other", ZERO) + amount
    r.categories = sorted(((c, a) for c, a in cats.items() if a), key=lambda ca: (-ca[1], ca[0].lower()))
    for p in book.payroll:
        if not p.voided and start <= p.check_date <= end:
            r.payroll += p.gross_pay
    if kind != "Month":
        r.months = [dashboard.money_between(book, *sales.period_range(year, "Month", m), sales.MONTHS[m - 1])
                    for m in range(start.month, end.month + 1)]
    return r


def render_profit_loss(book: "TimecardBook", out_path: str | Path, kind: str, n: int) -> Path:
    """The P&L as a PDF (company header and branding, like the sales tax report)."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    from . import checks as ck
    r = profit_loss(book, kind, n)
    m = ck._money
    style = ck._table_style(book.company)
    bold = ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9)
    head = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=10, leading=13, spaceBefore=6, spaceAfter=3)
    note = ParagraphStyle("note", fontName="Helvetica", fontSize=8, leading=10, textColor=ck.GREY)

    summary = [["", "Amount"],
               [f"Income: sales before tax ({r.sales_count} receipt{'s' * (r.sales_count != 1)})", m(r.income)],
               ["Expenses", m(r.expenses)], ["Payroll (gross pay on checks written)", m(r.payroll)],
               ["Profit" if r.profit >= 0 else "Loss", m(abs(r.profit))]]
    st = Table(summary, colWidths=[5.0 * inch, 1.5 * inch])
    st.setStyle(TableStyle(style + [("ALIGN", (1, 0), (1, -1), "RIGHT"), bold,
                                    ("LINEABOVE", (0, -1), (-1, -1), 0.8, ck.INK)]))
    story = [st, Spacer(1, 0.2 * inch), Paragraph("Expenses by category", head)]

    cat_rows = [["Category", "Amount", "Share"]]
    for cat, amount in r.categories:
        share = f"{amount / r.expenses * 100:.0f}%" if r.expenses else ""
        cat_rows.append([cat, m(amount), share])
    if not r.categories:
        cat_rows.append(["No expenses recorded", "", ""])
    cat_rows.append(["Total expenses", m(r.expenses), ""])
    ct = Table(cat_rows, colWidths=[4.3 * inch, 1.5 * inch, 0.7 * inch], repeatRows=1)
    ct.setStyle(TableStyle(style + [("ALIGN", (1, 0), (-1, -1), "RIGHT"), bold]))
    story.append(ct)

    if r.months:
        story += [Spacer(1, 0.2 * inch), Paragraph("By month", head)]
        rows = [["Month", "Income", "Expenses", "Payroll", "Profit"]]
        rows += [[mo.label, m(mo.revenue), m(mo.expenses), m(mo.payroll), m(mo.profit)] for mo in r.months]
        rows.append(["Total", m(r.income), m(r.expenses), m(r.payroll), m(r.profit)])
        mt = Table(rows, colWidths=[1.7 * inch] + [1.2 * inch] * 4, repeatRows=1)
        mt.setStyle(TableStyle(style + [("ALIGN", (1, 0), (-1, -1), "RIGHT"), bold]))
        story.append(mt)

    story += [Spacer(1, 0.2 * inch), Paragraph(
        f"Cash basis: money counts on the day it was received or paid. Sales tax collected ({m(r.sales_tax)}) is owed "
        f"to the state, so it isn't income, and sales tax paid to the state isn't an expense. Owner draws, "
        "contributions, loans and transfers aren't counted. Check the figures with your tax professional.", note)]
    out = ck._prep_out(out_path)
    title = f"Profit & Loss  {r.name}"
    doc = ck._doc(out, letter, title)
    hdr = ck._header_fn(book.company, title, f"{ck._date(r.start)} - {ck._date(r.end)}", ck._logo(book, "reports"))
    doc.build(story, onFirstPage=hdr, onLaterPages=hdr,
              canvasmaker=ck._canvasmaker(f"Printed {ck._date(date.today())}"))
    return out
