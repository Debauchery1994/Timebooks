"""The tax-professional pack (1.9): one folder for the year with everything a tax preparer asks for.

  <output>\\<Company> Tax Pack <year>\\
      Tax Pack Summary <year>.pdf   income, expenses by Schedule C line, pay, mileage, vendor 1099 totals, things to
                                    finish first
      Tax Pack <year>.xlsx          the same summary, every expense counted, sales by month, 1099 totals, mileage log
      Profit and Loss <year>.pdf, Spending <year>.pdf, Sales <year>.pdf   (reports.py)
      <Company> Annual Statements <year>.pdf / .xlsx                      (statements.py; left out when asked)

Rules (same as reports.py, so every total matches the Profit & Loss):

  * gross receipts (Schedule C line 1) = sales before tax; sales tax collected isn't income
  * expenses = reports.spent_parts (approved, not "Sales tax"), each category on a Schedule C line by its name. The
    default categories (expenses.DEFAULT_CATEGORIES) are named after the lines; any other category goes to line 27a
    "Other expenses" and is listed by name (Part V), for the tax professional to place
  * pay on payroll checks (gross, voided left out) is shown on line 11 "Contract labor" beside the Contract labor
    category: TimeBooks pays contractors and doesn't do W-2 payroll. Owners get no payroll checks (draws aren't costs)
  * mileage is listed (miles and the logged rate), not added in: the preparer chooses mileage or actual car costs
  * nothing here is tax advice; tax ID numbers are never written to the pack
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from .calc import ZERO
from . import calc, money, reports, vendors as vendors_mod
from .models import Vendor

if TYPE_CHECKING:
    from .storage import TimecardBook

# Schedule C (Form 1040) Part II lines for the default categories. Line numbers as on the 2025 form; the preparer
# checks them against the year's form.
LINES: tuple[tuple[str, str], ...] = (
    ("8", "Advertising"), ("9", "Car and truck expenses"), ("10", "Commissions and fees"), ("11", "Contract labor"),
    ("15", "Insurance (other than health)"), ("17", "Legal and professional services"), ("18", "Office expense"),
    ("20a", "Rent or lease: vehicles, machinery, equipment"), ("20b", "Rent or lease: other business property"),
    ("21", "Repairs and maintenance"), ("22", "Supplies"), ("23", "Taxes and licenses"), ("24a", "Travel"),
    ("24b", "Meals"), ("25", "Utilities"), ("27a", "Other expenses (Part V)"),
)
OTHER_LINE = "27a"
CONTRACT_LABOR_LINE = "11"
CATEGORY_LINES = {
    "Advertising": "8", "Car & truck": "9", "Commissions & fees": "10", "Contract labor": "11", "Insurance": "15",
    "Legal & professional": "17", "Office expense": "18", "Rent (equipment)": "20a", "Rent (property)": "20b",
    "Repairs & maintenance": "21", "Supplies": "22", "Taxes & licenses": "23", "Travel": "24a", "Meals": "24b",
    "Utilities": "25", "Other": OTHER_LINE,
}
PAYROLL_NAME = "Pay on payroll checks (gross)"


def _key(name: str) -> str:
    """Category names compared without case, spacing, punctuation or '&' vs 'and'."""
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("&", "and"))


_BY_KEY = {_key(c): line for c, line in CATEGORY_LINES.items()}


def line_for(category: str) -> str:
    """The Schedule C line a category goes on: by its name, else 27a (Other expenses)."""
    return _BY_KEY.get(_key(category), OTHER_LINE)


@dataclass
class ScheduleLine:
    line: str
    label: str
    parts: list[tuple[str, Decimal]] = field(default_factory=list)   # (category or PAYROLL_NAME, amount)

    @property
    def amount(self) -> Decimal:
        return sum((a for _n, a in self.parts), ZERO)


@dataclass
class TaxPack:
    year: int
    company: str
    income: Decimal = ZERO                 # line 1: sales before tax
    sales_tax: Decimal = ZERO              # collected, not income
    sales_count: int = 0
    lines: list[ScheduleLine] = field(default_factory=list)   # lines with an amount, in form order
    payroll: Decimal = ZERO
    expenses: Decimal = ZERO               # = the P&L's expenses (payroll not included)
    miles: Decimal = ZERO
    mileage_amount: Decimal = ZERO         # miles x each trip's logged rate
    trips: int = 0
    vendor_1099: list[tuple[Vendor, Decimal]] = field(default_factory=list)
    form_1099_threshold: Decimal = ZERO
    to_finish: list[str] = field(default_factory=list)       # things to sort out before handing it over

    @property
    def profit(self) -> Decimal:
        return self.income - self.expenses - self.payroll


def build(book: "TimecardBook") -> TaxPack:
    """The year's pack figures (book.company.year)."""
    year = book.company.year
    pl = reports.profit_loss(book, "Year", 1)
    start, end = pl.start, pl.end
    r = TaxPack(year, book.company.company_name, pl.income, pl.sales_tax, pl.sales_count, payroll=pl.payroll,
                expenses=pl.expenses, form_1099_threshold=Decimal(str(book.company.form_1099_threshold)))
    by_line: dict[str, dict[str, Decimal]] = {}
    for _e, cat, amount in reports.spent_parts(book, start, end):
        cats = by_line.setdefault(line_for(cat), {})
        cats[cat] = cats.get(cat, ZERO) + amount
    if r.payroll:
        by_line.setdefault(CONTRACT_LABOR_LINE, {})[PAYROLL_NAME] = r.payroll
    for line, label in LINES:
        if by_line.get(line):
            parts = sorted(by_line[line].items(), key=lambda ca: (ca[0] == PAYROLL_NAME, -ca[1], ca[0].lower()))
            r.lines.append(ScheduleLine(line, label, parts))
    for t in book.trips:
        if start <= t.trip_date <= end:
            r.miles += t.miles
            r.mileage_amount += t.amount
            r.trips += 1
    r.vendor_1099 = vendors_mod.vendor_1099_totals(book, year)
    r.to_finish = _to_finish(book, r, start, end)
    return r


