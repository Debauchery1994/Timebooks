"""The tax-professional pack (1.9): one folder for the year with everything a tax preparer asks for.

  <output>\\<Company> Tax Pack <year>\\
      Tax Pack Summary <year>.pdf   income, expenses by Schedule C line, pay, mileage, who may need a 1099-NEC,
                                    things to finish first
      Tax Pack <year>.xlsx          the same summary, every expense counted, sales by month, the 1099 list, mileage log
      1099 Reference Sheet <year>.pdf   contractors and 1099 vendors with addresses, W-9s and amounts
      Estimated Tax <year>.pdf      the quarterly estimate and the estimated tax payments recorded (esttax.py)
      Profit and Loss <year>.pdf, Spending <year>.pdf, Sales <year>.pdf   (reports.py)
      <Company> Annual Statements <year>.pdf / .xlsx                      (statements.py; left out when asked)
      Equipment & Assets <year>.pdf owned, bought and sold this year (assets.py; when there are any)

Rules (same as reports.py, so every total matches the Profit & Loss):

  * gross receipts (Schedule C line 1) = sales before tax; sales tax collected isn't income
  * expenses = reports.spent_parts (approved, not "Sales tax"), each category on a Schedule C line by its name. The
    default categories (expenses.DEFAULT_CATEGORIES) are named after the lines; any other category goes to line 27a
    "Other expenses" and is listed by name (Part V), for the tax professional to place
  * pay on payroll checks (gross, voided left out) is shown on line 11 "Contract labor" beside the Contract labor
    category: TimeBooks pays contractors and doesn't do W-2 payroll. Owners get no payroll checks (draws aren't costs)
  * an expense that paid for equipment or an asset (assets.purchase_expense_ids) isn't on a line: it's shown
    under line 28 as "Equipment and assets bought", because the tax professional decides how it's deducted
    (Section 179, bonus depreciation or over several years). Lines + that amount = the P&L's expenses + pay
  * mileage is listed (miles and the logged rate), not added in: the preparer chooses mileage or actual car costs
  * nothing here is tax advice; tax ID numbers are never written to the pack
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from .calc import ZERO
from . import assets, calc, esttax, money, reports, vendors as vendors_mod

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
ASSET_LINE = "Asset"   # the Excel Expenses sheet: paid for equipment or an asset (not a Schedule C line)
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
class Recipient1099:
    """Someone who may need a 1099-NEC for the year: a contractor paid on payroll checks or a vendor marked "send a
    1099" (paid by check, cash or transfer; card payments are reported by the card companies)."""
    payee_id: str
    name: str
    kind: str                     # "Contractor" | "Vendor"
    address1: str
    address2: str
    amount: Decimal               # contractors: compensation (gross pay); vendors: paid by check, cash or transfer
    w9_on_file: bool
    tin_on_file: bool | None      # contractors: a tax ID is stored (encrypted); vendors: not kept (None)
    threshold: Decimal

    @property
    def at_or_over(self) -> bool:
        return self.amount >= self.threshold


def recipients_1099(book: "TimecardBook", contractors: bool = True, vendors: bool = True) -> list[Recipient1099]:
    """Everyone paid this year who may need a 1099-NEC, those at or over the threshold first, then largest first.
    Owners take draws, not pay, and are never listed. No tax ID numbers, only whether one is on file. Without
    `contractors` (the Employees tab is locked), no contractors; without `vendors` (the Vendors tab is locked), no
    vendors."""
    from . import statements   # build_statements lives with the statement PDFs (layer 4); only its figures used

    threshold = Decimal(str(book.company.form_1099_threshold))
    out = []
    for st in statements.build_statements(book) if contractors else []:
        e = st.employee
        if calc.is_owner(e) or st.gross <= 0:
            continue
        out.append(Recipient1099(e.employee_id, e.full_name, "Contractor", e.address1, e.address2, st.gross,
                                 e.w9_on_file, bool(e.tin_enc), threshold))
    for v, amount in vendors_mod.vendor_1099_totals(book, book.company.year) if vendors else []:
        out.append(Recipient1099(v.vendor_id, v.name, "Vendor", v.address1, v.address2, amount, v.w9_on_file, None,
                                 threshold))
    return sorted(out, key=lambda r: (not r.at_or_over, -r.amount, r.name.lower()))


