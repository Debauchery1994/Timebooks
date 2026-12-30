"""Proof of employment letters (1.10): a one-page PDF on the business's letterhead for a landlord, lender or agency,
made from the Employees tab for the owner to print and sign.

- Most people TimeBooks pays are independent contractors, so the letter says which one they are; it never calls a
  contractor an employee. The owner picks; it starts at contractor unless the business withholds payroll taxes.
- It says only what the owner entered or the workbook holds. A start date that isn't known is left out, not guessed.
- The pay rate is never on it. The year's total pay is, only when the owner asks for it.
- Nothing is saved in the workbook.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from . import calc
from .models import Employee

if TYPE_CHECKING:
    from .storage import TimecardBook

EMPLOYEE, CONTRACTOR = "Employee", "Independent contractor"
RELATIONS = (EMPLOYEE, CONTRACTOR)


@dataclass
class Letter:
    employee: Employee
    written: date                 # the date on the letter
    relation: str = CONTRACTOR    # RELATIONS
    since: date | None = None     # None: the letter doesn't say
    until: date | None = None     # former team members: their last day
    title: str = ""               # job title
    recipient: str = ""           # "" = To Whom It May Concern
    show_pay: bool = False
    signer: str = ""
    signer_title: str = ""


def new_letter(book: "TimecardBook", emp: Employee, today: date) -> Letter:
    """A letter filled in from the workbook, for the owner to check. A former team member's last day starts as the
    last day they worked on the Time Card."""
    c = book.company
    withholds = any((c.federal_withholding_pct, c.state_withholding_pct, c.social_security_pct, c.medicare_pct))
    until = None
    if not emp.active:
        until = max((e.work_date for e in book.entries.values() if e.employee_id == emp.employee_id
                     and e.work_date <= today and calc.hours_type(e) == "Worked" and calc.day_hours(e)), default=None)
    return Letter(emp, today, EMPLOYEE if withholds else CONTRACTOR, since=emp.hire_date, until=until)


def paid_so_far(book: "TimecardBook", letter: Letter) -> tuple[Decimal, date]:
    """(pay on this workbook's checks, the day it's counted through): Jan 1 to the letter's date, or to Dec 31 when
    the workbook is for an earlier year. Before anything is taken off; voided checks left out."""
    through = min(letter.written, date(book.company.year, 12, 31))
    return calc.ytd_totals(book.payroll, letter.employee.employee_id, through).gross_pay, through


def problem(book: "TimecardBook", letter: Letter) -> str:
    """Why the letter can't be made as filled in ("" = it can)."""
    if letter.since and letter.since > letter.written:
        return "The start date is in the future."
    if not letter.employee.active and not letter.until:
        return f"Enter {letter.employee.full_name}'s last day. They're no longer with the company, and the letter " \
               "has to say so."
    if letter.until and letter.until > letter.written:
        return "The last day is in the future."
    if letter.since and letter.until and letter.until < letter.since:
        return "The last day is before the start date."
    if letter.show_pay and not paid_so_far(book, letter)[0]:
        return f"No checks are recorded for {letter.employee.full_name} in {book.company.year}, so there's no pay " \
               "to show. Untick it to make the letter without it."
    return ""


def _day(d: date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def paragraphs(book: "TimecardBook", letter: Letter) -> list[str]:
    """The letter's words, between the greeting and "Sincerely"."""
    name, shop = letter.employee.full_name, book.company.company_name or "our business"
    former = letter.until is not None
    if letter.relation == EMPLOYEE:
        what = f"{'was' if former else 'is'} employed by {shop}" + (f" as {letter.title}" if letter.title else "")
    else:
        what = f"{'worked' if former else 'works'} with {shop} as an independent contractor" \
            + (f" ({letter.title})" if letter.title else "")
    if former:
        when = f" from {_day(letter.since)} to {_day(letter.until)}" if letter.since else f" until {_day(letter.until)}"
    else:
        when = f", and has since {_day(letter.since)}" if letter.since and letter.relation == CONTRACTOR else \
            f", and has been since {_day(letter.since)}" if letter.since else ""
    out = [f"This letter confirms that {name} {what}{when}."]
    if letter.show_pay:
        paid, through = paid_so_far(book, letter)
        out.append(f"From January 1, {through.year} through {_day(through)}, {shop} paid {name} "
                   f"{calc.fmt_money(paid)} for their work, before any deductions.")
    out.append("If you have any questions, please contact us" +
               (f" at {book.company.phone}." if book.company.phone else "."))
    return out


def render_letter(book: "TimecardBook", letter: Letter, out_path: str | Path) -> Path:
    from reportlab.lib.pagesizes import letter as letter_size
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import HRFlowable, Paragraph, Spacer

    from . import checks as ck
    c = book.company
    out = ck._prep_out(out_path)
    doc = ck._doc(out, letter_size, f"Proof of Employment - {letter.employee.full_name}")
    doc.leftMargin = doc.rightMargin = 1.0 * inch
    body = ParagraphStyle("letter", fontName="Helvetica", fontSize=11, leading=16, spaceAfter=12)
    tight = ParagraphStyle("letter-tight", parent=body, spaceAfter=0)
    contact = [Paragraph(ck._esc(x), tight) for x in (c.address1, c.address2, c.phone) if x]
    greeting = letter.recipient or "To Whom It May Concern"
    story = [*contact, Spacer(1, 0.3 * inch), Paragraph(_day(letter.written), body), Spacer(1, 0.1 * inch),
             Paragraph(f"<b>Re: {ck._esc(letter.employee.full_name)}</b>", body),
             Paragraph(ck._esc(greeting) + ":", body),
             *(Paragraph(ck._esc(p), body) for p in paragraphs(book, letter)),
             Paragraph("Sincerely,", body), Spacer(1, 0.55 * inch),
             HRFlowable(width=3.2 * inch, thickness=0.7, color=ck.INK, hAlign="LEFT", spaceAfter=3)]
    story += [Paragraph(ck._esc(x), tight) for x in (letter.signer, letter.signer_title, c.company_name) if x]
    hdr = ck._header_fn(c, "", "", ck._logo(book, "reports"))
    doc.build(story, onFirstPage=hdr, onLaterPages=hdr)
    return out
