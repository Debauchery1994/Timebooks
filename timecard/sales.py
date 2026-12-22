"""Sales (1.6): the shop's customer receipts and the sales tax report.

The shop's billing software makes the customer receipts, and those are its only sales, so this is where they go:
typed in one at a time or as a day's / month's total (an import from the billing software's PDF comes later). Each
receipt number is kept once, so the same receipt can't be counted twice.

  * sales tax collected is owed to the state, not income; what's paid to the state is an expense in the
    "Sales tax" category (TAX_CATEGORY), which the report sets against what was collected
  * repair orders (Repair Orders tab) are for book hours and job cost; their tax isn't counted here
  * sales don't change account balances: card and cash takings reach the bank as deposits under Money In / Out
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from .calc import ZERO
from . import calc
from . import expenses as expenses_mod
from .models import Expense, Sale, next_id

if TYPE_CHECKING:
    from .storage import TimecardBook

PAID_BY = ("Card", "Cash", "Check", "Other")
TAX_CATEGORY = "Sales tax"
PERIODS = ("Month", "Quarter", "Year")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")


def next_sale_id(items: list[Sale]) -> str:
    return next_id("S", (s.sale_id for s in items), 5)


def add_sale(items: list[Sale], s: Sale) -> Sale:
    """Put a new sale in the list. Its ID was picked when its form opened; if another sale took that one meanwhile (the
    receipt pop-up was minimized), it gets the next free one: two sales with one ID stop the Sales tab drawing."""
    if any(x.sale_id == s.sale_id for x in items):
        s.sale_id = next_sale_id(items)
    items.append(s)
    return s


def default_sale_date(year: int, today: date | None = None) -> date:
    """The date a new sale starts on: today when it's in the workbook's year, else Dec 31 of that year."""
    today = today or date.today()
    return today if today.year == year else date(year, 12, 31)


def card_total(total: Decimal, percent: float | Decimal) -> Decimal:
    """What the customer pays by card: the total plus the card fee, to the cent (1.7). Shown on "Save this sale?" so
    nobody has to work it out; the fee is never recorded (it isn't the shop's money)."""
    return calc.money(total * (1 + Decimal(str(percent or 0)) / 100))


def same_number(items: list[Sale], number: str, but: str = "") -> Sale | None:
    """The sale already recorded with this receipt number (not counting sale `but`), or None."""
    key = number.strip().lower()
    return next((s for s in items if key and s.number.strip().lower() == key and s.sale_id != but), None)


def taxable_or_default(amount: Decimal, tax: Decimal, taxable: Decimal | None) -> Decimal:
    """The taxed part of a sale; left blank, it's all of it when there's tax and none when there isn't."""
    if taxable is not None:
        return taxable
    return amount if tax > 0 else ZERO


def customers(book: "TimecardBook") -> list[str]:
    return sorted({s.customer for s in book.sales if s.customer}, key=str.lower)


def ensure_tax_category(book: "TimecardBook") -> None:
    """Add the "Sales tax" expense category (for what's paid to the state) when the workbook doesn't have it."""
    if not any(c.lower() == TAX_CATEGORY.lower() for c in book.categories):
        book.categories.append(TAX_CATEGORY)


def period_range(year: int, kind: str, n: int) -> tuple[date, date]:
    """(first day, last day) of month n (1-12), quarter n (1-4) or the year."""
    if kind == "Month":
        first, months = n, 1
    elif kind == "Quarter":
        first, months = 3 * n - 2, 3
    else:
        first, months = 1, 12
    last = first + months - 1
    end = date(year + 1, 1, 1) if last == 12 else date(year, last + 1, 1)
    return date(year, first, 1), date.fromordinal(end.toordinal() - 1)


def period_name(year: int, kind: str, n: int) -> str:
    if kind == "Month":
        return f"{MONTHS[n - 1]} {year}"
    if kind == "Quarter":
        return f"Q{n} {year} ({MONTHS[3 * n - 3][:3]}-{MONTHS[3 * n - 1][:3]})"
    return str(year)


def tax_paid(e: Expense) -> Decimal:
    """What this expense paid toward sales tax (its "Sales tax" part; drafts don't count)."""
    if e.status == "Draft":
        return ZERO
    return sum((a for c, a in expenses_mod.parts(e) if c.strip().lower() == TAX_CATEGORY.lower()), ZERO)


@dataclass
class MonthLine:
    month: int
    count: int = 0
    amount: Decimal = ZERO
    taxable: Decimal = ZERO
    tax: Decimal = ZERO

    @property
    def not_taxed(self) -> Decimal:
        return self.amount - self.taxable


