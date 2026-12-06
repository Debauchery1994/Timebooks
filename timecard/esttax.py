"""Quarterly estimated tax helper (1.9): what the owner should have paid toward this year's federal tax by each
Form 1040-ES due date, from the books, and what's been paid.

Worked the way the 1040-ES worksheet does, for one household (Company Settings > Estimated tax):

  * business profit = the Profit & Loss profit (dashboard.money_between: sales before tax - expenses - payroll, cash
    basis). Before the year is over the full year is projected from the profit so far (per day)
  * self-employment tax (Schedule SE) = 12.4% Social Security on 92.35% of the profit up to the year's wage base,
    plus 2.9% Medicare on all of it; none when 92.35% of the profit is under $400. Additional Medicare tax (Form
    8959) = 0.9% of the part over $200,000 ($250,000 married filing jointly, $125,000 separately; not indexed)
  * adjusted gross income = profit - half the self-employment tax + the household's other income
  * taxable income = AGI - the standard deduction for the filing status (or the deductions entered, when larger) -
    the qualified business income deduction (section 199A): 20% of (profit - half the SE tax), at most 20% of
    taxable income before it. Above the year's threshold it phases out over the phase-in range, and is gone above
    it: TimeBooks pays no W-2 wages, so the wage limit is $0 (property isn't counted). From 2026 it's at least $400
    when that income is $1,000 or more
  * income tax = the year's rate schedule for the filing status on taxable income, less credits (not below 0)
  * total tax = income tax + SE tax + Additional Medicare tax. Withholding from other income counts as paid
  * to avoid an underpayment penalty, pay a quarter by each due date of the smaller of: 90% of this year's total
    tax, or 100% of last year's (110% if last year's AGI was over $150,000, $75,000 married filing separately),
    less withholding. Nothing is required when the tax after withholding is under $1,000
  * payments are Accounts > Money Out entries of kind "Estimated tax". A memo like "2026 Q1" says which year and
    quarter it's for; without one, a payment counts toward the quarter whose due date comes next, and one made in
    January counts for last year's 4th quarter
  * due dates are Apr 15, Jun 15, Sep 15 and Jan 15, moved to the next business day after a weekend or a
    Washington DC holiday (Emancipation Day, Martin Luther King Jr. Day)

Figures by year are below (Rev. Proc. 2024-40 as amended by Public Law 119-21 for 2025; Rev. Proc. 2025-32 for 2026;
SSA for the wage base). A year not listed uses the latest one known, and the report says so. Not included: state
tax, the alternative minimum tax, the tax on capital gains at lower rates, the net investment income tax, and
self-employed health insurance or retirement deductions. Nothing here is tax advice: the report says so.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from .calc import CENT, ZERO
from . import dashboard, money

if TYPE_CHECKING:
    from .models import AccountEntry
    from .storage import TimecardBook

SINGLE, JOINT, SEPARATE, HEAD = "Single", "Married filing jointly", "Married filing separately", "Head of household"
FILING_STATUSES = (SINGLE, JOINT, SEPARATE, HEAD)

_RATES = (Decimal("0.10"), Decimal("0.12"), Decimal("0.22"), Decimal("0.24"), Decimal("0.32"), Decimal("0.35"),
          Decimal("0.37"))


def _d(*xs: int) -> tuple[Decimal, ...]:
    return tuple(Decimal(x) for x in xs)


# Where each rate stops (taxable income), 10% through 35%; 37% above the last.
BRACKETS: dict[int, dict[str, tuple[Decimal, ...]]] = {
    2025: {SINGLE: _d(11925, 48475, 103350, 197300, 250525, 626350),
           JOINT: _d(23850, 96950, 206700, 394600, 501050, 751600),
           SEPARATE: _d(11925, 48475, 103350, 197300, 250525, 375800),
           HEAD: _d(17000, 64850, 103350, 197300, 250500, 626350)},
    2026: {SINGLE: _d(12400, 50400, 105700, 201775, 256225, 640600),
           JOINT: _d(24800, 100800, 211400, 403550, 512450, 768700),
           SEPARATE: _d(12400, 50400, 105700, 201775, 256225, 384350),
           HEAD: _d(17700, 67450, 105700, 201750, 256200, 640600)},
}
STANDARD_DEDUCTION = {
    2025: {SINGLE: Decimal(15750), JOINT: Decimal(31500), SEPARATE: Decimal(15750), HEAD: Decimal(23625)},
    2026: {SINGLE: Decimal(16100), JOINT: Decimal(32200), SEPARATE: Decimal(16100), HEAD: Decimal(24150)},
}
# Section 199A: (threshold, phase-in range)
QBI_LIMITS = {
    2025: {SINGLE: _d(197300, 50000), JOINT: _d(394600, 100000), SEPARATE: _d(197300, 50000),
           HEAD: _d(197300, 50000)},
    2026: {SINGLE: _d(201750, 75000), JOINT: _d(403500, 150000), SEPARATE: _d(201775, 75000),
           HEAD: _d(201750, 75000)},
}
QBI_RATE = Decimal("0.20")
QBI_MINIMUM = {2026: (Decimal(1000), Decimal(400))}     # (income needed, minimum deduction); indexed after 2026
SS_WAGE_BASE = {2024: Decimal("168600"), 2025: Decimal("176100"), 2026: Decimal("184500")}
ADDITIONAL_MEDICARE = {SINGLE: Decimal(200000), JOINT: Decimal(250000), SEPARATE: Decimal(125000),
                       HEAD: Decimal(200000)}
ADDITIONAL_MEDICARE_RATE = Decimal("0.009")
SE_EARNINGS_SHARE = Decimal("0.9235")
SS_RATE = Decimal("0.124")
MEDICARE_RATE = Decimal("0.029")
SE_MINIMUM = Decimal("400")
CURRENT_YEAR_SHARE = Decimal("0.90")
HIGH_INCOME_SHARE = Decimal("1.10")
REQUIRED_MINIMUM = Decimal("1000")      # no estimated payments needed when less is owed after withholding

# (quarter, first month, last month of the income it covers, due month and day; quarter 4 is due the next January)
QUARTERS = ((1, 1, 3, (4, 15)), (2, 4, 5, (6, 15)), (3, 6, 8, (9, 15)), (4, 9, 12, (1, 15)))
_QUARTER_MEMO = (re.compile(r"\b(20\d\d)\s*[-/ ]?\s*Q\s*([1-4])\b", re.I),     # 2026 Q1, 2026-Q1
                 re.compile(r"\bQ\s*([1-4])\s*[-/ ]?\s*(20\d\d)\b", re.I))     # Q1 2026


def _cents(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def table_year(year: int, table: dict) -> tuple[int, bool]:
    """The year whose figures `table` uses for `year`, and whether they're that year's own (else the latest)."""
    return (year, True) if year in table else (max(table), False)


def status_of(text: str) -> str:
    return text if text in FILING_STATUSES else SINGLE


def wage_base(year: int) -> tuple[Decimal, bool]:
    """The year's Social Security wage base, and whether it's known for that year (else the latest one)."""
    y, known = table_year(year, SS_WAGE_BASE)
    return SS_WAGE_BASE[y], known


def se_tax(profit: Decimal, year: int) -> Decimal:
    """Self-employment tax on a year's business profit (Schedule SE; no wages from a job counted)."""
    earnings = profit * SE_EARNINGS_SHARE
    if earnings < SE_MINIMUM:
        return ZERO
    base, _known = wage_base(year)
    return _cents(min(earnings, base) * SS_RATE + earnings * MEDICARE_RATE)


