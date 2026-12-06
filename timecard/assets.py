"""Equipment and assets (1.9): what the business owns and uses for more than a year.

Each asset keeps its purchase record (when it was bought and first used, what it cost, from whom, the receipt, the
serial number or VIN), what share of its use is for the business, the depreciation already taken on tax returns,
what it's worth now (for insurance, a loan or a sale) and, once it's sold, traded in, scrapped, lost or stolen, when
and for how much. That's what a tax professional needs to work out depreciation (Form 4562) and a sale (Form 4797);
TimeBooks doesn't pick a depreciation method or work out a gain, because those are the tax professional's choices.

Rules:
- An asset carries into each new year's workbook until the year it's gone (carry_over); one gone during a year stays
  in that year's workbook, so the year it was sold still lists it.
- The expense that paid for it (`expense_id`) is in the workbook for the year it was bought. In that year the tax
  pack lists the expense as an asset purchase instead of on a Schedule C line (taxpack.py); the P&L and Spending
  reports still count it, because they show the money spent.
- Cost is what was paid to get it working: price, sales tax, delivery and setup. A trade-in's credit is the
  `sold_for` of the asset traded in.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from . import calc, expenses
from .calc import ZERO
from .models import Asset, Expense, next_id

if TYPE_CHECKING:
    from .storage import TimecardBook

KINDS = ("Vehicle", "Machinery & equipment", "Tools", "Computer & electronics", "Furniture & fixtures",
         "Building improvements", "Land & buildings", "Software", "Other")
GONE_HOW = ("Sold", "Traded in", "Scrapped", "Lost or stolen", "Given away", "Taken for personal use")
HUNDRED = Decimal("100")
SHOW = ("Owned", "Gone", "All")   # the Assets tab's filter


def next_asset_id(items: list[Asset]) -> str:
    return next_id("A", (a.asset_id for a in items), 4)


def in_service(a: Asset) -> date | None:
    """When it was first used in the business: the day it was bought unless another day was entered."""
    return a.in_service or a.bought


def owned_on(a: Asset, d: date) -> bool:
    """Owned at the end of day d: in service by then (no date = always) and not gone by then."""
    start = in_service(a)
    return (start is None or start <= d) and (a.gone is None or a.gone > d)


def bought_in(a: Asset, year: int) -> bool:
    start = in_service(a)
    return start is not None and start.year == year


def gone_in(a: Asset, year: int) -> bool:
    return a.gone is not None and a.gone.year == year


def shown(items: list[Asset], show: str, find: str = "") -> list[Asset]:
    """The Assets tab's list: still owned (not gone), gone, or all; `find` matches name, serial, kind, vendor,
    location or notes (any case). Newest first."""
    q = find.strip().lower()
    out = [a for a in items
           if (show == "All" or (show == "Gone") == (a.gone is not None))
           and (not q or q in f"{a.name} {a.serial} {a.kind} {a.vendor} {a.location} {a.notes}".lower())]
    return sorted(out, key=lambda a: (in_service(a) or date.min, a.asset_id), reverse=True)


def left_to_depreciate(a: Asset) -> Decimal:
    """Cost less the depreciation taken so far (what tax people call the adjusted basis, before any other
    adjustment), never below zero."""
    return max(a.cost - a.depreciation, ZERO)


def problems(a: Asset) -> list[str]:
    """What's wrong with an asset as typed, in plain words ([] = it can be saved)."""
    out = []
    if not a.name.strip():
        out.append("Enter what it is (e.g. \"2019 Ford F-250\" or \"Hunter tire machine\").")
    if a.bought is None:
        out.append("Enter the date it was bought.")
    if min(a.cost, a.depreciation, a.value, a.sold_for) < 0:
        out.append("Amounts can't be negative.")
    if not ZERO <= a.business_pct <= HUNDRED:
        out.append("Business use is a percent from 0 to 100.")
    if a.depreciation > a.cost:
        out.append("Depreciation taken can't be more than what it cost.")
    if a.bought and a.in_service and a.in_service < a.bought:
        out.append("It can't be used in the business before it was bought.")
    start = in_service(a)
    if a.gone is not None:
        if start and a.gone < start:
            out.append("The day it was sold or gone is before it was bought.")
        if a.gone_how not in GONE_HOW:
            out.append("Say how it went (sold, traded in, scrapped, ...).")
    elif a.sold_for:
        out.append("Enter the day it was sold before the amount it sold for.")
    return out


