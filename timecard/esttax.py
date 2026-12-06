"""Quarterly estimated tax helper (1.9): what the owner should have paid toward this year's federal tax by each
Form 1040-ES due date, from the books, and what's been paid.

A sole proprietor pays tax on the business profit through the year. This works it out the way the 1040-ES worksheet
does, simplified:

  * profit = the Profit & Loss profit (dashboard.money_between: sales before tax - expenses - payroll, cash basis).
    Before the year is over the full year is projected from the profit so far (profit so far / days so far x days in
    the year)
  * self-employment tax = 15.3% of 92.35% of the profit (12.4% Social Security up to the year's wage base, 2.9%
    Medicare); none under $400. The 0.9% Additional Medicare tax isn't included
  * income tax = (profit - half the self-employment tax) x Company.est_tax_rate. The rate is the owner's own estimate
    from their tax professional (it depends on the whole household's income, deductions and credits)
  * to avoid an underpayment penalty, by each due date a quarter of the smaller of: 90% of this year's tax, or 100%
    of last year's total tax (110% if last year's AGI was over $150,000; Company.est_tax_last_year / est_tax_110)
    should be paid (the regular installment method)
  * payments are Accounts > Money Out entries of kind "Estimated tax". A memo like "2026 Q1" says which year and
    quarter it's for; without one, a payment counts toward the quarter whose due date comes next, and one made in
    January counts for last year's 4th quarter
  * due dates are Apr 15, Jun 15, Sep 15 and Jan 15, moved to the next business day after a weekend or a
    Washington DC holiday (Emancipation Day, Martin Luther King Jr. Day). State estimated tax isn't included

Nothing here is tax advice: the report says so and points to the tax professional.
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

# Social Security wage base by year (SSA). A year not listed uses the latest one, and the report says so.
SS_WAGE_BASE = {2024: Decimal("168600"), 2025: Decimal("176100"), 2026: Decimal("184500")}
SE_EARNINGS_SHARE = Decimal("0.9235")
SS_RATE = Decimal("0.124")
MEDICARE_RATE = Decimal("0.029")
SE_MINIMUM = Decimal("400")
CURRENT_YEAR_SHARE = Decimal("0.90")
HIGH_INCOME_SHARE = Decimal("1.10")

# (quarter, first month, last month of the income it covers, due month and day; quarter 4 is due the next January)
QUARTERS = ((1, 1, 3, (4, 15)), (2, 4, 5, (6, 15)), (3, 6, 8, (9, 15)), (4, 9, 12, (1, 15)))
_QUARTER_MEMO = (re.compile(r"\b(20\d\d)\s*[-/ ]?\s*Q\s*([1-4])\b", re.I),     # 2026 Q1, 2026-Q1
                 re.compile(r"\bQ\s*([1-4])\s*[-/ ]?\s*(20\d\d)\b", re.I))     # Q1 2026


def _cents(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def wage_base(year: int) -> tuple[Decimal, bool]:
    """The year's Social Security wage base, and whether it's known for that year (else the latest one)."""
    if year in SS_WAGE_BASE:
        return SS_WAGE_BASE[year], True
    return SS_WAGE_BASE[max(SS_WAGE_BASE)], False


def se_tax(profit: Decimal, year: int) -> Decimal:
    """Self-employment tax on a year's business profit (Schedule SE, simplified: no wages from a job)."""
    earnings = profit * SE_EARNINGS_SHARE
    if earnings < SE_MINIMUM:
        return ZERO
    base, _known = wage_base(year)
    return _cents(min(earnings, base) * SS_RATE + earnings * MEDICARE_RATE)