def additional_medicare(profit: Decimal, status: str) -> Decimal:
    """0.9% Additional Medicare tax on self-employment earnings over the filing status's threshold (Form 8959)."""
    earnings = profit * SE_EARNINGS_SHARE
    if earnings < SE_MINIMUM:
        return ZERO
    return _cents(max(earnings - ADDITIONAL_MEDICARE[status_of(status)], ZERO) * ADDITIONAL_MEDICARE_RATE)


def bracket_tax(taxable: Decimal, year: int, status: str) -> Decimal:
    """Income tax from the year's rate schedule for the filing status."""
    tops = BRACKETS[table_year(year, BRACKETS)[0]][status_of(status)]
    tax, low = ZERO, ZERO
    for rate, top in zip(_RATES, tops + (None,)):
        if taxable <= low:
            break
        tax += (min(taxable, top) if top is not None else taxable) * rate - low * rate
        low = top if top is not None else low
    return _cents(tax)


def qbi_deduction(qbi: Decimal, taxable_before: Decimal, year: int, status: str) -> Decimal:
    """Section 199A deduction for a sole proprietor with no W-2 wages (and property not counted)."""
    if qbi <= 0 or taxable_before <= 0:
        return ZERO
    threshold, span = QBI_LIMITS[table_year(year, QBI_LIMITS)[0]][status_of(status)]
    tentative = qbi * QBI_RATE
    if taxable_before > threshold:   # the wage limit is $0, so the deduction phases out to nothing
        tentative *= max(1 - (taxable_before - threshold) / span, ZERO)
    deduction = min(tentative, taxable_before * QBI_RATE)
    minimum = QBI_MINIMUM.get(year) or (QBI_MINIMUM[max(QBI_MINIMUM)] if year > max(QBI_MINIMUM) else None)
    if minimum and qbi >= minimum[0]:   # 2026 on: "shall not be less than" $400 (owner materially participates)
        deduction = max(deduction, minimum[1])
    return _cents(deduction)