def from_expense(book: "TimecardBook", e: Expense) -> Asset:
    """A new asset filled in from the expense that bought it: its date, vendor, amount (tax included), receipt and
    note as the name. The person checks it and names it before saving."""
    return Asset(next_asset_id(book.assets), name=e.memo.strip(), bought=e.expense_date, cost=e.amount,
                 vendor=e.vendor, expense_id=e.expense_id, receipt_file=e.receipt_file)


def for_expense(book: "TimecardBook", expense_id: str) -> list[Asset]:
    """The assets the expense paid for (only in the workbook of the year it was bought)."""
    if not expense_id:
        return []
    return [a for a in book.assets if a.expense_id == expense_id and a.bought and a.bought.year == book.company.year]


def purchase_expense_ids(book: "TimecardBook") -> set[str]:
    """This year's expenses that paid for an asset."""
    year = book.company.year
    return {a.expense_id for a in book.assets if a.expense_id and a.bought and a.bought.year == year}


def file_receipt(source: str | Path, a: Asset, workbook: str | Path) -> str:
    """Copy a receipt or bill of sale into Receipts\\Assets next to the workbook, as '<id> <name>.<ext>', and return
    the path to store on the asset (relative to the workbook's folder). Never overwrites another file."""
    folder = Path(workbook).parent / expenses.RECEIPTS_FOLDER / "Assets"
    stem = f"{a.asset_id} {expenses.safe_name(a.name) or 'Asset'}"
    return expenses.copy_receipt(source, folder, lambda suffix: stem + suffix.lower(), workbook)


def carry_over(old: "TimecardBook", new: "TimecardBook") -> None:
    """Into a new year's workbook: every asset not gone before its first day, as it was (the expense link is kept;
    it points into the year the asset was bought)."""
    first = date(new.company.year, 1, 1)
    new.assets = [replace(a) for a in old.assets if a.gone is None or a.gone >= first]


@dataclass
class YearSummary:
    year: int
    owned: list[Asset]           # at the end of the year (or today, for this year so far)
    bought: list[Asset]          # put in service this year
    gone: list[Asset]            # sold or gone this year
    as_of: date

    @property
    def owned_cost(self) -> Decimal:
        return sum((a.cost for a in self.owned), ZERO)

    @property
    def owned_value(self) -> Decimal:
        return sum((a.value for a in self.owned), ZERO)

    @property
    def unvalued(self) -> int:
        return sum(1 for a in self.owned if not a.value)

    @property
    def bought_cost(self) -> Decimal:
        return sum((a.cost for a in self.bought), ZERO)

    @property
    def sold_for(self) -> Decimal:
        return sum((a.sold_for for a in self.gone), ZERO)


def year_summary(book: "TimecardBook", today: date | None = None) -> YearSummary:
    """The workbook year's assets: owned at Dec 31 (or today, while the year is still going), bought and gone."""
    year = book.company.year
    end = date(year, 12, 31)
    today = today or date.today()
    as_of = today if today.year == year else end
    key = lambda a: (in_service(a) or date.min, a.name.lower())
    return YearSummary(year, sorted((a for a in book.assets if owned_on(a, as_of)), key=key),
                       sorted((a for a in book.assets if bought_in(a, year)), key=key),
                       sorted((a for a in book.assets if gone_in(a, year)), key=key), as_of)


def _d(d: date | None) -> str:
    return d.strftime("%m/%d/%Y") if d else ""


def _pct(p: Decimal) -> str:
    return f"{p.normalize():f}%"