@dataclass
class TaxReport:
    year: int
    name: str
    start: date
    end: date
    months: list[MonthLine]
    collected_ytd: Decimal                                   # Jan 1 to the end of the period
    payments: list[tuple[date, str, Decimal]] = field(default_factory=list)   # (date, paid to, amount) this year

    def total(self, attr: str) -> Decimal:
        return sum((getattr(m, attr) for m in self.months), ZERO)

    @property
    def count(self) -> int:
        return sum(m.count for m in self.months)

    @property
    def paid(self) -> Decimal:
        return sum((a for _d, _p, a in self.payments), ZERO)

    @property
    def still_owed(self) -> Decimal:
        return self.collected_ytd - self.paid


def tax_report(book: "TimecardBook", kind: str, n: int) -> TaxReport:
    """Sales and sales tax collected for the filing period (month n, quarter n or the year), by month, and the
    year so far: collected through the period's end against what's been paid to the state this year."""
    year = book.company.year
    start, end = period_range(year, kind, n)
    months = {m: MonthLine(m) for m in range(start.month, end.month + 1)}
    ytd = ZERO
    for s in book.sales:
        if s.sale_date.year == year and s.sale_date <= end:
            ytd += s.sales_tax
        if start <= s.sale_date <= end:
            line = months[s.sale_date.month]
            line.count += 1
            line.amount += s.amount
            line.taxable += s.taxable
            line.tax += s.sales_tax
    payments = sorted(((e.expense_date, e.vendor, tax_paid(e)) for e in book.expenses
                       if e.expense_date.year == year and tax_paid(e)), key=lambda p: p[0])
    return TaxReport(year, period_name(year, kind, n), start, end, list(months.values()), calc.money(ytd), payments)


def render_tax_report(book: "TimecardBook", out_path: str | Path, kind: str, n: int) -> Path:
    """The sales tax report as a PDF (company header and branding, like the check register)."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    from . import checks as ck
    r = tax_report(book, kind, n)
    m = ck._money
    data = [["Month", "Receipts", "Sales (before tax)", "Taxed", "Not taxed", "Sales tax collected"]]
    for line in r.months:
        data.append([MONTHS[line.month - 1], str(line.count), m(line.amount), m(line.taxable), m(line.not_taxed),
                     m(line.tax)])
    data.append(["Total", str(r.count), m(r.total("amount")), m(r.total("taxable")), m(r.total("not_taxed")),
                 m(r.total("tax"))])
    tbl = Table(data, colWidths=[x * inch for x in (1.3, 0.8, 1.4, 1.3, 1.3, 1.4)], repeatRows=1)
    tbl.setStyle(TableStyle(ck._table_style(book.company) + [("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                                                             ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9)]))
    note = ParagraphStyle("note", fontName="Helvetica", fontSize=8, leading=10, textColor=ck.GREY)
    head = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=10, leading=13, spaceBefore=4)
    story = [tbl, Spacer(1, 0.25 * inch), Paragraph(f"The year so far (January 1 - {ck._date(r.end)})", head)]
    pay = [["Date", "Paid to", "Sales tax paid"]] + [[ck._date(d), who or "", m(a)] for d, who, a in r.payments]
    if not r.payments:
        pay.append(["", "No sales tax payments recorded yet", ""])
    pay += [["", "Total paid this year", m(r.paid)], ["", f"Collected January 1 - {ck._date(r.end)}",
                                                      m(r.collected_ytd)],
            ["", "Collected but not paid yet" if r.still_owed >= 0 else "Paid more than collected",
             m(abs(r.still_owed))]]
    pt = Table(pay, colWidths=[x * inch for x in (1.1, 4.0, 1.4)])
    pt.setStyle(TableStyle(ck._table_style(book.company) + [("ALIGN", (2, 0), (2, -1), "RIGHT"),
                                                            ("FONT", (0, -3), (-1, -1), "Helvetica-Bold", 8.5),
                                                            ("LINEABOVE", (0, -3), (-1, -3), 0.6, ck.INK)]))
    story += [pt, Spacer(1, 0.2 * inch), Paragraph(
        "Sales are the customer receipts on the Sales tab. Sales tax paid is the expenses in the "
        f"\"{TAX_CATEGORY}\" category. A payment made this year for last year's sales also counts here. Check the "
        "figures with your tax professional before you file.", note)]
    out = ck._prep_out(out_path)
    title = f"Sales Tax  {r.name}"
    doc = ck._doc(out, letter, title)
    printed = f"Printed {ck._date(date.today())}"
    hdr = ck._header_fn(book.company, title, f"{ck._date(r.start)} - {ck._date(r.end)}", ck._logo(book, "reports"))
    doc.build(story, onFirstPage=hdr, onLaterPages=hdr, canvasmaker=ck._canvasmaker(printed))
    return out