@dataclass
class Household:
    """The household's federal tax for the year, from the business profit and the owner's settings."""
    year: int
    status: str
    profit: Decimal
    other_income: Decimal = ZERO
    deductions_entered: Decimal = ZERO   # 0 = take the standard deduction
    credits: Decimal = ZERO
    withholding: Decimal = ZERO
    se_tax: Decimal = ZERO
    additional_medicare: Decimal = ZERO
    agi: Decimal = ZERO
    deduction: Decimal = ZERO            # standard or entered, whichever is larger
    standard: bool = True
    qbi: Decimal = ZERO                  # qualified business income (profit - half the SE tax)
    qbi_deduction: Decimal = ZERO
    taxable: Decimal = ZERO
    bracket_tax: Decimal = ZERO
    tables_year: int = 0                 # whose rate schedule etc. were used
    tables_known: bool = True

    @property
    def income_tax(self) -> Decimal:
        return max(self.bracket_tax - self.credits, ZERO)

    @property
    def total(self) -> Decimal:
        return self.income_tax + self.se_tax + self.additional_medicare

    @property
    def marginal_rate(self) -> Decimal:
        tops = BRACKETS[self.tables_year][self.status]
        return next((r for r, top in zip(_RATES, tops) if self.taxable <= top), _RATES[-1])


def household_tax(year: int, status: str, profit: Decimal, other_income: Decimal = ZERO,
                  deductions: Decimal = ZERO, credits: Decimal = ZERO, withholding: Decimal = ZERO) -> Household:
    """The 1040-ES worksheet, simplified (see the module notes)."""
    status = status_of(status)
    h = Household(year, status, profit, max(other_income, ZERO), max(deductions, ZERO), max(credits, ZERO),
                  max(withholding, ZERO))
    h.tables_year, h.tables_known = table_year(year, BRACKETS)
    business = max(profit, ZERO)
    h.se_tax = se_tax(business, year)
    h.additional_medicare = additional_medicare(business, status)
    half_se = _cents(h.se_tax / 2)
    h.agi = profit - half_se + h.other_income
    standard = STANDARD_DEDUCTION[h.tables_year][status]
    h.standard = h.deductions_entered <= standard
    h.deduction = standard if h.standard else h.deductions_entered
    before_qbi = max(h.agi - h.deduction, ZERO)
    h.qbi = max(profit - half_se, ZERO)
    h.qbi_deduction = qbi_deduction(h.qbi, before_qbi, year, status)
    h.taxable = max(before_qbi - h.qbi_deduction, ZERO)
    h.bracket_tax = bracket_tax(h.taxable, year, status)
    return h


def _holidays(year: int) -> set[date]:
    """Washington DC holidays that can move a 1040-ES due date: MLK Day (3rd Monday of January) and Emancipation Day
    (April 16, observed Friday or Monday when it falls on a weekend)."""
    jan1 = date(year, 1, 1)
    mlk = jan1 + timedelta(days=(0 - jan1.weekday()) % 7 + 14)
    eman = date(year, 4, 16)
    if eman.weekday() == 5:
        eman -= timedelta(days=1)
    elif eman.weekday() == 6:
        eman += timedelta(days=1)
    return {mlk, eman}


