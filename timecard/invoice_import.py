"""Fill a sale from the billing software's invoice PDF (1.7, option 2 of the receipt pop-up).

The shop's invoices come from its repair-shop software (ALLDATA Manage Online) and open as a PDF in Edge. Saved as a
PDF (into the invoice folder, Downloads by default), its text gives everything the Sale form needs, so the receipt
pop-up opens already filled and staff only check it and press Save.

What's read, by its printed label (the layout of the 2026 invoices: "Invoice I005101", "Date: 11-9-2026",
"R/O: J003514", "Richard Berry (BER007)", "2009 Ford Focus SE", "Labor / Parts / Hazmat* / Supplies* / Taxes",
"Invoice Total", and the PAYMENTS table):

  * the sale before tax = Invoice Total - Taxes (labor, parts and shop fees together)
  * the taxed part is whichever of labor / parts / both / everything gives the printed tax at the sales tax rate in
    Company Settings (the shop taxes labor only, which this finds by itself); left to the form's default otherwise
  * paid by: the PAYMENTS table's method (cash, check, any card = Card; something else or a mix = Other)
  * the date is the payment date (cash basis), else the invoice date
  * the vehicle (and VIN, when printed) and the R/O number go in the note
  * 1.10: the PDF is no longer deleted once read. It's moved to Done (saved) or Skipped beside it, and those are
    cleared KEEP_DAYS later or when the drive is short of room (diskspace.py; only PDFs TimeBooks put there): on 12/7 the pop-up had never once
    filled a sale, and the PDFs that would have shown why were gone

1.10, where the figures come from (`read_any`, `choose`):

  * the TimeBooks printer's own capture ("printed <stamp>.pdf") has no text at all (Edge prints every letter as
    lines), so it is rendered and read with Windows OCR; the form then says to check the numbers
  * a PDF with text (Edge's Ctrl+S of the invoice: ALLDATA always names it WorkFile.pdf, then WorkFile (1).pdf, ...)
    is read exactly, and when one was saved in the invoice folder in the last few minutes it's used instead of
    the capture. Never one older than that
  * the form says which it was: "Filled from WorkFile.pdf", "Read from the printed receipt (check the numbers)" or
    "Couldn't read this invoice. Type it in."

The text inside a PDF isn't always in reading order, so each figure is found by its label whether the amount is on
the same line, the next line, or in a column of amounts after a column of labels. Nothing here is trusted blindly:
the figures must add up to the Invoice Total, and the form is always shown for a person to check.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .calc import ZERO
from . import calc, receipts_ocr, repairs
from .models import Company, Sale

log = logging.getLogger(__name__)
RECENT_SECONDS = 10 * 60   # a PDF saved this recently is taken to be the receipt just printed
KEEP_DAYS = 90             # Done / Skipped invoice PDFs are cleared after this long
DONE, SKIPPED = "Done", "Skipped"
FILED_LIST = "TimeBooks filed.json"   # in each: what TimeBooks put there, the only files it ever clears
TEXT, OCR, NONE = "text", "ocr", ""          # how an invoice was read
_INBOX_PREFIXES = ("incoming", "waiting ", "printed ", "kept ")   # the TimeBooks printer's own files

_AMOUNT = r"\$?\s*(-?[\d,]+\.\d{2})"
_DATE = r"(\d{1,2})[-/](\d{1,2})[-/](\d{4}|\d{2})"
# printed label -> field; the order matters only for reading the label column
LABELS = {"labor": "labor", "parts": "parts", "hazmat": "hazmat", "supplies": "supplies", "taxes": "tax",
          "tax": "tax", "invoice total": "total", "payment total": "paid", "balance due": "balance"}
_LABEL_LINE = re.compile(r"^\s*(" + "|".join(sorted(map(re.escape, LABELS), key=len, reverse=True)) +
                         r")\s*\*?\s*:?\s*(?:" + _AMOUNT + r")?\s*$", re.I)
_AMOUNT_LINE = re.compile(r"^\s*" + _AMOUNT + r"\s*$")
CARD_WORDS = ("card", "credit", "debit", "visa", "mastercard", "master card", "mc", "amex", "american express",
              "discover")


@dataclass
class InvoiceFields:
    number: str = ""               # "I005101"
    ro: str = ""                   # "J003514"
    invoice_date: date | None = None
    customer: str = ""
    vehicle: str = ""
    vin: str = ""
    amounts: dict[str, Decimal] = field(default_factory=dict)   # labor, parts, hazmat, supplies, tax, total, ...
    paid_date: date | None = None
    methods: list[str] = field(default_factory=list)            # as printed, one per payment row
    source: str = ""               # the PDF's file name

    def get(self, key: str) -> Decimal:
        return self.amounts.get(key, ZERO)

    @property
    def total(self) -> Decimal:
        if "total" in self.amounts:
            return self.amounts["total"]
        return sum((self.get(k) for k in ("labor", "parts", "hazmat", "supplies", "tax")), ZERO)

    @property
    def adds_up(self) -> bool:
        """Labor + parts + fees + tax = Invoice Total (when the invoice shows the parts)."""
        parts = [k for k in ("labor", "parts", "hazmat", "supplies", "tax") if k in self.amounts]
        return not parts or "total" not in self.amounts or \
            sum((self.amounts[k] for k in parts), ZERO) == self.amounts["total"]

    @property
    def found(self) -> bool:
        """Enough was read to be worth filling the form: an invoice total (or its parts)."""
        return "total" in self.amounts or "labor" in self.amounts or "parts" in self.amounts


def _money(text: str) -> Decimal | None:
    try:
        return calc.money(Decimal(text.replace(",", "")))
    except (InvalidOperation, ValueError):
        return None


def _date(m: re.Match | None) -> date | None:
    if m is None:
        return None
    mo, d, y = (int(g) for g in m.groups()[:3])
    y = y + 2000 if y < 100 else y
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _amounts(lines: list[str]) -> dict[str, Decimal]:
    """Label -> amount, wherever the amount sits (same line, next line, or a column of amounts after a column of
    labels). The last one found wins, as the totals come after the line items."""
    out: dict[str, Decimal] = {}
    i = 0
    while i < len(lines):
        m = _LABEL_LINE.match(lines[i])
        if not m:
            i += 1
            continue
        if m.group(2):                                   # "Labor 337.50"
            out[LABELS[m.group(1).lower()]] = _money(m.group(2))
            i += 1
            continue
        run = []                                         # "Labor" "Parts" ... then "337.50" "0.00" ...
        j = i
        while j < len(lines) and (lm := _LABEL_LINE.match(lines[j])) and not lm.group(2):
            run.append(LABELS[lm.group(1).lower()])
            j += 1
        vals = []
        while j < len(lines) and len(vals) < len(run) and (am := _AMOUNT_LINE.match(lines[j])):
            vals.append(_money(am.group(1)))
            j += 1
        for key, v in zip(run, vals):
            out[key] = v
        i = max(j, i + 1)
    return {k: v for k, v in out.items() if v is not None}


def parse_invoice(lines: list[str]) -> InvoiceFields:
    """Read the invoice's fields from its text lines (see the module docstring for the layout)."""
    lines = [ln.strip() for ln in lines if ln and ln.strip()]
    text = "\n".join(lines)
    f = InvoiceFields()
    if m := re.search(r"\bInvoice\s*(?:#|No\.?|Number)?\s*:?\s*([A-Z]{0,3}\d{3,})\b", text, re.I):
        f.number = m.group(1).upper()
    if m := re.search(r"\bR\s*/\s*O\s*(?:#|No\.?)?\s*:?\s*([A-Z]{0,3}\d{3,})\b", text, re.I):
        f.ro = m.group(1).upper()
    f.invoice_date = _date(re.search(r"\bDate\s*:\s*" + _DATE, text, re.I))
    if m := re.search(r"(?m)^([A-Za-z][A-Za-z .,'&-]*?)\s*\(([A-Z]{2,6}\d{2,})\)", text):
        f.customer = " ".join(m.group(1).split())
    for ln in lines:
        if m := re.match(r"^((?:19|20)\d{2}\s+[A-Za-z][^\n]*?)\s*(?:License Plate\b.*|VIN\b.*|Miles\b.*)?$", ln):
            f.vehicle = " ".join(m.group(1).split())
            break
    if m := re.search(r"\bVIN\s*:?\s*([A-HJ-NPR-Z0-9]{17})\b", text, re.I):
        f.vin = m.group(1).upper()
    f.amounts = _amounts(lines)
    # payments: after the PAYMENTS heading, a date then the method ("11-09-2026 Check" or on separate lines)
    start = next((i for i, ln in enumerate(lines) if ln.strip().upper() == "PAYMENTS"), None)
    if start is not None:
        rest = "\n".join(lines[start + 1:])
        rest = re.split(r"\n(?:Payment Total|Balance Due|AUTHORIZATION)\b", rest, maxsplit=1, flags=re.I)[0]
        for m in re.finditer(_DATE + r"\s+([A-Za-z][A-Za-z ]*?)(?=\s+(?:\S*\d|Paid\b)|\s*$|\n)", rest, re.M):
            f.paid_date = f.paid_date or _date(m)
            f.methods.append(" ".join(m.group(4).split()))
    return f


