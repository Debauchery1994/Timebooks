"""Business rules: time parsing, hours, overtime, pay periods, pay, withholding, words.

All money and hours are Decimal. Money is quantized to cents with ROUND_HALF_UP.
"""
from __future__ import annotations

import calendar
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .models import CENT, ZERO, Company, Employee, HoursSummary, PayrollRecord, TimeEntry, YtdTotals

PAY_PERIODS = ("Weekly", "Biweekly", "Semimonthly", "Monthly")
WEEK_STARTS = ("Monday", "Sunday")


def money(x) -> Decimal:
    """Quantize to cents, ROUND_HALF_UP. Floats go through str() to avoid binary noise."""
    if not isinstance(x, Decimal):
        x = Decimal(str(x)) if isinstance(x, float) else Decimal(x)
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def fmt_money(x, symbol: str = "$") -> str:
    """Money as text, rounded like money(): "$1,234.50" (symbol="" for the bare number on checks)."""
    return f"{symbol}{money(x):,.2f}"


def to_decimal(x: float | int | Decimal | str | None) -> Decimal:
    """Any number (or None, as 0) as a Decimal, through its text so 0.1 stays 0.1."""
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x if x is not None else 0))


def _hours2(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- time text

# "8:30" / "8.30" (separated) or a bare 1-4 digit run ("8", "830", "1715").
_TIME_RE = re.compile(
    r"^(?:(?P<h>\d{1,2})[:.](?P<m>\d{2})|(?P<digits>\d{1,4}))\s*(?P<ap>a|p|am|pm|a\.m\.|p\.m\.)?$"
)


def parse_time(text: str, after: time | None = None) -> time | None:
    """Parse tolerant clock text: "8", "8:30", "830a", "5:15 pm", "17:15", "12a", "12p".

    Empty/blank -> None. Without am/pm the hour is read as 24-hour (0-23), except that when
    `after` (the preceding punch) is given, a 1-11 o'clock time that would land at or before it
    is read as PM if that lands after it, so In "8" / Out "5" means 8 AM to 5 PM.
    Raises ValueError on anything unparseable.
    """
    s = (text or "").strip().lower()
    if not s:
        return None
    s = re.sub(r"\s+", " ", s)
    m = _TIME_RE.match(s)
    if not m:
        raise ValueError(f"Not a time: {text!r}")
    if m.group("digits"):
        digits = m.group("digits")
        hour, minute = (int(digits), 0) if len(digits) <= 2 else (int(digits[:-2]), int(digits[-2:]))
    else:
        hour, minute = int(m.group("h")), int(m.group("m"))
    ap = m.group("ap")
    if minute > 59:
        raise ValueError(f"Not a time: {text!r}")
    if ap:
        if not 1 <= hour <= 12:
            raise ValueError(f"Not a time: {text!r}")
        if ap.startswith("a"):
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
    elif hour > 23:
        raise ValueError(f"Not a time: {text!r}")
    elif after is not None and 1 <= hour <= 11 and time(hour, minute) <= after < time(hour + 12, minute):
        hour += 12
    return time(hour, minute)


def format_time(t: time | None) -> str:
    """"8:30 AM"; "" for None."""
    if t is None:
        return ""
    h12 = t.hour % 12 or 12
    return f"{h12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


# ---------------------------------------------------------------- hours

def _pair_seconds(t_in: time | None, t_out: time | None) -> int:
    if t_in is None or t_out is None:
        return 0
    secs_in = t_in.hour * 3600 + t_in.minute * 60 + t_in.second
    secs_out = t_out.hour * 3600 + t_out.minute * 60 + t_out.second
    return (secs_out - secs_in) % 86400  # Out earlier than In crosses midnight


def pair_hours(t_in: time | None, t_out: time | None) -> Decimal:
    """Hours between a punch pair, 2 dp; 0 if either is missing."""
    return _hours2(Decimal(_pair_seconds(t_in, t_out)) / 3600)


UNPAID_LEAVE, NO_SHOW = "Unpaid leave", "No call no show"
HOURS_TYPES = ("Worked", "PTO", "Holiday", "Sick", "Closed", UNPAID_LEAVE, NO_SHOW)
LEAVE_TYPES = ("PTO", "Holiday", "Sick")
# time off whose hours fill in from Company Settings when the type is chosen; a Sick day's hours are typed in, if any
# (owner, 2026-12-04: filling them in was paying sick hours nobody meant to pay)
AUTO_HOURS_TYPES = ("PTO", "Holiday")
# 0-hour days, never paid as time off: the business was closed, or the person was off without pay (1.7: unpaid leave,
# and no call no show, which is only tracked: it doesn't change anyone's pay)
ZERO_TYPES = ("Closed", UNPAID_LEAVE, NO_SHOW)
WORKDAYS_PER_WEEK = 5   # Mon-Fri: the "working days" of the unpaid leave rule (each one is its share of salary)


def hours_type(e: TimeEntry) -> str:
    """The entry's hours type, normalised to one of HOURS_TYPES ("Worked" when blank or unknown)."""
    t = (e.hours_type or "").strip().lower()
    return next((h for h in HOURS_TYPES if h.lower() == t), "Worked")


def is_leave(e: TimeEntry) -> bool:
    """PTO / Holiday / Sick (time off)."""
    return hours_type(e) in LEAVE_TYPES


def is_closed(e: TimeEntry) -> bool:
    """The business was closed that day: 0 hours."""
    return hours_type(e) == "Closed"


def is_zero_day(e: TimeEntry) -> bool:
    """A 0-hour day: Closed, Unpaid leave or No call no show."""
    return hours_type(e) in ZERO_TYPES


def unpaid_salary_days(entries: list[TimeEntry], start: date, end: date) -> tuple[int, int]:
    """(unpaid working days, working days) of a salaried person's pay period start..end (1.7, owner's rule): each
    working day (Mon-Fri) marked Unpaid leave takes its share off the period's salary, so 4 of 5 days unpaid in a
    weekly period pays 1/5 of it, and every working day unpaid pays nothing. Unpaid leave on a weekend changes
    nothing."""
    unpaid_on = {e.work_date for e in entries if hours_type(e) == UNPAID_LEAVE}
    workdays = unpaid = 0
    d = start
    while d <= end:
        if d.weekday() < WORKDAYS_PER_WEEK:
            workdays += 1
            unpaid += d in unpaid_on
        d += timedelta(days=1)
    return unpaid, workdays


def leave_default_hours(company: Company, kind: str) -> Decimal:
    """Company Settings hours for a PTO / Holiday / Sick day (0 for Worked or Closed), 2 dp, 0-24."""
    value = getattr(company, f"{kind.lower()}_hours", 0) if kind in LEAVE_TYPES else 0
    return _hours2(min(max(to_decimal(value or 0), ZERO), Decimal(24)))


def leave_is_paid(company: Company, kind: str) -> bool:
    """Whether hourly people are paid for this kind of time off (Company Settings)."""
    return kind in LEAVE_TYPES and bool(getattr(company, f"{kind.lower()}_paid", False))


def entry_hours(e: TimeEntry) -> Decimal:
    """All hours on the day: the hours typed in when set, else complete pairs minus the lunch deduct; 0 on a Closed
    day (or Unpaid leave / No call no show). Never negative, 2 dp."""
    if is_zero_day(e):
        return ZERO
    if e.salary_hours is not None:
        return _hours2(max(Decimal(str(e.salary_hours)), ZERO))
    secs = _pair_seconds(e.in1, e.out1) + _pair_seconds(e.in2, e.out2) + _pair_seconds(e.in3, e.out3)
    secs -= int(e.lunch_deduct_min or 0) * 60
    return _hours2(Decimal(max(secs, 0)) / 3600)


def day_hours(e: TimeEntry) -> Decimal:
    """Hours WORKED on the day (what pay, overtime, the Year Log and statements count): entry_hours, or 0 for a
    PTO / Holiday / Sick day."""
    return ZERO if is_leave(e) else entry_hours(e)


def leave_hours(e: TimeEntry) -> Decimal:
    """PTO / Holiday / Sick hours on the day (0 for a worked day): only the hours typed in (or filled in for PTO /
    Holiday), never clock times left on the day (1.7: a Sick day with old punches mustn't pay them as sick hours)."""
    if not is_leave(e) or e.salary_hours is None:
        return ZERO
    return _hours2(max(Decimal(str(e.salary_hours)), ZERO))


def parse_hours(text: str) -> Decimal | None:
    """Typed hours: "8", "7.5", "7:30" (h:mm) -> Decimal 2 dp; "" -> None. ValueError for junk or over 24."""
    text = (text or "").strip()
    if not text:
        return None
    m = re.fullmatch(r"(\d{1,2}):([0-5]\d)", text)
    try:
        value = Decimal(int(m[1])) + Decimal(int(m[2])) / 60 if m else Decimal(text)
    except ArithmeticError:
        raise ValueError(f"'{text}' is not a number of hours") from None
    if not value.is_finite() or value < 0 or value > 24:
        raise ValueError(f"'{text}' is not a number of hours between 0 and 24")
    return _hours2(value)


# ---------------------------------------------------------------- periods

def week_start_for(d: date, week_start: str) -> date:
    """The first day ("Monday" or "Sunday") of the workweek containing d."""
    first = 6 if week_start.strip().lower().startswith("sun") else 0
    return d - timedelta(days=(d.weekday() - first) % 7)


def period_for(d: date, company: Company) -> tuple[date, date]:
    """Pay period (start, end) inclusive that contains d."""
    kind = company.pay_period.strip().lower()
    if kind == "weekly":
        start = week_start_for(d, company.week_start)
        return start, start + timedelta(days=6)
    if kind == "biweekly":
        anchor = week_start_for(date(company.year, 1, 1), company.week_start)
        start = anchor + timedelta(days=14 * ((d - anchor).days // 14))
        return start, start + timedelta(days=13)
    last_day = calendar.monthrange(d.year, d.month)[1]
    if kind == "semimonthly":
        if d.day <= 15:
            return date(d.year, d.month, 1), date(d.year, d.month, 15)
        return date(d.year, d.month, 16), date(d.year, d.month, last_day)
    if kind == "monthly":
        return date(d.year, d.month, 1), date(d.year, d.month, last_day)
    raise ValueError(f"Unknown pay period: {company.pay_period!r}")


def periods_in_year(company: Company) -> list[tuple[date, date]]:
    """Every pay period that touches company.year, in order."""
    periods: list[tuple[date, date]] = []
    year_end = date(company.year, 12, 31)
    start, end = period_for(date(company.year, 1, 1), company)
    while start <= year_end:
        periods.append((start, end))
        start, end = period_for(end + timedelta(days=1), company)
    return periods


@dataclass
class PeriodLog:
    """One employee's days in one pay period (a Year Log row)."""
    start: date
    end: date
    employee_id: str
    entries: list[TimeEntry] = field(default_factory=list)

    @property
    def hours(self) -> Decimal:
        return sum((day_hours(e) for e in self.entries), ZERO)

    @property
    def lunch_minutes(self) -> int:
        return sum(int(e.lunch_deduct_min or 0) for e in self.entries)

    @property
    def leave_hours(self) -> Decimal:
        return sum((leave_hours(e) for e in self.entries), ZERO)

    def leave_text(self) -> str:
        """Leave hours by type, plus closed days, e.g. 'PTO 8.00, Sick 4.00, Closed 1 day' ('' when none)."""
        totals: dict[str, Decimal] = {}
        for e in self.entries:
            if is_leave(e):
                totals[hours_type(e)] = totals.get(hours_type(e), ZERO) + leave_hours(e)
        parts = [f"{t} {totals[t]:.2f}" for t in LEAVE_TYPES if t in totals]
        for kind in ZERO_TYPES:
            n = sum(1 for e in self.entries if hours_type(e) == kind)
            if n:
                parts.append(f"{kind} {n} day{'s' if n != 1 else ''}")
        return ", ".join(parts)

    def notes_text(self) -> str:
        """Every day's note in the period, labelled with its day: 'Mon 10/20: picked up tile; Wed 10/22: ...'."""
        return "; ".join(f"{e.work_date:%a %m/%d}: {e.notes.strip()}" for e in self.entries if e.notes.strip())


def period_log(entries: list[TimeEntry], company: Company) -> list[PeriodLog]:
    """Group entries by (pay period, employee), each group's days in date order; groups in period then id order."""
    groups: dict[tuple[date, str], PeriodLog] = {}
    for e in sorted(entries, key=lambda e: (e.work_date, e.employee_id)):
        start, end = period_for(e.work_date, company)
        groups.setdefault((start, e.employee_id), PeriodLog(start, end, e.employee_id)).entries.append(e)
    return [groups[k] for k in sorted(groups)]


def summarize_hours(entries: list[TimeEntry], company: Company,
                    start: date, end: date) -> HoursSummary:
    """Regular/OT for entries within [start, end], OT computed per workweek on in-period days, plus the paid time
    off hours (never counted toward overtime).

    With company.overtime_enabled off (the contractor default) every hour is regular.
    """
    threshold = to_decimal(company.overtime_threshold_weekly) if company.overtime_enabled else Decimal("Infinity")
    weeks: dict[date, Decimal] = defaultdict(lambda: ZERO)
    summary = HoursSummary()
    for e in entries:
        if start <= e.work_date <= end:
            weeks[week_start_for(e.work_date, company.week_start)] += day_hours(e)
            if is_leave(e) and leave_is_paid(company, hours_type(e)):
                summary.paid_leave += leave_hours(e)
    for ws in sorted(weeks):
        total = weeks[ws]
        ot = max(total - threshold, ZERO)
        summary.regular += total - ot
        summary.overtime += ot
        summary.by_week.append((ws, total))
    return summary


# ---------------------------------------------------------------- pay

PERIODS_PER_YEAR = {"weekly": 52, "biweekly": 26, "semimonthly": 24, "monthly": 12}


def salary_per_period(annual: Decimal, company: Company) -> Decimal:
    """Equal share of an annual salary for one pay period (Salary pay_rate is the annual amount)."""
    return money(to_decimal(annual) / PERIODS_PER_YEAR.get(company.pay_period.strip().lower(), 52))


def is_flat_rate(employee: Employee) -> bool:
    """Paid for work done: book hours on repair orders x the flat rate (1.6)."""
    return (employee.pay_type or "").strip().lower() == "flat rate"


def is_owner(employee: Employee) -> bool:
    """An owner (sole proprietor) takes draws, not pay: no payroll checks and no 1099."""
    return (employee.pay_type or "").strip().lower() == "owner"


def salary_is_per_period(employee: Employee) -> bool:
    """True when a salaried employee's pay_rate is the amount per pay period rather than per year."""
    return (employee.salary_basis or "").strip().lower().replace(" ", "") == "perperiod"


def salary_check_amount(employee: Employee, company: Company) -> Decimal:
    """One pay period's salary: the rate itself when entered per pay period, else annual / periods per year."""
    if salary_is_per_period(employee):
        return money(employee.pay_rate)
    return salary_per_period(employee.pay_rate, company)


def compute_payroll(employee: Employee, hours: HoursSummary, company: Company, *,
                    check_number: int, check_date: date, period_start: date, period_end: date,
                    other_deductions: Decimal = ZERO, memo: str = "",
                    advance_repaid: Decimal = ZERO, book_hours: Decimal = ZERO,
                    pto_hours: Decimal = ZERO, unpaid_days: tuple[int, int] = (0, 0)) -> PayrollRecord:
    """Gross, flat-percent withholding estimate and net for one employee/period. Hourly people are also paid for
    paid time off hours at their regular rate; salaried pay is the salary whatever the hours. A cash advance paid
    back (`advance_repaid`) comes off the net, not the gross. A flat-rate worker is paid `book_hours` x the flat rate,
    plus `pto_hours` x their negotiated PTO rate; clock hours, overtime, holiday and sick days don't pay them.
    `unpaid_days` = (unpaid working days, working days) from unpaid_salary_days: a salaried check loses that share
    (one unpaid day in a weekly period pays 4/5; a biweekly period with 5 unpaid days pays half)."""
    rate = to_decimal(employee.pay_rate)
    flat = is_flat_rate(employee)
    if flat:
        regular_pay, overtime_pay = money(to_decimal(book_hours) * rate), money(0)
        leave_pay = money(to_decimal(pto_hours) * to_decimal(employee.pto_rate))
    elif employee.pay_type.strip().lower() == "salary":
        salary = salary_check_amount(employee, company)
        off, workdays = unpaid_days
        if off and workdays:
            salary = money(salary * (workdays - off) / workdays)
        regular_pay, overtime_pay, leave_pay = salary, money(0), money(0)
    else:
        regular_pay = money(hours.regular * rate)
        overtime_pay = money(hours.overtime * rate * to_decimal(company.overtime_multiplier))
        leave_pay = money(hours.paid_leave * rate)
    gross = regular_pay + overtime_pay + leave_pay

    def pct(p: float) -> Decimal:
        return money(gross * to_decimal(p) / 100)

    federal = pct(company.federal_withholding_pct)
    state = pct(company.state_withholding_pct)
    ss = pct(company.social_security_pct)
    medicare = pct(company.medicare_pct)
    other = money(other_deductions)
    advance = money(advance_repaid)
    net = money(gross - federal - state - ss - medicare - other - advance)
    return PayrollRecord(
        check_number=check_number,
        check_date=check_date,
        period_start=period_start,
        period_end=period_end,
        employee_id=employee.employee_id,
        employee_name=employee.full_name,
        regular_hours=_hours2(to_decimal(book_hours) if flat else hours.regular),
        overtime_hours=_hours2(ZERO if flat else hours.overtime),
        regular_pay=regular_pay,
        overtime_pay=overtime_pay,
        gross_pay=gross,
        federal_tax=federal,
        state_tax=state,
        social_security=ss,
        medicare=medicare,
        other_deductions=other,
        net_pay=net,
        memo=memo,
        leave_hours=_hours2(to_decimal(pto_hours) if flat else hours.paid_leave),
        leave_pay=leave_pay,
        advance_repaid=advance,
    )


def ytd_totals(records: list[PayrollRecord], employee_id: str, through: date,
               entries: list[TimeEntry] | None = None) -> YtdTotals:
    """Totals for checks dated Jan 1..through of through.year, excluding voided.

    Hours come from day_hours over entries when given, else from the checks' reg+OT hours.
    """
    jan1 = date(through.year, 1, 1)
    t = YtdTotals()
    for r in records:
        if r.voided or r.employee_id != employee_id or not jan1 <= r.check_date <= through:
            continue
        t.gross_pay += r.gross_pay
        t.federal_tax += r.federal_tax
        t.state_tax += r.state_tax
        t.social_security += r.social_security
        t.medicare += r.medicare
        t.other_deductions += r.other_deductions
        t.net_pay += r.net_pay
        t.leave_hours += r.leave_hours
        if entries is None:
            t.hours += r.regular_hours + r.overtime_hours
    if entries is not None:
        t.hours = sum((day_hours(e) for e in entries
                       if e.employee_id == employee_id and jan1 <= e.work_date <= through), ZERO)
    return t


def ytd_through_check(records: list[PayrollRecord], rec: PayrollRecord) -> YtdTotals:
    """The year so far as of check `rec`, itself included (for its stub, 1.10). Later checks are left out, also ones
    with the same date, so a reprint shows what the first printing did."""
    upto = [r for r in records if r.check_number != rec.check_number
            and (r.check_date, r.check_number) < (rec.check_date, rec.check_number)]
    return ytd_totals([*upto, rec], rec.employee_id, rec.check_date)


# ---------------------------------------------------------------- words

_ONES = ("Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen "
         "Fourteen Fifteen Sixteen Seventeen Eighteen Nineteen").split()
_TENS = "_ _ Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()
_SCALES = ((10**12, "Trillion"), (10**9, "Billion"), (10**6, "Million"), (1000, "Thousand"))


def _under_thousand(n: int) -> str:
    parts: list[str] = []
    if n >= 100:
        parts.append(f"{_ONES[n // 100]} Hundred")
        n %= 100
    if n >= 20:
        parts.append(_TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else ""))
    elif n:
        parts.append(_ONES[n])
    return " ".join(parts)


def _int_words(n: int) -> str:
    if n == 0:
        return "Zero"
    parts: list[str] = []
    for value, name in _SCALES:
        if n >= value:
            parts.append(f"{_int_words(n // value)} {name}")
            n %= value
    if n:
        parts.append(_under_thousand(n))
    return " ".join(parts)


def amount_to_words(amount: Decimal) -> str:
    """Check-style words: "One Thousand Two Hundred Thirty-Four and 56/100"."""
    amt = money(amount)
    if amt < 0:
        raise ValueError("Check amount cannot be negative")
    dollars = int(amt)
    cents = int((amt - dollars) * 100)
    return f"{_int_words(dollars)} and {cents:02d}/100"