def due_date(year: int, quarter: int) -> date:
    """The 1040-ES due date for `year`'s quarter 1-4, moved past weekends and DC holidays."""
    _q, _first, _last, (month, day) = QUARTERS[quarter - 1]
    d = date(year + 1 if quarter == 4 else year, month, day)
    while d.weekday() >= 5 or d in _holidays(d.year):
        d += timedelta(days=1)
    return d


def payment_quarter(entry: "AccountEntry", book_year: int) -> tuple[int, int]:
    """(tax year, quarter) an estimated tax payment is for: from a memo like "2026 Q1", else by its date."""
    year_first, quarter_first = _QUARTER_MEMO
    if found := year_first.search(entry.memo or ""):
        return int(found.group(1)), int(found.group(2))
    if found := quarter_first.search(entry.memo or ""):
        return int(found.group(2)), int(found.group(1))
    d = entry.entry_date
    if d.month == 1:
        return d.year - 1, 4
    for q in (1, 2, 3):
        if d <= due_date(d.year, q):
            return d.year, q
    return d.year, 4


@dataclass
class Quarter:
    n: int
    start: date                 # the income it covers
    end: date
    due: date
    required: Decimal = ZERO    # paid in total by the due date (cumulative)
    paid: Decimal = ZERO        # paid toward this year by this quarter (cumulative)
    profit: Decimal | None = None   # profit Jan 1 - end, once that's in the past

    @property
    def to_pay(self) -> Decimal:
        return max(self.required - self.paid, ZERO)

    @property
    def name(self) -> str:
        return f"Q{self.n}"


@dataclass
class Estimate:
    year: int
    as_of: date
    profit_so_far: Decimal = ZERO
    profit_year: Decimal = ZERO         # the whole year, projected until it's over
    projected: bool = True
    tax: Household | None = None
    last_year_tax: Decimal = ZERO       # 0 = not set
    last_year_share: Decimal = Decimal("1.00")
    wage_base: Decimal = ZERO
    wage_base_known: bool = True
    quarters: list[Quarter] = field(default_factory=list)
    payments: list[tuple["AccountEntry", int]] = field(default_factory=list)       # this year's, with the quarter
    other_payments: list[tuple["AccountEntry", int, int]] = field(default_factory=list)   # (entry, year, quarter)

    @property
    def total_tax(self) -> Decimal:
        return self.tax.total if self.tax else ZERO

    @property
    def withholding(self) -> Decimal:
        return self.tax.withholding if self.tax else ZERO

    @property
    def current_year_rule(self) -> Decimal:
        return _cents(self.total_tax * CURRENT_YEAR_SHARE)

    @property
    def safe_harbor(self) -> Decimal | None:
        return _cents(self.last_year_tax * self.last_year_share) if self.last_year_tax > 0 else None

    @property
    def under_minimum(self) -> bool:
        """Less than $1,000 owed after withholding: no estimated payments are required."""
        return self.total_tax - self.withholding < REQUIRED_MINIMUM

    @property
    def required_year(self) -> Decimal:
        """Estimated payments needed over the year to avoid the penalty: the smaller of the two rules, less
        withholding (none when under $1,000 is owed after withholding)."""
        if self.under_minimum:
            return ZERO
        sh = self.safe_harbor
        rule = self.current_year_rule if sh is None else min(self.current_year_rule, sh)
        return max(rule - self.withholding, ZERO)

    @property
    def paid(self) -> Decimal:
        return sum((e.amount for e, _q in self.payments), ZERO)

    @property
    def next_quarter(self) -> Quarter | None:
        """The first quarter whose due date hasn't passed (as of `as_of`)."""
        return next((q for q in self.quarters if q.due >= self.as_of), None)


