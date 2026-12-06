"""Reports for a month, a quarter or the year: profit & loss (1.8), spending by category and vendor, and sales by
month, customer and payment (1.9).

Profit & loss: what the business took in, spent and paid people.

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

Spending and sales (1.9) use the same rules, so their totals are the P&L's expenses and income:

  * spending: approved expenses, less the "Sales tax" category (also a split's tax part), by category, by vendor
    (the Vendors list's name when the expense is linked to it or its name matches; "(no vendor)" when blank) and,
    for a quarter or the year, by month
  * sales: before tax, with sales tax collected beside it, by month, by customer (same name in any case or spacing
    is one customer; "(no name)" when blank) and by how they paid
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from .calc import ZERO
from . import dashboard, expenses as expenses_mod, sales, vendors as vendors_mod
from .models import Expense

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


def spent_parts(book: "TimecardBook", start: date, end: date) -> list[tuple[Expense, str, Decimal]]:
    """(expense, category, amount) for every part of an expense that counts as spending from start to end: approved
    (drafts aren't reviewed yet), not paid to the state for sales tax (never income), blank category = "Other"."""
    out = []
    for e in book.expenses:
        if e.status == "Draft" or not start <= e.expense_date <= end:
            continue
        for cat, amount in expenses_mod.parts(e):
            if cat.strip().lower() != sales.TAX_CATEGORY.lower() and amount:
                out.append((e, cat or "Other", amount))
    return out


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
    for _e, cat, amount in spent_parts(book, start, end):
        cats[cat] = cats.get(cat, ZERO) + amount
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


# --------------------------------------------------------------------------- 1.9: spending and sales

NO_VENDOR = "(no vendor)"
NO_CUSTOMER = "(no name)"


@dataclass
class Line:
    """One row of a spending or sales table."""
    name: str
    amount: Decimal = ZERO             # spent, or sales before tax
    count: int = 0                     # expenses or sales
    sales_tax: Decimal = ZERO          # sales: tax collected (not income)
    last: date | None = None           # the latest expense or sale in the row
    detail: str = ""                   # by vendor: the category most of it went to


def _by_amount(lines) -> list[Line]:
    return sorted((ln for ln in lines if ln.amount or ln.count), key=lambda ln: (-ln.amount, ln.name.lower()))


def _months(year: int, start: date, end: date) -> list[tuple[str, date, date]]:
    return [(sales.MONTHS[m - 1], *sales.period_range(year, "Month", m)) for m in range(start.month, end.month + 1)]


def _key(name: str) -> str:
    return " ".join(name.split()).lower()


@dataclass
class Spending:
    year: int
    name: str
    start: date
    end: date
    count: int = 0                     # expenses counted (a split expense once)
    categories: list[Line] = field(default_factory=list)   # largest first
    vendors: list[Line] = field(default_factory=list)      # largest first
    months: list[Line] = field(default_factory=list)       # a quarter's or year's months, in order

    @property
    def total(self) -> Decimal:
        return sum((ln.amount for ln in self.categories), ZERO)


def vendor_name(book: "TimecardBook", e: Expense) -> str:
    """The name spending is grouped under: the Vendors list's, else the name typed on the expense."""
    v = book.vendors.get(e.vendor_id) or vendors_mod.find_vendor(book.vendors, e.vendor)
    return v.name if v else (" ".join(e.vendor.split()) or NO_VENDOR)


def spending(book: "TimecardBook", kind: str, n: int) -> Spending:
    """Spending for month n (1-12), quarter n (1-4) or the year (kind = sales.PERIODS); total = the P&L's expenses."""
    year = book.company.year
    start, end = sales.period_range(year, kind, n)
    r = Spending(year, sales.period_name(year, kind, n), start, end)
    parts = spent_parts(book, start, end)
    cats: dict[str, Line] = {}
    vends: dict[str, Line] = {}
    vend_cats: dict[str, dict[str, Decimal]] = {}
    seen_cat: set[tuple[str, str]] = set()
    seen_vend: set[str] = set()
    for e, cat, amount in parts:
        c = cats.setdefault(cat, Line(cat))
        c.amount += amount
        if (cat, e.expense_id) not in seen_cat:   # an expense split twice into one category counts once
            seen_cat.add((cat, e.expense_id))
            c.count += 1
        c.last = max(c.last or e.expense_date, e.expense_date)
        name = vendor_name(book, e)
        v = vends.setdefault(_key(name), Line(name))
        v.amount += amount
        if e.expense_id not in seen_vend:
            seen_vend.add(e.expense_id)
            v.count += 1
        v.last = max(v.last or e.expense_date, e.expense_date)
        vc = vend_cats.setdefault(_key(name), {})
        vc[cat] = vc.get(cat, ZERO) + amount
    for k, v in vends.items():
        v.detail = min(vend_cats[k].items(), key=lambda ca: (-ca[1], ca[0].lower()))[0]
    r.count = len(seen_vend)
    r.categories, r.vendors = _by_amount(cats.values()), _by_amount(vends.values())
    if kind != "Month":
        for label, m_start, m_end in _months(year, start, end):
            month = [p for p in parts if m_start <= p[0].expense_date <= m_end]
            r.months.append(Line(label, sum((a for _e, _c, a in month), ZERO),
                                 len({e.expense_id for e, _c, _a in month})))
    return r


@dataclass
class SalesReport:
    year: int
    name: str
    start: date
    end: date
    income: Decimal = ZERO             # before tax: the P&L's income
    sales_tax: Decimal = ZERO
    count: int = 0
    months: list[Line] = field(default_factory=list)       # a quarter's or year's months, in order
    customers: list[Line] = field(default_factory=list)    # largest first
    paid_by: list[Line] = field(default_factory=list)      # Card, Cash, Check, Other, then anything else

    @property
    def total(self) -> Decimal:
        return self.income + self.sales_tax


def sales_report(book: "TimecardBook", kind: str, n: int) -> SalesReport:
    """Sales for month n (1-12), quarter n (1-4) or the year (kind = sales.PERIODS); income = the P&L's income."""
    year = book.company.year
    start, end = sales.period_range(year, kind, n)
    r = SalesReport(year, sales.period_name(year, kind, n), start, end)
    rows = sorted((s for s in book.sales if start <= s.sale_date <= end), key=lambda s: (s.sale_date, s.sale_id))
    customers: dict[str, Line] = {}
    paid: dict[str, Line] = {p: Line(p) for p in sales.PAID_BY}
    for s in rows:
        r.income += s.amount
        r.sales_tax += s.sales_tax
        r.count += 1
        name = " ".join(s.customer.split()) or NO_CUSTOMER
        how = s.paid_by or "Other"
        for line in (customers.setdefault(_key(name), Line(name)), paid.setdefault(how, Line(how))):
            line.amount += s.amount
            line.sales_tax += s.sales_tax
            line.count += 1
            line.last = s.sale_date
    r.customers = _by_amount(customers.values())
    r.paid_by = [ln for ln in paid.values() if ln.count]
    if kind != "Month":
        for label, m_start, m_end in _months(year, start, end):
            line = Line(label)
            for s in rows:
                if m_start <= s.sale_date <= m_end:
                    line.amount += s.amount
                    line.sales_tax += s.sales_tax
                    line.count += 1
                    line.last = s.sale_date
            r.months.append(line)
    return r


def render_story(book: "TimecardBook", out_path: str | Path, title: str, start: date, end: date, story: list) -> Path:
    from . import checks as ck
    out = ck._prep_out(out_path)
    doc = ck._doc(out, _letter(), title)
    hdr = ck._header_fn(book.company, title, f"{ck._date(start)} - {ck._date(end)}", ck._logo(book, "reports"))
    doc.build(story, onFirstPage=hdr, onLaterPages=hdr,
              canvasmaker=ck._canvasmaker(f"Printed {ck._date(date.today())}"))
    return out


def _letter():
    from reportlab.lib.pagesizes import letter
    return letter


def pdf_table(book: "TimecardBook", rows: list[list], widths: list[float], text_cols: int = 1, total_row: bool = True):
    """A report table: brand-coloured header, the first `text_cols` columns left and the numbers after them right,
    and (unless not `total_row`) a bold total row."""
    from reportlab.lib.units import inch
    from reportlab.platypus import Table, TableStyle

    from . import checks as ck
    t = Table(rows, colWidths=[w * inch for w in widths], repeatRows=1)
    extra = [("ALIGN", (text_cols, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    if total_row:
        extra += [("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9), ("LINEABOVE", (0, -1), (-1, -1), 0.8, ck.INK)]
    t.setStyle(TableStyle(ck._table_style(book.company) + extra))
    return t


def pdf_styles():
    from reportlab.lib.styles import ParagraphStyle

    from . import checks as ck
    head = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=10, leading=13, spaceBefore=6, spaceAfter=3)
    note = ParagraphStyle("note", fontName="Helvetica", fontSize=8, leading=10, textColor=ck.GREY)
    return head, note


def pdf_cell(text: str, grey: bool = False):
    """A vendor or customer name in a table cell: wraps when long; & < > shown as typed (A&B Auto)."""
    from html import escape

    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph

    from . import checks as ck
    style = ParagraphStyle("cell", fontName="Helvetica", fontSize=9, leading=11, textColor=ck.GREY if grey else ck.INK)
    return Paragraph(escape(text), style)


def _share(part: Decimal, whole: Decimal) -> str:
    return f"{part / whole * 100:.0f}%" if whole else ""


def render_spending(book: "TimecardBook", out_path: str | Path, kind: str, n: int) -> Path:
    """Spending by category, by vendor and (quarter or year) by month, as a PDF."""
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer

    from . import checks as ck
    r = spending(book, kind, n)
    m, d = ck._money, ck._date
    head, note = pdf_styles()
    plural = lambda k: f"{k} expense{'s' * (k != 1)}"
    story = [Paragraph(f"Total spent: {m(r.total)} ({plural(r.count)})", head), Spacer(1, 0.1 * inch),
             Paragraph("By category", head)]
    rows = [["Category", "Expenses", "Amount", "Share"]]
    rows += [[pdf_cell(c.name), c.count, m(c.amount), _share(c.amount, r.total)] for c in r.categories]
    if not r.categories:
        rows.append(["No expenses recorded", "", "", ""])
    rows.append(["Total", r.count, m(r.total), ""])
    story.append(pdf_table(book, rows, [3.8, 0.9, 1.3, 0.7]))

    story += [Spacer(1, 0.2 * inch), Paragraph("By vendor", head)]
    rows = [["Vendor", "Mostly", "Expenses", "Last paid", "Amount", "Share"]]
    rows += [[pdf_cell(v.name), pdf_cell(v.detail), v.count, d(v.last),
              m(v.amount), _share(v.amount, r.total)] for v in r.vendors]
    if not r.vendors:
        rows.append(["No expenses recorded", "", "", "", "", ""])
    rows.append(["Total", "", r.count, "", m(r.total), ""])
    story.append(pdf_table(book, rows, [2.3, 1.4, 0.7, 0.9, 1.1, 0.6], text_cols=2))

    if r.months:
        story += [Spacer(1, 0.2 * inch), Paragraph("By month", head)]
        rows = [["Month", "Expenses", "Amount"]] + [[mo.name, mo.count, m(mo.amount)] for mo in r.months]
        rows.append(["Total", r.count, m(r.total)])
        story.append(pdf_table(book, rows, [3.0, 1.2, 1.5]))

    story += [Spacer(1, 0.2 * inch), Paragraph(
        "Approved expenses on the day they were paid, the same as Profit &amp; Loss. Drafts (scans not reviewed yet) "
        "and sales tax paid to the state aren't counted; a split expense counts in each of its categories. Paychecks "
        "aren't here; vendor checks are, as expenses.", note)]
    return render_story(book, out_path, f"Spending  {r.name}", r.start, r.end, story)


def render_sales_report(book: "TimecardBook", out_path: str | Path, kind: str, n: int) -> Path:
    """Sales by month (quarter or year), by customer and by how they paid, as a PDF."""
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer

    from . import checks as ck
    r = sales_report(book, kind, n)
    m, d = ck._money, ck._date
    head, note = pdf_styles()
    story = [Paragraph(f"Sales before tax: {m(r.income)} ({r.count} sale{'s' * (r.count != 1)}); "
                       f"sales tax collected {m(r.sales_tax)}", head), Spacer(1, 0.1 * inch)]
    cols = ["Sales", "Before tax", "Sales tax", "Total"]

    def nums(ln: Line) -> list:
        return [ln.count, m(ln.amount), m(ln.sales_tax), m(ln.amount + ln.sales_tax)]

    total = ["Total", r.count, m(r.income), m(r.sales_tax), m(r.total)]
    if r.months:
        story.append(Paragraph("By month", head))
        rows = [["Month"] + cols] + [[mo.name] + nums(mo) for mo in r.months] + [total]
        story += [pdf_table(book, rows, [2.2, 0.8, 1.3, 1.1, 1.3]), Spacer(1, 0.2 * inch)]

    story.append(Paragraph("By customer", head))
    rows = [["Customer", "Last sale"] + cols]
    rows += [[pdf_cell(c.name), d(c.last)] + nums(c)
             for c in r.customers]
    if not r.customers:
        rows.append(["No sales recorded", "", "", "", "", ""])
    rows.append([total[0], ""] + total[1:])
    story += [pdf_table(book, rows, [2.2, 0.9, 0.6, 1.1, 0.9, 1.1]), Spacer(1, 0.2 * inch)]

    story.append(Paragraph("By how they paid", head))
    rows = [["Paid by"] + cols + ["Share"]]
    rows += [[p.name] + nums(p) + [_share(p.amount, r.income)] for p in r.paid_by]
    if not r.paid_by:
        rows.append(["No sales recorded", "", "", "", "", ""])
    rows.append(total + [""])
    story.append(pdf_table(book, rows, [2.0, 0.8, 1.2, 1.0, 1.2, 0.6]))

    story += [Spacer(1, 0.2 * inch), Paragraph(
        "Sales on the day of the sale, the same as Profit &amp; Loss. Before tax is income; the sales tax collected "
        "is owed to the state, so it isn't. Customers with the same name in any capitals or spacing are added "
        "together.", note)]
    return render_story(book, out_path, f"Sales  {r.name}", r.start, r.end, story)