def _to_finish(book: "TimecardBook", r: TaxPack, start: date, end: date) -> list[str]:
    out = []
    drafts = [e for e in book.expenses if e.status == "Draft" and start <= e.expense_date <= end]
    if drafts:
        total = calc.fmt_money(sum((e.amount for e in drafts), ZERO))
        out.append(f"{len(drafts)} scanned expense{'s' * (len(drafts) != 1)} ({total}) not reviewed yet, so not "
                   "counted. Review them on the Expenses tab.")
    closed = money.closed_through(book)
    if closed is None or closed < end:
        out.append(f"The books aren't closed through {calc_date(end)}. Reconcile December and close the year "
                   "(Year-End Checklist) so nothing changes after the pack is made.")
    for v, amount in r.vendor_1099:
        if amount >= r.form_1099_threshold and not v.w9_on_file:
            out.append(f"No W-9 on file for {v.name} (1099 vendor, paid {calc.fmt_money(amount)}).")
    other = next((ln for ln in r.lines if ln.line == OTHER_LINE), None)
    named = [c for c, _a in other.parts if c != "Other"] if other else []
    if named:
        out.append("Categories that aren't Schedule C lines went to line 27a, Other expenses: " + ", ".join(named)
                   + ". Your tax professional decides where they go (parts bought for resale may be cost of goods "
                   "sold).")
    return out


def _money(x: Decimal) -> str:
    return calc.fmt_money(x, symbol="")


def calc_date(d: date) -> str:
    return d.strftime("%m/%d/%Y")


def folder_name(book: "TimecardBook") -> str:
    return _safe(f"{book.company.company_name} Tax Pack {book.company.year}")


def _safe(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "-", s).strip(" .") or "TimeBooks"


# --------------------------------------------------------------------------- output (layer 4)

def export(book: "TimecardBook", out_dir: str | Path, include_statements: bool = True) -> list[Path]:
    """Write the pack into '<out_dir>\\<Company> Tax Pack <year>' (made if needed; files there are replaced) and
    return the files written, the summary first."""
    from . import statements

    folder = Path(out_dir) / folder_name(book)
    folder.mkdir(parents=True, exist_ok=True)
    year = book.company.year
    pack = build(book)
    files = [render_summary(book, pack, folder / f"Tax Pack Summary {year}.pdf", include_statements),
             export_xlsx(book, pack, folder / f"Tax Pack {year}.xlsx"),
             reports.render_profit_loss(book, folder / f"Profit and Loss {year}.pdf", "Year", 1),
             reports.render_spending(book, folder / f"Spending {year}.pdf", "Year", 1)]
    if pack.sales_count:
        files.append(reports.render_sales_report(book, folder / f"Sales {year}.pdf", "Year", 1))
    if include_statements:
        try:
            files += list(statements.export_annual_statements(book, folder))
        except ValueError:   # nobody was paid or logged hours this year
            pass
    return files