def form_1099_due(year: int) -> date:
    """When the year's 1099-NECs go to the people paid and to the IRS: January 31, or the next weekday."""
    d = date(year + 1, 1, 31)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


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
    assets_bought: Decimal = ZERO          # expenses that paid for equipment or assets: not on a line (assets.py)
    asset_expenses: int = 0
    miles: Decimal = ZERO
    mileage_amount: Decimal = ZERO         # miles x each trip's logged rate
    trips: int = 0
    recipients_1099: list[Recipient1099] = field(default_factory=list)
    form_1099_threshold: Decimal = ZERO
    to_finish: list[str] = field(default_factory=list)       # things to sort out before handing it over

    @property
    def profit(self) -> Decimal:
        return self.income - self.expenses - self.payroll

    @property
    def on_lines(self) -> Decimal:
        """Line 28: the expenses on the lines (pay included), the asset purchases left out."""
        return self.expenses + self.payroll - self.assets_bought


def build(book: "TimecardBook", contractors: bool = True) -> TaxPack:
    """The year's pack figures (book.company.year); without `contractors`, what each one was paid is left out."""
    year = book.company.year
    pl = reports.profit_loss(book, "Year", 1)
    start, end = pl.start, pl.end
    r = TaxPack(year, book.company.company_name, pl.income, pl.sales_tax, pl.sales_count, payroll=pl.payroll,
                expenses=pl.expenses, form_1099_threshold=Decimal(str(book.company.form_1099_threshold)))
    by_line: dict[str, dict[str, Decimal]] = {}
    bought = assets.purchase_expense_ids(book)
    for e, cat, amount in reports.spent_parts(book, start, end):
        if e.expense_id in bought:   # depreciated or deducted as the tax professional decides, not a line
            r.assets_bought += amount
            continue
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
    r.asset_expenses = len({e.expense_id for e, _c, _a in reports.spent_parts(book, start, end)
                            if e.expense_id in bought})
    r.recipients_1099 = recipients_1099(book, contractors)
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
    for p in r.recipients_1099:
        if p.at_or_over and not p.w9_on_file:
            out.append(f"No W-9 on file for {p.name} ({p.kind.lower()}, paid {calc.fmt_money(p.amount)}).")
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

def export(book: "TimecardBook", out_dir: str | Path, include_statements: bool = True,
           include_assets: bool = True, include_estimate: bool = True) -> list[Path]:
    """Write the pack into '<out_dir>\\<Company> Tax Pack <year>' (made if needed; files there are replaced) and
    return the files written, the summary first. Without `include_statements` (the Employees tab is locked), what
    each person was paid is left out: no annual statements, and no contractors on the 1099 list. Without
    `include_assets` (the Assets tab is locked), no assets list; purchases still come off the Schedule C lines.
    Without `include_estimate` (Company Settings is locked: the household's income), no Estimated Tax PDF."""
    from . import statements

    folder = Path(out_dir) / folder_name(book)
    folder.mkdir(parents=True, exist_ok=True)
    year = book.company.year
    pack = build(book, contractors=include_statements)
    with_assets = include_assets and bool(book.assets)
    files = [render_summary(book, pack, folder / f"Tax Pack Summary {year}.pdf", include_statements, with_assets,
                            include_estimate),
             export_xlsx(book, pack, folder / f"Tax Pack {year}.xlsx", with_assets),
             reports.render_profit_loss(book, folder / f"Profit and Loss {year}.pdf", "Year", 1),
             reports.render_spending(book, folder / f"Spending {year}.pdf", "Year", 1),
             render_1099_sheet(book, folder / f"1099 Reference Sheet {year}.pdf", include_statements)]
    estimate = folder / f"Estimated Tax {year}.pdf"
    if include_estimate:
        files.append(esttax.render(book, estimate))
    else:
        estimate.unlink(missing_ok=True)   # one from an earlier pack would no longer match
    if pack.sales_count:
        files.append(reports.render_sales_report(book, folder / f"Sales {year}.pdf", "Year", 1))
    if with_assets:
        files.append(assets.render(book, folder / f"Equipment & Assets {year}.pdf"))
    if include_statements:
        try:
            files += list(statements.export_annual_statements(book, folder))
        except ValueError:   # nobody was paid or logged hours this year
            pass
    return files