# --------------------------------------------------------------------------- output (layer 4)

def render(book: "TimecardBook", out_path: str | Path, today: date | None = None) -> Path:
    """The equipment and assets list as a PDF: what's owned (purchase record, depreciation taken, value), what was
    bought this year and what was sold or gone this year, with a note on what the tax professional decides."""
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer

    from . import reports
    s = year_summary(book, today)
    m = lambda x: calc.fmt_money(x, symbol="")
    cell = reports.pdf_cell
    head, note = reports.pdf_styles()

    def name_cell(a: Asset):
        sub = " · ".join(x for x in (a.serial and f"Serial/VIN {a.serial}", a.vendor, a.location) if x)
        return [cell(a.name), cell(sub, grey=True)] if sub else cell(a.name)

    story = [Paragraph(f"Owned on {_d(s.as_of)}", head)]
    if s.owned:
        rows = [["Asset", "Kind", "In service", "Cost", "Business\nuse", "Depreciation\ntaken", "Value now"]]
        for a in s.owned:
            rows.append([name_cell(a), cell(a.kind), _d(in_service(a)), m(a.cost), _pct(a.business_pct),
                         m(a.depreciation) if a.depreciation else "",
                         (m(a.value) + (f"\n{a.value_date:%m/%Y}" if a.value_date else "")) if a.value else ""])
        rows.append([f"{len(s.owned)} asset{'s' * (len(s.owned) != 1)}", "", "", m(s.owned_cost), "",
                     m(sum((a.depreciation for a in s.owned), ZERO)), m(s.owned_value)])
        story.append(reports.pdf_table(book, rows, [2.2, 1.15, 0.8, 0.85, 0.65, 0.9, 0.95], text_cols=2))
        if s.unvalued:
            story.append(Paragraph(f"{s.unvalued} without a value now; the total value leaves them out.", note))
    else:
        story.append(Paragraph("Nothing on the list.", note))

    story.append(Paragraph(f"Bought or put in service in {s.year}", head))
    if s.bought:
        rows = [["Asset", "Bought", "In service", "Cost", "Business use", "Paid by expense"]]
        for a in s.bought:
            rows.append([name_cell(a), _d(a.bought), _d(in_service(a)), m(a.cost), _pct(a.business_pct),
                         a.expense_id])
        rows.append(["Total", "", "", m(s.bought_cost), "", ""])
        story.append(reports.pdf_table(book, rows, [2.8, 0.85, 0.85, 1.0, 0.75, 1.25], text_cols=1))
    else:
        story.append(Paragraph("None.", note))

    story.append(Paragraph(f"Sold or gone in {s.year}", head))
    if s.gone:
        rows = [["Asset", "In service", "Cost", "Depreciation\ntaken", "Gone", "How", "Sold for"]]
        for a in s.gone:
            rows.append([name_cell(a), _d(in_service(a)), m(a.cost), m(a.depreciation) if a.depreciation else "",
                         _d(a.gone), a.gone_how, m(a.sold_for) if a.sold_for else ""])
        rows.append(["Total", "", m(sum((a.cost for a in s.gone), ZERO)), "", "", "", m(s.sold_for)])
        story.append(reports.pdf_table(book, rows, [2.0, 0.8, 0.85, 0.95, 0.8, 1.1, 1.0], text_cols=1))
    else:
        story.append(Paragraph("None.", note))

    story += [Spacer(1, 0.15 * inch), Paragraph(
        "Cost is what was paid to get it working: price, sales tax, delivery and setup. Depreciation taken is what "
        "earlier tax returns have already deducted. Your tax professional decides how each new asset is deducted "
        "(all this year with Section 179 or bonus depreciation, or over several years) and works out any gain or "
        "loss on what was sold. Value now is an estimate or an appraisal, for insurance or a sale; it isn't used for "
        "taxes.", note)]
    return reports.render_story(book, out_path, f"Equipment & Assets {s.year}", date(s.year, 1, 1),
                                date(s.year, 12, 31), story)
