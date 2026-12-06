"""Check the billing software's sales export against the Sales tab (1.8): which sales were missed.

The receipt pop-up records each sale as its receipt is printed. ALLDATA's sales export (Sales.csv: Document,
InvDate, CustName, Acct, Goods, Tax, Gross, PayStatus) lists every invoice, so checking it against the Sales tab finds
any sale that never got recorded (the pop-up was skipped, TimeBooks was closed, a receipt wasn't printed). Each
missed one is offered on its own: the person says whether to add it.

Rules:
  * a sale is in when the Sales tab has its invoice number; or, for a sale saved without a number (a blank pop-up),
    one with no number on the same date for the same total (each such sale accounts for one invoice only)
  * only invoices in the workbook's year are checked; others are counted, not offered
  * a row whose Goods + Tax isn't its Gross, or that can't be read, is listed as a problem and not offered
  * an invoice number listed twice in the export is checked once
  * an added sale: Sale = Goods, Sales tax = Tax, Total = Gross; taxed part = Tax / the sales tax rate in Company
    Settings, capped at the sale (all of it when there's tax and no rate); paid by "Other" (the export doesn't say);
    the note says it came from the export, and "UNPAID in ALLDATA" when PayStatus isn't Paid
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING

from .calc import ZERO
from . import calc, sales
from .models import Company, Sale

if TYPE_CHECKING:
    from .storage import TimecardBook

COLUMNS = ("Document", "InvDate", "CustName", "Acct", "Goods", "Tax", "Gross", "PayStatus")
REQUIRED = ("Document", "InvDate", "Goods", "Tax", "Gross")
DATE_FORMATS = ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%m-%d-%Y", "%m-%d-%y", "%m/%d/%Y %I:%M:%S %p",
                "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S")
SOURCE = "ALLDATA export"


class ExportError(Exception):
    """The file isn't a sales export TimeBooks can read; the message says why."""


@dataclass
class ExportSale:
    number: str
    sale_date: date
    customer: str
    account: str
    goods: Decimal
    tax: Decimal
    gross: Decimal
    paid: bool

    @property
    def unpaid(self) -> bool:
        return not self.paid


@dataclass
class Check:
    """What checking an export found."""
    rows: int = 0                                        # invoices read (each number once)
    found: int = 0                                       # already on the Sales tab
    missed: list[ExportSale] = field(default_factory=list)
    other_year: int = 0
    problems: list[str] = field(default_factory=list)    # rows not checked, with why


def _money(text: str) -> Decimal | None:
    t = (text or "").strip().replace("$", "").replace(",", "")
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    if not t:
        return ZERO
    try:
        v = Decimal(t)
    except InvalidOperation:
        return None
    if not v.is_finite():
        return None
    return calc.money(-v if neg else v)


def _date(text: str) -> date | None:
    t = (text or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


def read_export(path: str | os.PathLike) -> tuple[list[ExportSale], list[str]]:
    """The export's invoices and the rows that couldn't be used (with why). Raises ExportError when it isn't an
    export at all."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            heads = {(h or "").strip().lower(): h for h in reader.fieldnames or []}
            missing = [c for c in REQUIRED if c.lower() not in heads]
            if missing:
                raise ExportError(f"{Path(path).name} isn't an ALLDATA sales export: it has no "
                                  f"{', '.join(missing)} column. Export Sales from ALLDATA as a CSV file.")
            col = {c: heads.get(c.lower()) for c in COLUMNS}
            rows, problems = [], []
            for n, raw in enumerate(reader, start=2):
                got = {c: (raw.get(h) or "").strip() if h else "" for c, h in col.items()}
                if not any(got.values()):
                    continue
                row, why = _row(got)
                if row is None:
                    problems.append(f"Line {n} ({got['Document'] or 'no invoice #'}): {why}")
                else:
                    rows.append(row)
            return rows, problems
    except UnicodeDecodeError as exc:
        raise ExportError(f"{Path(path).name} isn't a text CSV file.") from exc
    except csv.Error as exc:
        raise ExportError(f"{Path(path).name} couldn't be read as a CSV file: {exc}") from exc


def _row(got: dict[str, str]) -> tuple[ExportSale | None, str]:
    if not got["Document"]:
        return None, "no invoice number"
    d = _date(got["InvDate"])
    if d is None:
        return None, f"the date \"{got['InvDate']}\" can't be read"
    goods, tax, gross = _money(got["Goods"]), _money(got["Tax"]), _money(got["Gross"])
    if goods is None or tax is None or gross is None:
        return None, "an amount isn't a number"
    if goods + tax != gross:
        return None, f"Goods {calc.fmt_money(goods)} + Tax {calc.fmt_money(tax)} isn't Gross {calc.fmt_money(gross)}"
    return ExportSale(got["Document"], d, got["CustName"], got["Acct"], goods, tax, gross,
                      got["PayStatus"].strip().lower() == "paid"), ""


def check(book: "TimecardBook", rows: list[ExportSale], problems: list[str] | None = None) -> Check:
    """Which of the export's invoices aren't on the Sales tab."""
    result = Check(problems=list(problems or []))
    seen: set[str] = set()
    unnumbered = [s for s in book.sales if not s.number.strip()]
    for row in rows:
        key = row.number.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        if row.sale_date.year != book.company.year:
            result.other_year += 1
            continue
        result.rows += 1
        if sales.same_number(book.sales, row.number) is not None:
            result.found += 1
            continue
        twin = next((s for s in unnumbered if s.sale_date == row.sale_date and s.total == row.gross), None)
        if twin is not None:
            unnumbered.remove(twin)
            result.found += 1
            continue
        result.missed.append(row)
    return result


def taxed_part(row: ExportSale, company: Company) -> Decimal:
    """The part of the sale that was taxed, worked back from the tax at the Company Settings rate."""
    rate = Decimal(str(company.sales_tax_rate or 0))
    if row.tax <= 0:
        return ZERO
    if rate <= 0:
        return row.goods
    return min(row.goods, calc.money(row.tax * 100 / rate))


def to_sale(row: ExportSale, sale_id: str, company: Company, file_name: str) -> Sale:
    note = "Added from the ALLDATA export" + ("; UNPAID in ALLDATA" if row.unpaid else "")
    return Sale(sale_id, row.sale_date, row.number, row.customer, row.goods, taxed_part(row, company), row.tax,
                "Other", note, f"{SOURCE} {file_name}".strip())