def render_summary(book: "TimecardBook", pack: TaxPack, out_path: str | Path, with_statements: bool = True,
                   with_assets: bool = True, with_estimate: bool = True) -> Path:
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
    rows.append(["28", body("Total expenses (with pay on payroll checks)"), m(pack.on_lines)])
    if pack.assets_bought:
        n = pack.asset_expenses
        rows.append(["", body(f"Equipment and assets bought ({n} expense{'s' * (n != 1)}): not on a line; "
                              "see Equipment and assets below"), m(pack.assets_bought)])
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

    if with_assets and book.assets:
        s = assets.year_summary(book)
        story.append(Paragraph("Equipment and assets", head))
        story.append(body(
            f"{len(s.bought)} bought or put in service in {pack.year} ({m(s.bought_cost)}), {len(s.gone)} sold or "
            f"gone ({m(s.sold_for)} received), {len(s.owned)} owned on {calc_date(s.as_of)}. Your tax professional "
            "decides how to deduct what was bought (all this year with Section 179 or bonus depreciation, line 13, or "
            "over several years) and works out any gain or loss on what was sold. Details in Equipment & Assets."))
        story.append(Spacer(1, 0.2 * inch))

    story.append(Paragraph(f"Who may need a 1099-NEC (due {calc_date(form_1099_due(pack.year))})", head))
    story += [recipients_table(book, pack.recipients_1099, pack.form_1099_threshold), Spacer(1, 0.2 * inch)]

    files = ["Tax Pack (Excel): this summary, every expense counted, sales by month, the 1099 list, mileage log",
             "1099 Reference Sheet: who may need a 1099-NEC, with addresses and W-9s",
             "Profit and Loss, with a month-by-month table", "Spending by category, vendor and month"]
    if pack.sales_count:
        files.append("Sales by month, customer and how they paid")
    if with_assets and book.assets:
        files.append("Equipment & Assets: what's owned, bought and sold, with cost and depreciation taken")
    if with_estimate:
        files.append("Estimated Tax: the quarterly estimate and the estimated tax payments recorded")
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


def export_xlsx(book: "TimecardBook", pack: TaxPack, out_path: str | Path, with_assets: bool = False) -> Path:
    """The pack as an Excel workbook: Summary, Expenses, Sales by month, Vendor 1099, Mileage (and Assets)."""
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
    ws.append(["28", "Total expenses (with pay on payroll checks)", "", float(pack.on_lines)])
    if pack.assets_bought:
        ws.append(["", "Equipment and assets bought (not on a line)", "", float(pack.assets_bought)])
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
    bought = assets.purchase_expense_ids(book)
    for e, cat, amount in sorted(reports.spent_parts(book, start, end),
                                 key=lambda p: (p[0].expense_date, p[0].expense_id)):
        line = ASSET_LINE if e.expense_id in bought else line_for(cat)
        we.append([e.expense_date, e.expense_id, reports.vendor_name(book, e), cat, line, float(amount),
                   e.payment_method, e.check_number or "", e.memo, e.receipt_file])
    formats(we, money_cols=(6,), date_cols=(1,))

    wsales = wb.create_sheet("Sales by month")
    sheet(wsales, ["Month", "Sales", "BeforeTax", "SalesTax", "Total"], [12, 8, 14, 14, 14])
    sr = reports.sales_report(book, "Year", 1)
    for mo in sr.months:
        wsales.append([mo.name, mo.count, float(mo.amount), float(mo.sales_tax), float(mo.amount + mo.sales_tax)])
    wsales.append(["Total", sr.count, float(sr.income), float(sr.sales_tax), float(sr.total)])
    formats(wsales, money_cols=(3, 4, 5))

    wv = wb.create_sheet("1099 list")
    sheet(wv, ["PayeeID", "Name", "Type", "Address1", "Address2", "Amount", "W9OnFile", "TaxIdOnFile",
               "AtOrOver1099Threshold"], [10, 28, 11, 28, 26, 14, 10, 11, 12])
    for p in pack.recipients_1099:
        tin = "" if p.tin_on_file is None else ("Yes" if p.tin_on_file else "No")
        wv.append([p.payee_id, p.name, p.kind, p.address1, p.address2, float(p.amount),
                   "Yes" if p.w9_on_file else "No", tin, "Yes" if p.at_or_over else "No"])
    formats(wv, money_cols=(6,))

    wm = wb.create_sheet("Mileage")
    sheet(wm, ["Date", "Person", "Purpose", "From", "To", "Miles", "Rate", "Amount"], [12, 22, 30, 22, 22, 9, 9, 12])
    names = {e.employee_id: e.full_name for e in book.employees.values()}
    for t in sorted(book.trips, key=lambda t: (t.trip_date, t.trip_id)):
        if start <= t.trip_date <= end:
            wm.append([t.trip_date, names.get(t.person_id, ""), t.purpose, t.from_place, t.to_place, float(t.miles),
                       float(t.rate), float(t.amount)])
    formats(wm, money_cols=(7, 8), date_cols=(1,))

    if with_assets:
        wa = wb.create_sheet("Assets")
        sheet(wa, ["AssetID", "Name", "Kind", "Serial", "Bought", "InService", "Cost", "BusinessPct",
                   "DepreciationTaken", "ValueNow", "ExpenseID", "Gone", "GoneHow", "SoldFor"],
              [9, 30, 20, 18, 12, 12, 13, 11, 16, 13, 10, 12, 14, 13])
        for a in sorted(book.assets, key=lambda a: (assets.in_service(a) or date.min, a.asset_id)):
            if a.gone is not None and a.gone < start:
                continue
            wa.append([a.asset_id, a.name, a.kind, a.serial, a.bought, assets.in_service(a), float(a.cost),
                       float(a.business_pct), float(a.depreciation), float(a.value), a.expense_id, a.gone,
                       a.gone_how, float(a.sold_for)])
        formats(wa, money_cols=(7, 9, 10, 14), date_cols=(5, 6, 12))

    wb.properties.title = f"{pack.company} Tax Pack {pack.year}"
    wb.save(out)
    return out