def render_summary(book: "TimecardBook", pack: TaxPack, out_path: str | Path, with_statements: bool = True) -> Path:
    """The pack's first page: the year on Schedule C lines, pay, mileage, vendor 1099 totals, what to finish."""
    from html import escape

    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer

    m = _money
    head, note = reports.pdf_styles()
    body = reports.pdf_cell
    story = []
    if pack.to_finish:
        story.append(Paragraph("Before handing this over", head))
        story += [body("•  " + t) for t in pack.to_finish]
        story.append(Spacer(1, 0.15 * inch))

    story.append(Paragraph("Income and expenses (Schedule C)", head))
    rows = [["Line", "", "Amount"],
            ["1", body(f"Gross receipts: sales before tax ({pack.sales_count} sale{'s' * (pack.sales_count != 1)})"),
             m(pack.income)]]
    for ln in pack.lines:
        rows.append([ln.line, body(ln.label), m(ln.amount)])
        if len(ln.parts) > 1 or ln.line == OTHER_LINE:   # which categories make up the line
            rows += [["", body(f"      {name}: {m(amount)}", grey=True), ""] for name, amount in ln.parts]
    rows.append(["28", body("Total expenses (with pay on payroll checks)"), m(pack.expenses + pack.payroll)])
    rows.append(["", "Profit" if pack.profit >= 0 else "Loss", m(abs(pack.profit))])
    t = reports.pdf_table(book, rows, [0.5, 4.6, 1.4], text_cols=2)
    story += [t, Spacer(1, 0.2 * inch)]

    story.append(Paragraph("Mileage", head))
    if pack.trips:
        story.append(body(f"{pack.miles:,.1f} business miles on {pack.trips} trip{'s' * (pack.trips != 1)} in the "
                          f"Mileage log, {m(pack.mileage_amount)} at the rates logged. Not added in above: the "
                          "standard mileage rate and actual car costs (line 9) can't both be claimed."))
    else:
        story.append(body("No trips in the Mileage log."))
    story.append(Spacer(1, 0.2 * inch))

    story.append(Paragraph("Vendors who get a 1099", head))
    if pack.vendor_1099:
        rows = [["Vendor", "W-9 on file", "Paid (check, cash, transfer)", f"{m(pack.form_1099_threshold)} or more"]]
        rows += [[body(v.name), "Yes" if v.w9_on_file else "No", m(a), "Yes" if a >= pack.form_1099_threshold else ""]
                 for v, a in pack.vendor_1099]
        story.append(reports.pdf_table(book, rows, [2.8, 0.9, 1.8, 1.0], text_cols=2, total_row=False))
    else:
        story.append(body("No vendors are marked “send a 1099”, or none were paid by check, cash or transfer."))
    story.append(Spacer(1, 0.2 * inch))

    files = ["Tax Pack (Excel): this summary, every expense counted, sales by month, 1099 totals, mileage log",
             "Profit and Loss, with a month-by-month table", "Spending by category, vendor and month"]
    if pack.sales_count:
        files.append("Sales by month, customer and how they paid")
    if with_statements:
        files.append("Annual Statements (PDF and Excel): what each person was paid; no pay rates or tax ID numbers")
    story.append(Paragraph("In this folder", head))
    story += [body("•  " + f) for f in files]
    story += [Spacer(1, 0.2 * inch), Paragraph(escape(
        f"Cash basis, {pack.year}: money counts on the day it was received or paid. Sales tax collected "
        f"({m(pack.sales_tax)}) is owed to the state and isn't income; sales tax paid to the state isn't an expense. "
        "Owner draws, contributions, loans and transfers aren't counted. Meals are shown in full (usually only part "
        "is deductible). Line numbers are from the 2025 Schedule C. This is a summary of the books for your tax "
        "professional, not tax advice."), note)]
    return reports.render_story(book, out_path, f"Tax Pack  {pack.year}", date(pack.year, 1, 1),
                               date(pack.year, 12, 31), story)