def paid_by(methods: list[str]) -> str:
    """The Sale's "Paid by" for the printed payment methods."""
    kinds = set()
    for meth in methods:
        w = meth.strip().lower()
        if w.startswith("cash"):
            kinds.add("Cash")
        elif w.startswith(("check", "cheque")):
            kinds.add("Check")
        elif any(w == c or w.startswith(c + " ") for c in CARD_WORDS):
            kinds.add("Card")
        else:
            kinds.add("Other")
    return kinds.pop() if len(kinds) == 1 else "Other"


def taxed_part(f: InvoiceFields, company: Company) -> Decimal | None:
    """The part of the sale that was taxed: first by Company Settings (rate, and tax on parts / labor), else the
    first of labor / parts / both / everything that gives exactly the printed tax at that rate. None = can't say."""
    tax = f.get("tax")
    if tax == ZERO:
        return ZERO
    rate = Decimal(str(company.sales_tax_rate or 0))
    if rate <= 0:
        return None
    labor, parts = f.get("labor"), f.get("parts")
    before_tax = f.total - tax
    usual = (parts if company.tax_parts else ZERO) + (labor if company.tax_labor else ZERO)
    for base in (usual, labor, parts, labor + parts, before_tax):
        if base > 0 and repairs.tax_on(rate, base, ZERO, False, True) == tax and base <= before_tax:
            return base
    return None