def recipients_table(book: "TimecardBook", recipients: list[Recipient1099], threshold: Decimal):
    """The 1099 list as a PDF table (or a line saying there's nobody)."""
    body = reports.pdf_cell
    if not recipients:
        return body("Nobody: no contractors were paid on payroll checks, and no vendor marked \u201csend a 1099\u201d "
                    "was paid by check, cash or transfer.")
    rows = [["Name", "Type", "W-9", "Tax ID", "Paid", f"{_money(threshold)}+"]]
    for p in recipients:
        address = ", ".join(a for a in (p.address1, p.address2) if a.strip())
        name = [body(p.name)] + ([body(address, grey=True)] if address else [])
        rows.append([name, p.kind, "Yes" if p.w9_on_file else "No",
                     "" if p.tin_on_file is None else ("On file" if p.tin_on_file else "No"), _money(p.amount),
                     "Yes" if p.at_or_over else ""])
    return reports.pdf_table(book, rows, [2.9, 0.9, 0.5, 0.7, 1.0, 0.7], text_cols=4, total_row=False)


def render_1099_sheet(book: "TimecardBook", out_path: str | Path, contractors: bool = True) -> Path:
    """The 1099 reference sheet for the tax preparer: who may need a 1099-NEC, where to send it, and the deadline."""
    from html import escape

    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer

    year = book.company.year
    threshold = Decimal(str(book.company.form_1099_threshold))
    people = recipients_1099(book, contractors)
    head, note = reports.pdf_styles()
    over = [p for p in people if p.at_or_over]
    story = [Paragraph(escape(f"{len(over)} at or over {_money(threshold)}; 1099-NECs due to them and the IRS by "
                              f"{calc_date(form_1099_due(year))}"), head), Spacer(1, 0.08 * inch),
             recipients_table(book, people, threshold), Spacer(1, 0.2 * inch)]
    missing = [p.name for p in over if not p.w9_on_file]
    if missing:
        story += [Paragraph("Ask for a W-9", head), reports.pdf_cell(", ".join(missing)), Spacer(1, 0.2 * inch)]
    notes = ([] if contractors else ["Contractors are left out: the Employees tab was locked when this was made."]) + [
        "Contractors: compensation on the year's payroll checks (gross pay, by check date; voided checks left out). "
        "Reimbursements and other additions to a check aren't compensation.",
        "Vendors: only those marked \u201csend a 1099\u201d on the Vendors tab, paid by check, cash or bank transfer. "
        "Card and payment-app payments are reported by the card companies, not on a 1099-NEC. Payments to "
        "corporations usually don't need one, except to attorneys.",
        f"The {_money(threshold)} threshold is set in Company Settings (Pay); confirm it each year. Tax ID numbers "
        "aren't printed: they're on the W-9s.",
        "This is a list from your books for your tax professional, not tax advice."]
    story += [Paragraph(escape(t), note) for t in notes]
    return reports.render_story(book, out_path, f"1099 Reference Sheet  {year}", date(year, 1, 1),
                                date(year, 12, 31), story)