def export_xlsx(book: "TimecardBook", pack: TaxPack, out_path: str | Path) -> Path:
    """The pack as an Excel workbook: Summary, Expenses, Sales by month, Vendor 1099, Mileage."""
    import openpyxl
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    money_fmt, date_fmt = "$#,##0.00", "yyyy-mm-dd"
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()

    def sheet(ws, headers: list[str], widths: list[int]) -> None:
        """Bold headers in row 1 and column widths; call before adding the rows."""
        ws.append(headers)
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
            ws.cell(row=1, column=i).font = Font(bold=True)
        ws.freeze_panes = "A2"

    def formats(ws, money_cols: tuple[int, ...] = (), date_cols: tuple[int, ...] = ()) -> None:
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.column in money_cols:
                    c.number_format = money_fmt
                elif c.column in date_cols:
                    c.number_format = date_fmt

    ws = wb.active
    ws.title = "Summary"
    sheet(ws, ["ScheduleCLine", "Line", "Category", "Amount"], [13, 44, 30, 14])
    ws.append(["1", "Gross receipts: sales before tax", "", float(pack.income)])
    for ln in pack.lines:
        for name, amount in ln.parts:
            ws.append([ln.line, ln.label, name, float(amount)])
    ws.append(["28", "Total expenses (with pay on payroll checks)", "", float(pack.expenses + pack.payroll)])
    ws.append(["", "Profit" if pack.profit >= 0 else "Loss", "", float(pack.profit)])
    ws.append(["", "Sales tax collected (not income)", "", float(pack.sales_tax)])
    ws.append(["", "Business miles (Mileage log; not added in)", "", float(pack.miles)])
    miles_row = ws.max_row
    ws.append(["", "Mileage at the rates logged (not added in)", "", float(pack.mileage_amount)])
    formats(ws, money_cols=(4,))
    ws.cell(row=miles_row, column=4).number_format = "#,##0.0"
    for text in pack.to_finish:
        ws.append([])
        ws.append(["", text])

    we = wb.create_sheet("Expenses")
    sheet(we, ["Date", "ExpenseID", "Vendor", "Category", "ScheduleCLine", "Amount", "PaidBy", "CheckNumber", "Memo",
               "ReceiptFile"], [12, 10, 28, 24, 13, 12, 13, 12, 36, 40])
    start, end = date(pack.year, 1, 1), date(pack.year, 12, 31)
    for e, cat, amount in sorted(reports.spent_parts(book, start, end),
                                 key=lambda p: (p[0].expense_date, p[0].expense_id)):
        we.append([e.expense_date, e.expense_id, reports.vendor_name(book, e), cat, line_for(cat), float(amount),
                   e.payment_method, e.check_number or "", e.memo, e.receipt_file])
    formats(we, money_cols=(6,), date_cols=(1,))

    wsales = wb.create_sheet("Sales by month")
    sheet(wsales, ["Month", "Sales", "BeforeTax", "SalesTax", "Total"], [12, 8, 14, 14, 14])
    sr = reports.sales_report(book, "Year", 1)
    for mo in sr.months:
        wsales.append([mo.name, mo.count, float(mo.amount), float(mo.sales_tax), float(mo.amount + mo.sales_tax)])
    wsales.append(["Total", sr.count, float(sr.income), float(sr.sales_tax), float(sr.total)])
    formats(wsales, money_cols=(3, 4, 5))

    wv = wb.create_sheet("Vendor 1099")
    sheet(wv, ["VendorID", "Name", "Address1", "Address2", "PaidByCheckCashTransfer", "W9OnFile",
               "AtOrOver1099Threshold"], [10, 28, 28, 26, 16, 10, 12])
    for v, amount in pack.vendor_1099:
        wv.append([v.vendor_id, v.name, v.address1, v.address2, float(amount), "Yes" if v.w9_on_file else "No",
                   "Yes" if amount >= pack.form_1099_threshold else "No"])
    formats(wv, money_cols=(5,))

    wm = wb.create_sheet("Mileage")
    sheet(wm, ["Date", "Person", "Purpose", "From", "To", "Miles", "Rate", "Amount"], [12, 22, 30, 22, 22, 9, 9, 12])
    names = {e.employee_id: e.full_name for e in book.employees.values()}
    for t in sorted(book.trips, key=lambda t: (t.trip_date, t.trip_id)):
        if start <= t.trip_date <= end:
            wm.append([t.trip_date, names.get(t.person_id, ""), t.purpose, t.from_place, t.to_place, float(t.miles),
                       float(t.rate), float(t.amount)])
    formats(wm, money_cols=(7, 8), date_cols=(1,))

    wb.properties.title = f"{pack.company} Tax Pack {pack.year}"
    wb.save(out)
    return out