def to_sale(f: InvoiceFields, sale_id: str, company: Company, today: date | None = None) -> Sale:
    """A Sale filled from the invoice, for the form to show (it is checked and saved by a person)."""
    tax = f.get("tax")
    amount = calc.money(f.total - tax)
    taxed = taxed_part(f, company)
    if taxed is None:   # the form's default: all of it when there's tax
        taxed = amount if tax > 0 else ZERO
    note = ", ".join(x for x in (f.vehicle, f"VIN {f.vin}" if f.vin else "", f"R/O {f.ro}" if f.ro else "") if x)
    return Sale(sale_id, f.paid_date or f.invoice_date or today or date.today(), f.number, f.customer, amount,
                taxed, tax, paid_by(f.methods) if f.methods else "Card", note, f.source)


def read_invoice(path: str | os.PathLike) -> InvoiceFields | None:
    """The invoice fields in a PDF that has its own text; None when it has none or isn't an invoice."""
    lines = receipts_ocr.pdf_text_lines(path)
    if not lines:
        return None
    f = parse_invoice(lines)
    f.source = Path(path).name
    return f if f.found else None


def read_any(path: str | os.PathLike) -> tuple[InvoiceFields | None, str]:
    """(the invoice's fields, how they were read: TEXT, OCR or NONE). Text first; a PDF with no text (the TimeBooks
    printer's capture) is rendered and read with Windows OCR. Never raises for a bad or unreadable file."""
    f = read_invoice(path)
    if f is not None:
        return f, TEXT
    if receipts_ocr.pdf_text_lines(path):   # it has text, just not an invoice's
        return None, NONE
    try:
        lines = receipts_ocr.ocr_image(path).text_lines
    except receipts_ocr.ReceiptReadError as exc:   # no Windows OCR here, or a damaged file
        log.info("Invoice %s couldn't be read with OCR: %s", Path(path).name, exc)
        return None, NONE
    except Exception:  # noqa: BLE001 - OCR is Windows' code: a failure means "type it in", never a crash
        log.exception("Reading invoice %s with OCR failed", Path(path).name)
        return None, NONE
    f = parse_invoice(lines)
    f.source = Path(path).name
    return (f, OCR) if f.found else (None, NONE)


def is_inbox_file(path: str | os.PathLike) -> bool:
    """One of the TimeBooks printer's own files (incoming / waiting / printed / kept), not a saved invoice."""
    return Path(path).name.lower().startswith(_INBOX_PREFIXES)