def estimate(book: "TimecardBook", as_of: date | None = None) -> Estimate:
    """The estimate for the workbook's year as of `as_of` (default today, kept within the year)."""
    co = book.company
    year = co.year
    jan1, dec31 = date(year, 1, 1), date(year, 12, 31)
    today = as_of or date.today()
    through = min(max(today, jan1), dec31)
    e = Estimate(year, today)
    e.wage_base, e.wage_base_known = wage_base(year)
    if today >= jan1:
        e.profit_so_far = dashboard.money_between(book, jan1, through).profit
    e.projected = today < dec31
    if not e.projected:
        e.profit_year = e.profit_so_far
    elif today >= jan1:
        days = (through - jan1).days + 1
        e.profit_year = _cents(e.profit_so_far * (366 if calendar.isleap(year) else 365) / days)
    amount = lambda x: _cents(Decimal(str(max(x, 0.0))))   # noqa: E731
    e.tax = household_tax(year, co.est_tax_filing_status, e.profit_year, amount(co.est_tax_other_income),
                          amount(co.est_tax_deductions), amount(co.est_tax_credits), amount(co.est_tax_withholding))
    e.last_year_tax = amount(co.est_tax_last_year)
    e.last_year_share = HIGH_INCOME_SHARE if co.est_tax_110 else Decimal("1.00")

    by_quarter = [ZERO] * 4
    for m in sorted(book.account_entries, key=lambda m: (m.entry_date, m.entry_id)):
        if m.kind != money.ESTIMATED_TAX or m.carried:
            continue
        y, q = payment_quarter(m, year)
        if y == year:
            e.payments.append((m, q))
            by_quarter[q - 1] += m.amount
        else:
            e.other_payments.append((m, y, q))

    paid = ZERO
    for n, first, last, _due in QUARTERS:
        start, end = date(year, first, 1), date(year, last, calendar.monthrange(year, last)[1])
        paid += by_quarter[n - 1]
        q = Quarter(n, start, end, due_date(year, n), _cents(e.required_year * n / 4), paid)
        if today >= end:
            q.profit = dashboard.money_between(book, jan1, end).profit
        e.quarters.append(q)
    return e


# --------------------------------------------------------------------------- output (layer 4)