def income_tax(profit: Decimal, se: Decimal, rate_pct: float) -> Decimal:
    """Income tax on the profit at the owner's rate, after the deduction for half the self-employment tax."""
    taxable = profit - se / 2
    return _cents(max(taxable, ZERO) * Decimal(str(max(rate_pct, 0.0))) / 100)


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
    rate: float
    profit_so_far: Decimal = ZERO
    profit_year: Decimal = ZERO         # the whole year, projected until it's over
    projected: bool = True
    se_tax: Decimal = ZERO
    income_tax: Decimal = ZERO
    last_year_tax: Decimal = ZERO       # 0 = not set
    last_year_share: Decimal = Decimal("1.00")
    wage_base: Decimal = ZERO
    wage_base_known: bool = True
    quarters: list[Quarter] = field(default_factory=list)
    payments: list[tuple["AccountEntry", int]] = field(default_factory=list)       # this year's, with the quarter
    other_payments: list[tuple["AccountEntry", int, int]] = field(default_factory=list)   # (entry, year, quarter)

    @property
    def total_tax(self) -> Decimal:
        return self.se_tax + self.income_tax

    @property
    def current_year_rule(self) -> Decimal:
        return _cents(self.total_tax * CURRENT_YEAR_SHARE)

    @property
    def safe_harbor(self) -> Decimal | None:
        return _cents(self.last_year_tax * self.last_year_share) if self.last_year_tax > 0 else None

    @property
    def required_year(self) -> Decimal:
        """What has to be paid over the year to avoid the penalty: the smaller of the two rules."""
        sh = self.safe_harbor
        return self.current_year_rule if sh is None else min(self.current_year_rule, sh)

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
    e = Estimate(year, today, co.est_tax_rate)
    e.wage_base, e.wage_base_known = wage_base(year)
    if today >= jan1:
        e.profit_so_far = dashboard.money_between(book, jan1, through).profit
    e.projected = today < dec31
    if not e.projected:
        e.profit_year = e.profit_so_far
    elif today >= jan1:
        days = (through - jan1).days + 1
        e.profit_year = _cents(e.profit_so_far * (366 if calendar.isleap(year) else 365) / days)
    e.se_tax = se_tax(max(e.profit_year, ZERO), year)
    e.income_tax = income_tax(max(e.profit_year, ZERO), e.se_tax, co.est_tax_rate)
    e.last_year_tax = _cents(Decimal(str(max(co.est_tax_last_year, 0.0))))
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

    so_far = (f"through {d(min(e.as_of, date(e.year, 12, 31)))}" if e.as_of >= date(e.year, 1, 1)
              else "(the year hasn't started)")
    rows = [["", "Amount"],
            [body(f"Profit so far, {so_far}"), m(e.profit_so_far)],
            [body("Profit for the year" + (" (projected from the profit so far)" if e.projected else "")),
             m(e.profit_year)],
            [body("Self-employment tax (15.3% of 92.35% of the profit)"), m(e.se_tax)],
            [body(f"Income tax at your rate of {e.rate:g}% (after deducting half the self-employment tax)"),
             m(e.income_tax)],
            [body(f"Estimated federal tax for {e.year}"), m(e.total_tax)]]
    story += [Paragraph(f"Estimated tax for {e.year}", head), reports.pdf_table(book, rows, [5.0, 1.5]),
              Spacer(1, 0.2 * inch)]

    story.append(Paragraph("What to pay by each due date", head))
    sh = e.safe_harbor
    rule = f"90% of this year's estimated tax is {m(e.current_year_rule)}"
    if sh is None:
        rule += (". Enter last year's total tax in Company Settings (Pay) to also use the last-year rule, which is "
                 "often smaller.")
    else:
        rule += (f"; {e.last_year_share * 100:.0f}% of last year's tax is {m(sh)}. Paying the smaller, "
                 f"{m(e.required_year)}, in four parts avoids an underpayment penalty.")
    story += [body(rule), Spacer(1, 0.08 * inch)]
    rows = [["Quarter", "Income from", "Due", "Paid by then", "Paid so far", "Still to pay"]]
    for q in e.quarters:
        rows.append([q.name, f"{q.start:%b %d} - {q.end:%b %d}", d(q.due), m(q.required), m(q.paid), m(q.to_pay)])
    rows.append(["Year", "", "", m(e.required_year), m(e.paid), m(max(e.required_year - e.paid, ZERO))])
    story += [reports.pdf_table(book, rows, [0.8, 1.4, 1.0, 1.2, 1.1, 1.1], text_cols=3), Spacer(1, 0.1 * inch)]
    if e.total_tax > e.required_year:
        story.append(body(f"To owe nothing more in April, pay toward the whole estimate instead: about "
                          f"{m(_cents(e.total_tax / 4))} a quarter."))
    story.append(Spacer(1, 0.2 * inch))

    story.append(Paragraph("Payments recorded (Accounts, Money Out, kind “Estimated tax”)", head))
    if e.payments or e.other_payments:
        rows = [["Date", "For", "Memo", "Amount"]]
        rows += [[d(p.entry_date), f"{e.year} Q{q}", body(p.memo), m(p.amount)] for p, q in e.payments]
        rows += [[d(p.entry_date), f"{y} Q{q}", body(p.memo), m(p.amount)] for p, y, q in e.other_payments]
        story.append(reports.pdf_table(book, rows, [1.0, 0.9, 3.4, 1.2], text_cols=3, total_row=False))
    else:
        story.append(body("None yet."))

    notes = [f"Self-employment tax uses the {e.year} Social Security wage base of {m(e.wage_base)}"
             + ("" if e.wage_base_known else " (the latest TimeBooks knows; check this year's)") + ".",
             "Not included: state estimated tax, wages from a job, other income, the Qualified Business Income "
             "deduction, the 0.9% Additional Medicare tax and credits. Your tax professional's rate should allow "
             "for these.",
             "A payment's memo like “2026 Q1” says which quarter it's for. The 4th quarter is due in "
             "January, so a payment made then is recorded in next year's workbook.",
             "This is an estimate from your books to help plan payments, not tax advice. Check the amounts with your "
             "tax professional; pay at IRS.gov/payments."]
    story += [Spacer(1, 0.2 * inch)] + [Paragraph(escape(t), note) for t in notes]
    return reports.render_story(book, out_path, f"Estimated Tax  {e.year}", date(e.year, 1, 1),
                                date(e.year, 12, 31), story)