def choose(capture: Path | None, folder: str | os.PathLike, now: float | None = None,
           used: set | None = None) -> Path | None:
    """The PDF to fill "Save this sale?" from: a PDF with text saved in the invoice folder in the last RECENT_SECONDS
    (Edge's Ctrl+S, WorkFile.pdf) beats the printer's capture; else the capture. Never an older invoice, never one
    already used (`used`: (path, mtime) pairs), never the TimeBooks printer's other files, and never a PDF that isn't
    an invoice (a bank statement just saved to Downloads)."""
    now = time.time() if now is None else now
    try:
        found = [(p.stat().st_mtime, p) for p in Path(folder).iterdir()
                 if p.is_file() and p.suffix.lower() == ".pdf" and not is_inbox_file(p)] if folder else []
    except OSError:
        found = []
    for mtime, p in sorted(found, reverse=True):
        if now - mtime > RECENT_SECONDS:
            break
        if used is not None and (str(p), mtime) in used:
            continue
        if parse_invoice(receipts_ocr.pdf_text_lines(p)).found:
            return p
    return capture


def filled_message(how: str, path: Path | None) -> str:
    """What the pop-up says about where its figures came from."""
    if how == TEXT and path is not None:
        return f"Filled from {path.name}. Check it, then save."
    if how == OCR:
        return "Read from the printed receipt (check the numbers), then save."
    return "Couldn't read this invoice. Type it in."


def file_away(path: str | os.PathLike, folders: list[str | os.PathLike], saved: bool) -> Path | None:
    """Move an invoice PDF that filled the form into Done (saved) or Skipped beside it, once the form has closed. Only
    a PDF in one of `folders` (the invoice folder, the TimeBooks printer's inbox); one picked from anywhere else is
    left alone. The new path, or None when it was left where it is."""
    p = Path(path)
    try:
        here = p.resolve().parent
        if not any(f and here == Path(f).resolve() for f in folders) or not p.is_file():
            return None
        dest_dir = here / (DONE if saved else SKIPPED)
        dest_dir.mkdir(exist_ok=True)
        name = p.name.split(" ", 1)[1] if is_inbox_file(p) and " " in p.name else p.name   # "printed <stamp>"
        dest, n = dest_dir / name, 1
        while dest.exists():
            n += 1
            dest = dest_dir / f"{Path(name).stem} ({n}){Path(name).suffix}"
        os.replace(p, dest)
        _note_filed(dest)
        return dest
    except OSError:
        log.warning("Could not move the invoice PDF %s", p, exc_info=True)
        return None


def _filed(folder: Path) -> dict[str, list]:
    """{file name: [when it was filed, its size]} for a Done / Skipped folder; {} when there's no list or it can't be
    read (then nothing there is ever cleared)."""
    try:
        data = json.loads((folder / FILED_LIST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, list) and len(v) == 2
            and all(isinstance(x, (int, float)) for x in v) and Path(k).name == k and k.lower().endswith(".pdf")}


def _note_filed(path: Path) -> None:
    """Remember that TimeBooks put `path` where it is. If that can't be written the PDF just isn't cleared later."""
    items = {k: v for k, v in _filed(path.parent).items() if (path.parent / k).exists()}
    try:
        items[path.name] = [time.time(), path.stat().st_size]
        tmp = path.parent / (FILED_LIST + ".tmp")
        tmp.write_text(json.dumps(items), encoding="utf-8")
        os.replace(tmp, path.parent / FILED_LIST)
    except OSError:
        log.warning("Could not note the invoice PDF %s as filed", path, exc_info=True)


def old_filed(folder: str | os.PathLike, days: int = KEEP_DAYS, now: float | None = None) -> list[Path]:
    """Done / Skipped invoice PDFs filed more than `days` ago (all of them with days=0): what can be cleared. Only
    ones TimeBooks filed itself: the invoice folder can be Downloads, with a Done folder of the owner's own."""
    now = time.time() if now is None else now
    out = []
    for sub in (DONE, SKIPPED):
        d = Path(folder) / sub
        for name, (when, size) in _filed(d).items():
            p = d / name
            try:
                if p.is_file() and p.stat().st_size == size and now - when >= days * 86400:
                    out.append(p)
            except OSError:
                continue
    return sorted(out)