def render(book: "TimecardBook", out_path, as_of: date | None = None):
    """The estimate as a PDF: this year's tax, what to pay by each due date, the payments recorded, and notes."""
    from html import escape

    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer

    from . import calc, reports
    e = estimate(book, as_of)
    m = lambda x: calc.fmt_money(x, symbol="")   # noqa: E731
    d = lambda x: x.strftime("%m/%d/%Y")          # noqa: E731
    head, note = reports.pdf_styles()
    body = reports.pdf_cell
    story = []

    nq = e.next_quarter
    if nq is not None and e.as_of <= nq.due:
        story.append(Paragraph(escape(f"Next: {nq.name} due {d(nq.due)}, pay {m(nq.to_pay)}"
                                      + ("" if nq.to_pay else " (already paid enough)")), head))
        story.append(Spacer(1, 0.08 * inch))

    t = e.tax
    so_far = (f"through {d(min(e.as_of, date(e.year, 12, 31)))}" if e.as_of >= date(e.year, 1, 1)
              else "(the year hasn't started)")
    sub = lambda text: body("      " + text, grey=True)   # noqa: E731
    rows = [["", "Amount"],
            [body(f"Business profit so far, {so_far}"), m(e.profit_so_far)],
            [body("Business profit for the year" + (" (projected from the profit so far)" if e.projected else "")),
             m(e.profit_year)],
            [body("Self-employment tax (Schedule SE: 15.3% of 92.35% of the profit; Social Security part up to "
                  f"{m(e.wage_base)})"), m(t.se_tax)]]
    if t.additional_medicare:
        rows.append([body("Additional Medicare tax (0.9% over the threshold for your filing status)"),
                     m(t.additional_medicare)])
    rows += [[body("Adjusted gross income: profit, less half the self-employment tax, plus other income "
                   f"({m(t.other_income)})"), m(t.agi)],
             [sub(("Standard deduction" if t.standard else "Your deductions") + f" ({t.status})"),
              f"-{m(t.deduction)}"],
             [sub(f"Qualified business income deduction (20% of {m(t.qbi)}, limited by income)"),
              f"-{m(t.qbi_deduction)}"],
             [body("Taxable income"), m(t.taxable)],
             [body(f"Income tax ({t.tables_year} rates for {t.status}; top rate reached "
                   f"{t.marginal_rate * 100:.0f}%)"), m(t.bracket_tax)]]
    if t.credits:
        rows.append([sub("Credits"), f"-{m(min(t.credits, t.bracket_tax))}"])
    rows.append([body(f"Estimated federal tax for {e.year}"), m(e.total_tax)])
    if t.withholding:
        rows += [[sub("Withheld from other income (counts as paid)"), f"-{m(t.withholding)}"],
                 [body("Left to pay with estimated payments or the return"),
                  m(max(e.total_tax - t.withholding, ZERO))]]
    story += [Paragraph(f"Estimated tax for {e.year}", head), reports.pdf_table(book, rows, [5.0, 1.5]),
              Spacer(1, 0.2 * inch)]

    story.append(Paragraph("What to pay by each due date", head))
    sh = e.safe_harbor
    if e.under_minimum:
        rule = (f"Under {m(REQUIRED_MINIMUM)} is owed after withholding, so no estimated payments are required "
                "this year (anything still owed is paid with the return).")
    else:
        rule = f"90% of this year's estimated tax is {m(e.current_year_rule)}"
        if sh is None:
            rule += (". Enter last year's total tax in Company Settings (Estimated tax) to also use the last-year "
                     "rule, which is often smaller")
        else:
            rule += f"; {e.last_year_share * 100:.0f}% of last year's tax is {m(sh)}"
        rule += (f". Paying the smaller{', less withholding' if t.withholding else ''}, {m(e.required_year)}, in "
                 "four parts by the due dates avoids an underpayment penalty.")
    story += [body(rule), Spacer(1, 0.08 * inch)]
    rows = [["Quarter", "Income from", "Due", "Paid by then", "Paid so far", "Still to pay"]]
    for q in e.quarters:
        rows.append([q.name, f"{q.start:%b %d} - {q.end:%b %d}", d(q.due), m(q.required), m(q.paid), m(q.to_pay)])
    rows.append(["Year", "", "", m(e.required_year), m(e.paid), m(max(e.required_year - e.paid, ZERO))])
    story += [reports.pdf_table(book, rows, [0.8, 1.4, 1.0, 1.2, 1.1, 1.1], text_cols=3), Spacer(1, 0.1 * inch)]
    owed = max(e.total_tax - t.withholding, ZERO)
    if owed > e.required_year:
        story.append(body(f"To owe nothing more in April, pay toward the whole estimate instead: about "
                          f"{m(_cents(owed / 4))} a quarter."))
    story.append(Spacer(1, 0.2 * inch))

    story.append(Paragraph("Payments recorded (Accounts, Money Out, kind “Estimated tax”)", head))
    if e.payments or e.other_payments:
        rows = [["Date", "For", "Memo", "Amount"]]
        rows += [[d(p.entry_date), f"{e.year} Q{q}", body(p.memo), m(p.amount)] for p, q in e.payments]
        rows += [[d(p.entry_date), f"{y} Q{q}", body(p.memo), m(p.amount)] for p, y, q in e.other_payments]
        story.append(reports.pdf_table(book, rows, [1.0, 0.9, 3.4, 1.2], text_cols=3, total_row=False))
    else:
        story.append(body("None yet."))

    notes = [f"Rates, the standard deduction and the qualified business income limits are the {t.tables_year} "
             "figures" + ("" if t.tables_known else f" (the latest TimeBooks knows; {e.year}'s may differ)")
             + f"; the Social Security wage base is {m(e.wage_base)}"
             + ("" if e.wage_base_known else " (the latest TimeBooks knows)") + ".",
             "Company Settings (Estimated tax) holds the filing status, the household's other taxable income and "
             "what was withheld from it, deductions if you itemize, credits, and last year's tax.",
             "Not included: state tax, the alternative minimum tax, lower rates on capital gains and qualified "
             "dividends, the net investment income tax, and self-employed health insurance or retirement "
             "deductions. The qualified business income deduction assumes no W-2 wages and leaves out property.",
             "A payment's memo like \u201c2026 Q1\u201d says which quarter it's for. The 4th quarter is due in "
             "January, so a payment made then is recorded in next year's workbook.",
             "This is an estimate from your books to help plan payments, not tax advice. Check the amounts with your "
             "tax professional; pay at IRS.gov/payments."]
    story += [Spacer(1, 0.2 * inch)] + [Paragraph(escape(text), note) for text in notes]
    return reports.render_story(book, out_path, f"Estimated Tax  {e.year}", date(e.year, 1, 1),
                                date(e.year, 12, 31), story)
