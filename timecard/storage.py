"""Load/save the GridCraft-compatible .xlsx client file. Schema: see DESIGN.md."""
from __future__ import annotations

import base64
import binascii
import dataclasses
import os
import re
import tempfile
import zipfile
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import from_excel
from openpyxl.worksheet.worksheet import Worksheet

from .calc import ZERO
from . import __version__, branding, calc, copies, history
from . import assets as assets_mod
from . import expenses as expenses_mod
from . import sales as sales_mod
from .models import (
    Account, AccountEntry, Advance, Company, Employee, Expense, PayrollRecord, Reconciliation, Recurring, RepairOrder,
    Sale,
    TimeEntry, Trip, Vendor, VendorPayment, next_id, Asset,
)

LOGO_CHUNK = 30_000  # base64 characters per cell on the hidden Branding sheet
LOCKED_MSG = "The workbook is open in another program (GridCraft/Excel). Close it and try again."

FMT_DATE = "yyyy-mm-dd"
FMT_DAY_DATE = "ddd yyyy-mm-dd"
FMT_TIME = "h:mm AM/PM"
FMT_MONEY = "$#,##0.00"
FMT_HOURS = "0.00"

EMPLOYEE_HEADERS = ["EmployeeID", "FirstName", "LastName", "Address1", "Address2",
                    "PayType", "PayRate", "Active", "Notes", "SalaryBasis", "ClockPin", "W9OnFile", "W9Date",
                    "AdvancePerCheck", "HireDate", "LegalName", "BusinessName", "TaxClass", "TinType", "TinLast4",
                    "TinEncrypted", "Phone", "Email", "EmergencyContact", "EmergencyPhone", "PtoRate",
                    "PtoHours", "FullWeekHours"]
TIMELOG_HEADERS = ["Date", "EmployeeID", "Employee", "In1", "Out1", "In2", "Out2",
                   "LunchDeductMin", "Hours", "Notes", "SalaryHours", "HoursType", "In3", "Out3"]
PAYROLL_HEADERS = ["CheckNumber", "CheckDate", "PeriodStart", "PeriodEnd", "EmployeeID", "Employee",
                   "RegularHours", "OvertimeHours", "RegularPay", "OvertimePay", "GrossPay",
                   "FederalTax", "StateTax", "SocialSecurity", "Medicare", "OtherDeductions",
                   "NetPay", "Memo", "Voided", "LeaveHours", "LeavePay", "AdvanceRepaid"]
# PayrollRecord attribute for each Payroll column (same order as PAYROLL_HEADERS).
PAYROLL_FIELDS = ["check_number", "check_date", "period_start", "period_end", "employee_id",
                  "employee_name", "regular_hours", "overtime_hours", "regular_pay", "overtime_pay",
                  "gross_pay", "federal_tax", "state_tax", "social_security", "medicare",
                  "other_deductions", "net_pay", "memo", "voided", "leave_hours", "leave_pay", "advance_repaid"]
PAYROLL_MONEY = {"regular_pay", "overtime_pay", "gross_pay", "federal_tax", "state_tax",
                 "social_security", "medicare", "other_deductions", "net_pay", "leave_pay", "advance_repaid"}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
EXPENSE_HEADERS = ["ExpenseID", "Date", "Vendor", "VendorID", "Category", "Amount", "Tax", "PaymentMethod",
                   "CheckNumber", "Memo", "ReceiptFile", "Status", "Created", "RecurringID", "PersonID", "AccountID",
                   "RepairOrderID"]
VENDOR_HEADERS = ["VendorID", "Name", "Address1", "Address2", "Phone", "Email", "DefaultCategory", "Is1099",
                  "W9OnFile", "Notes", "Active", "LastMethod", "LastAccountID"]
ACCOUNT_HEADERS = ["AccountID", "Name", "Type", "Last4", "OpeningBalance", "Active"]
VENDOR_PAYMENT_HEADERS = ["CheckNumber", "CheckDate", "VendorID", "Payee", "Amount", "Memo", "ExpenseIDs",
                          "AccountID", "Voided"]
MILEAGE_HEADERS = ["TripID", "Date", "PersonID", "Person", "Purpose", "From", "To", "Miles", "Rate", "Amount", "Notes"]
SPLIT_HEADERS = ["ExpenseID", "Category", "Amount"]
RO_HEADERS = ["RepairOrderID", "Date", "RONumber", "Customer", "Vehicle", "Labor", "Parts", "SalesTax", "Total",
              "PaidBy", "Memo", "TaxRate", "TaxParts", "TaxLabor"]
RO_LINE_HEADERS = ["RepairOrderID", "EmployeeID", "Employee", "BookHours"]
SALE_HEADERS = ["SaleID", "Date", "Number", "Customer", "Amount", "Taxable", "SalesTax", "Total", "PaidBy", "Memo",
                "Source"]
ENTRY_HEADERS = ["EntryID", "Date", "AccountID", "Kind", "Amount", "Memo", "ToAccountID", "PersonID", "Carried"]
RECONCILE_HEADERS = ["AccountID", "StatementDate", "StatementBalance", "Finished"]
CLEARED_HEADERS = ["Key", "StatementDate"]
HISTORY_HEADERS = ["When", "Who", "Action", "Record", "Details"]
ADVANCE_HEADERS = ["AdvanceID", "EmployeeID", "Employee", "Date", "Amount", "Memo", "CarriedOver"]
ASSET_HEADERS = ["AssetID", "Name", "Kind", "Bought", "InService", "Cost", "Vendor", "Serial", "Location",
                 "BusinessPct", "Depreciation", "Value", "ValueDate", "ExpenseID", "ReceiptFile", "Gone", "GoneHow",
                 "SoldFor", "Notes"]
RECURRING_HEADERS = ["RecurringID", "Vendor", "Category", "Amount", "PaymentMethod", "Memo", "Every", "NextDate",
                     "Active", "Day", "WhenDue", "AccountID"]

# Workbook layout version, written to the Company sheet as `schema_version` (with the `app_version` that saved it).
# Bump it whenever a sheet or column is added, so an older copy of the app that opens a newer workbook won't save it
# and drop what it doesn't know about.
#   1 = 1.1.0-1.1.1 (no marker)
#   2 = 1.1.2: Employees SalaryBasis, TimeLog SalaryHours / HoursType, pay_hold_back
#   3 = 1.2.0: Payroll LeaveHours / LeavePay, the Closed day type, Company time off, Features and Locked by PIN keys
#   4 = 1.3.0: Expenses and Categories sheets, use_expenses / lock_expenses
#   5 = 1.3.0 (part 2): Recurring and Mileage sheets, Expenses RecurringID / PersonID, the Owner pay type
#   6 = 1.3.2: TimeLog In3 / Out3 (third punch pair); Employees ClockPin / W9OnFile / W9Date; clock_* settings
#   7 = 1.4: Vendors, Accounts and VendorPayments sheets; Expenses AccountID
#   8 = 1.5: Advances, ExpenseSplits, AccountEntries, Reconciliations, Cleared and History sheets; Employees
#       AdvancePerCheck; Payroll AdvanceRepaid; check_background_fade and the save stamp (workbook_id, save_ids, ...)
#   9 = 1.6: Employees HireDate, W-9 details (encrypted tax ID), contact, PtoRate, PtoHours, the Flat rate pay type;
#       RepairOrders, RepairOrderLines and Sales sheets; Expenses RepairOrderID; pto_*, tin_*, sales tax, jobs and
#       sales settings
#  10 = 1.7: Employees FullWeekHours; TimeLog HoursType "Unpaid leave" / "No call no show" (an older copy would pay
#       a whole unpaid week's salary); lock_dashboard and card_fee_percent settings
#  11 = 1.9: AccountEntries kind "Estimated tax"; est_tax_* settings (filing status, other income, withholding,
#       deductions, credits, last year's tax, 110%)
#  12 = 1.9: Assets sheet; use_assets / lock_assets settings
#  13 = 1.10: Recurring WhenDue / AccountID and the Weekly / Every 2 weeks repeats (an older copy would add a
#       "record it for me" bill as a draft, and read a weekly one as monthly); Vendors LastMethod / LastAccountID;
#       the home_snoozes setting
SCHEMA_VERSION = 13
META_KEYS = ("schema_version", "app_version")

# Hours WORKED (column I): 0 for PTO/Holiday/Sick/Closed (L); the typed salary hours (K) when set; else the three
# punch pairs (D-E, F-G, and M-N, the third pair added at the end in 1.3.2) less the lunch deduct.
HOURS_FORMULA = ('=IF(AND(L{r}<>"",L{r}<>"Worked"),0,IF(K{r}<>"",MAX(0,ROUND(K{r},2)),'
                 'MAX(0,ROUND((IF(AND(D{r}<>"",E{r}<>""),MOD(E{r}-D{r},1),0)'
                 '+IF(AND(F{r}<>"",G{r}<>""),MOD(G{r}-F{r},1),0)'
                 '+IF(AND(M{r}<>"",N{r}<>""),MOD(N{r}-M{r},1),0))*24-H{r}/60,2))))')


def _salary_hours(v: Any) -> Decimal | None:
    """SalaryHours cell -> Decimal hours (2 dp), or None when blank/unreadable."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        d = _to_decimal(v)
    except (InvalidOperation, ValueError):
        return None
    return calc.parse_hours(str(d)) if 0 <= d <= 24 else None


class WorkbookError(Exception):
    """A user-presentable problem reading or writing the workbook."""


# ---------------------------------------------------------------- cell value coercion

def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _to_decimal(v: Any) -> Decimal:
    if v is None or v == "":
        return ZERO
    try:
        if isinstance(v, Decimal):
            d = v
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            d = Decimal(str(v))
        else:
            d = Decimal(str(v).replace("$", "").replace(",", "").strip() or "0")
    except InvalidOperation:
        return ZERO
    # "NaN" / "Infinity" typed into a cell aren't amounts: like any other unreadable amount they load as 0
    return d if d.is_finite() else ZERO


def _to_int(v: Any, default: int = 0) -> int:
    try:
        return int(_to_decimal(v))
    except (InvalidOperation, ValueError):
        return default


def _to_bool(v: Any, default: bool = False) -> bool:
    if v is None or v == "":
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v).strip().lower() in ("yes", "y", "true", "1", "x")


def _to_date(v: Any) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        result = from_excel(v)
        return result.date() if isinstance(result, datetime) else None
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%a %Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _to_time(v: Any) -> time | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.time().replace(second=0, microsecond=0)
    if isinstance(v, time):
        return v.replace(second=0, microsecond=0, tzinfo=None)
    if isinstance(v, timedelta):
        v = v.total_seconds() / 86400
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        minutes = round((float(v) % 1) * 1440) % 1440
        return time(minutes // 60, minutes % 60)
    try:
        return calc.parse_time(str(v))
    except ValueError:
        return None


def _header_map(ws: Worksheet) -> dict[str, int]:
    """Header text (lowercase, no spaces) -> 0-based column index."""
    first = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
    return {re.sub(r"\s+", "", _text(h)).lower(): i for i, h in enumerate(first) if _text(h)}


def _rows(ws: Worksheet) -> list[dict[str, Any]]:
    """Data rows as dicts keyed by normalized header; fully blank rows skipped."""
    cols = _header_map(ws)
    out = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not any(c not in (None, "") for c in row):
            continue
        out.append({k: (row[i] if i < len(row) else None) for k, i in cols.items()})
    return out


# ---------------------------------------------------------------- sheet formatting

def _write_header(ws: Worksheet, headers: list[str], widths: list[float]) -> None:
    ws.append(headers)
    bold = Font(bold=True)
    for cell in ws[1]:
        cell.font = bold
    ws.freeze_panes = "A2"
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _fmt_row(ws: Worksheet, row: int, formats: dict[int, str]) -> None:
    for col, fmt in formats.items():
        ws.cell(row=row, column=col).number_format = fmt


# ---------------------------------------------------------------- the book

class TimecardBook:
    """In-memory client file: company settings, employees, time entries, payroll checks."""

    path: Path | None
    company: Company
    employees: dict[str, Employee]
    entries: dict[tuple[str, date], TimeEntry]
    payroll: list[PayrollRecord]
    logo_png: bytes  # company logo (PNG from branding.normalize_logo), b"" when none
    check_background: bytes  # picture behind the check face (JPEG from branding.normalize_background), b"" when none
    dirty: bool

    def __init__(self, company: Company | None = None, path: Path | None = None) -> None:
        self.path = path
        self.company = company or Company()
        self.employees = {}
        self.entries = {}
        self.payroll = []
        self.expenses: list[Expense] = []
        self.recurring: list[Recurring] = []
        self.trips: list[Trip] = []
        self.vendors: dict[str, Vendor] = {}
        self.accounts: dict[str, Account] = {}
        self.vendor_payments: list[VendorPayment] = []
        self.advances: list[Advance] = []
        self.repair_orders: list[RepairOrder] = []
        self.sales: list[Sale] = []
        self.assets: list[Asset] = []
        self.account_entries: list[AccountEntry] = []
        self.reconciliations: list[Reconciliation] = []
        self.cleared: dict[str, date] = {}   # register line key -> statement date it was reconciled with
        self.history: list[history.Change] = []
        self._history_base: dict = {}        # money records as last loaded / saved (history.snapshot)
        self.categories: list[str] = list(expenses_mod.DEFAULT_CATEGORIES)
        self.logo_png = b""
        self.check_background = b""
        self.dirty = False
        self.disk_stamp: tuple[int, int] | None = None   # (mtime_ns, size) of the file when loaded/saved
        self.schema_version = SCHEMA_VERSION   # of the file as loaded (1 for workbooks without the marker)
        self.saved_by = ""                     # app version that last saved the file, when it recorded one

    @staticmethod
    def _stamp(p: Path) -> tuple[int, int] | None:
        try:
            st = p.stat()
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size

    def changed_on_disk(self) -> bool:
        """True if the file was changed by something else (GridCraft, Excel, another PC) since it was loaded or
        last saved here."""
        if self.path is None or self.disk_stamp is None:
            return False
        now = self._stamp(Path(self.path))
        return now is not None and now != self.disk_stamp

    @property
    def from_newer_app(self) -> bool:
        """The file was saved by a newer TimeBooks whose sheets/columns this copy doesn't know, so saving over it
        would lose them. save() refuses to write it back to the same file."""
        return self.schema_version > SCHEMA_VERSION

    def newer_message(self) -> str:
        by = f" ({self.saved_by})" if self.saved_by else ""
        return (f"{Path(self.path).name if self.path else 'This workbook'} was saved by a newer version of TimeBooks"
                f"{by}. This copy can show it but can't save over it without losing information. Update this copy "
                "with Help > Check for Updates.")

    @classmethod
    def new(cls, company: Company) -> "TimecardBook":
        book = cls(company)
        book.dirty = True
        return book

    # ------------------------------------------------------------ load

    @classmethod
    def load(cls, path: str | Path) -> "TimecardBook":
        p = Path(path)
        if not p.exists():
            raise WorkbookError(f"File not found: {p}")
        try:
            wb = openpyxl.load_workbook(p, data_only=False)
        except PermissionError as exc:
            raise WorkbookError(LOCKED_MSG) from exc
        except (zipfile.BadZipFile, KeyError, OSError, ValueError) as exc:
            raise WorkbookError(f"{p.name} is not a readable .xlsx workbook ({exc}).") from exc

        stamp = cls._stamp(p)
        names = {n.lower(): n for n in wb.sheetnames}
        if "employees" not in names and "timelog" not in names:
            raise WorkbookError(f"{p.name} is not a TimeBooks workbook "
                                "(it has no Employees or TimeLog sheet).")
        book = cls(path=p)

        def sheet(name: str) -> Worksheet | None:
            return wb[names[name]] if name in names else None

        try:
            if (ws := sheet("company")) is not None:
                book.company = cls._read_company(ws)
                meta = cls._read_meta(ws)
                book.schema_version = max(_to_int(meta.get("schema_version"), 1), 1)
                book.saved_by = _text(meta.get("app_version"))
            else:
                book.schema_version = 1
            if (ws := sheet("employees")) is not None:
                for r in _rows(ws):
                    emp = cls._read_employee(r)
                    if emp:
                        book.employees[emp.employee_id] = emp
            if (ws := sheet("timelog")) is not None:
                for r in _rows(ws):
                    entry = cls._read_entry(r)
                    if entry and not entry.is_empty():
                        book.entries[entry.key] = entry
            if (ws := sheet("payroll")) is not None:
                for r in _rows(ws):
                    rec = cls._read_payroll(r)
                    if rec:
                        book.payroll.append(rec)
            if (ws := sheet("expenses")) is not None:
                for r in _rows(ws):
                    exp = cls._read_expense(r)
                    if exp:
                        book.expenses.append(exp)
            used: set[str] = set()
            for exp in book.expenses:   # blank or repeated ids (rows pasted in GridCraft) get fresh ones
                if not exp.expense_id or exp.expense_id in used:
                    exp.expense_id = expenses_mod.next_expense_id(book.expenses)
                used.add(exp.expense_id)
            if (ws := sheet("recurring")) is not None:
                for r in _rows(ws):
                    rec = cls._read_recurring(r)
                    if rec:
                        book.recurring.append(rec)
            if (ws := sheet("vendors")) is not None:
                for r in _rows(ws):
                    v = cls._read_vendor(r)
                    if v:
                        book.vendors[v.vendor_id] = v
            if (ws := sheet("accounts")) is not None:
                for r in _rows(ws):
                    acct = cls._read_account(r)
                    if acct:
                        book.accounts[acct.account_id] = acct
            if (ws := sheet("vendorpayments")) is not None:
                for r in _rows(ws):
                    vp = cls._read_vendor_payment(r)
                    if vp:
                        book.vendor_payments.append(vp)
            if (ws := sheet("repairorders")) is not None:
                for r in _rows(ws):
                    ro_id, d = _text(r.get("repairorderid")), _to_date(r.get("date"))
                    if ro_id and d is not None:
                        book.repair_orders.append(RepairOrder(
                            ro_id, d, _text(r.get("ronumber")), _text(r.get("customer")), _text(r.get("vehicle")),
                            calc.money(_to_decimal(r.get("labor"))), calc.money(_to_decimal(r.get("parts"))),
                            calc.money(_to_decimal(r.get("salestax"))), _text(r.get("paidby")) or "Other",
                            _text(r.get("memo")), tax_rate=_to_decimal(r.get("taxrate")),
                            tax_parts=_to_bool(r.get("taxparts"), default=True), tax_labor=_to_bool(r.get("taxlabor"))))
            if (ws := sheet("sales")) is not None:
                for r in _rows(ws):
                    sale_id, d = _text(r.get("saleid")), _to_date(r.get("date"))
                    if sale_id and d is not None:
                        book.sales.append(Sale(
                            sale_id, d, _text(r.get("number")), _text(r.get("customer")),
                            calc.money(_to_decimal(r.get("amount"))), calc.money(_to_decimal(r.get("taxable"))),
                            calc.money(_to_decimal(r.get("salestax"))), _text(r.get("paidby")) or "Other",
                            _text(r.get("memo")), _text(r.get("source"))))
            used: set[str] = set()
            for s in book.sales:   # a repeated id (1.10 test copies, rows pasted in GridCraft) gets a fresh one
                if s.sale_id in used:
                    s.sale_id = sales_mod.next_sale_id(book.sales)
                used.add(s.sale_id)
            if (ws := sheet("assets")) is not None:
                for r in _rows(ws):
                    a = cls._read_asset(r)
                    if a:
                        book.assets.append(a)
            seen: set[str] = set()
            for a in book.assets:   # blank or repeated ids (rows pasted in GridCraft) get fresh ones
                if not a.asset_id or a.asset_id in seen:
                    a.asset_id = assets_mod.next_asset_id(book.assets)
                seen.add(a.asset_id)
            if (ws := sheet("repairorderlines")) is not None:
                ros = {ro.ro_id: ro for ro in book.repair_orders}
                for r in _rows(ws):
                    ro = ros.get(_text(r.get("repairorderid")))
                    if ro is not None and _text(r.get("employeeid")):
                        ro.lines.append((_text(r.get("employeeid")), calc.money(_to_decimal(r.get("bookhours")))))
            if (ws := sheet("expensesplits")) is not None:
                by_id = {e.expense_id: e for e in book.expenses}
                for r in _rows(ws):
                    e = by_id.get(_text(r.get("expenseid")))
                    if e is not None and _text(r.get("category")):
                        e.splits.append((_text(r.get("category")), calc.money(_to_decimal(r.get("amount")))))
            if (ws := sheet("accountentries")) is not None:
                for r in _rows(ws):
                    m = cls._read_entry_money(r)
                    if m:
                        book.account_entries.append(m)
            if (ws := sheet("reconciliations")) is not None:
                for r in _rows(ws):
                    d = _to_date(r.get("statementdate"))
                    if _text(r.get("accountid")) and d is not None:
                        book.reconciliations.append(Reconciliation(
                            _text(r.get("accountid")), d, calc.money(_to_decimal(r.get("statementbalance"))),
                            _text(r.get("finished"))))
            if (ws := sheet("cleared")) is not None:
                for r in _rows(ws):
                    d = _to_date(r.get("statementdate"))
                    if _text(r.get("key")) and d is not None:
                        book.cleared[_text(r.get("key"))] = d
            if (ws := sheet("history")) is not None:
                book.history = [history.Change(_text(r.get("when")), _text(r.get("who")), _text(r.get("action")),
                                               _text(r.get("record")), _text(r.get("details")))
                                for r in _rows(ws) if _text(r.get("record"))]
            if (ws := sheet("advances")) is not None:
                for r in _rows(ws):
                    adv = cls._read_advance(r)
                    if adv:
                        book.advances.append(adv)
            if (ws := sheet("mileage")) is not None:
                for r in _rows(ws):
                    trip = cls._read_trip(r)
                    if trip:
                        book.trips.append(trip)
            if (ws := sheet("categories")) is not None:
                cats = [_text(r.get("category")) for r in _rows(ws)]
                book.categories = [c for c in dict.fromkeys(cats) if c] or list(expenses_mod.DEFAULT_CATEGORIES)
            if (ws := sheet("branding")) is not None:
                book.logo_png = cls._read_logo(ws)
                book.check_background = cls._read_logo(ws, "check_bg")
        finally:
            wb.close()
        book.dirty = False
        book.disk_stamp = stamp
        book._history_base = history.snapshot(book)
        return book

    @staticmethod
    def _read_meta(ws: Worksheet) -> dict[str, Any]:
        """The schema_version / app_version rows of the Company sheet."""
        pairs = ((tuple(row) + (None, None))[:2] for row in ws.iter_rows(min_row=2, max_col=2, values_only=True))
        return {_text(k): v for k, v in pairs if _text(k) in META_KEYS}

    @staticmethod
    def _read_company(ws: Worksheet) -> Company:
        values: dict[str, Any] = {}
        for row in ws.iter_rows(min_row=2, max_col=2, values_only=True):
            key, value = (tuple(row) + (None, None))[:2]
            if _text(key):
                values[_text(key)] = value
        defaults = Company()
        kwargs: dict[str, Any] = {}
        for f in dataclasses.fields(Company):
            if f.name not in values or values[f.name] is None:
                continue
            raw, default = values[f.name], getattr(defaults, f.name)
            try:
                if isinstance(default, bool):
                    kwargs[f.name] = _to_bool(raw, default)
                elif isinstance(default, int):
                    kwargs[f.name] = _to_int(raw, default)
                elif isinstance(default, float):
                    kwargs[f.name] = float(_to_decimal(raw))
                else:
                    kwargs[f.name] = _text(raw)
            except (InvalidOperation, ValueError):
                pass  # keep the default
        if values.get("pay_hold_back") in (None, ""):
            # Workbooks from before Pay timing existed: keep paying the period that has ended, as 1.1.1 did.
            kwargs["pay_hold_back"] = "one"
        return Company(**kwargs)

    @staticmethod
    def _read_employee(r: dict[str, Any]) -> Employee | None:
        emp_id = _text(r.get("employeeid"))
        if not emp_id:
            return None
        pay_type = _text(r.get("paytype")) or "Hourly"
        basis = _text(r.get("salarybasis")).lower().replace(" ", "")
        return Employee(
            employee_id=emp_id,
            first_name=_text(r.get("firstname")),
            last_name=_text(r.get("lastname")),
            address1=_text(r.get("address1")),
            address2=_text(r.get("address2")),
            pay_type="Salary" if pay_type.lower().startswith("sal") else "Owner" if pay_type.lower() == "owner"
            else "Flat rate" if pay_type.lower().replace(" ", "").replace("-", "") == "flatrate" else "Hourly",
            pay_rate=calc.money(_to_decimal(r.get("payrate"))),
            active=_to_bool(r.get("active"), default=True),
            notes=_text(r.get("notes")),
            salary_basis="Per Period" if basis.startswith("per") else "Annual",  # missing column: yearly
            clock_pin=_text(r.get("clockpin")),
            w9_on_file=_to_bool(r.get("w9onfile")),
            w9_date=_to_date(r.get("w9date")),
            advance_per_check=max(calc.money(_to_decimal(r.get("advancepercheck"))), ZERO),
            hire_date=_to_date(r.get("hiredate")),
            legal_name=_text(r.get("legalname")), business_name=_text(r.get("businessname")),
            tax_class=_text(r.get("taxclass")), tin_type=_text(r.get("tintype")),
            tin_last4="".join(ch for ch in _text(r.get("tinlast4")) if ch.isdigit())[-4:],
            tin_enc=_text(r.get("tinencrypted")), phone=_text(r.get("phone")), email=_text(r.get("email")),
            emergency_contact=_text(r.get("emergencycontact")), emergency_phone=_text(r.get("emergencyphone")),
            pto_rate=max(calc.money(_to_decimal(r.get("ptorate"))), ZERO),
            pto_allowance_hours=max(calc.money(_to_decimal(r.get("ptohours"))), ZERO),
            full_week_hours=calc.money(_to_decimal(r.get("fullweekhours"))) or Decimal("36"),   # blank: 36
        )

    @staticmethod
    def _read_entry(r: dict[str, Any]) -> TimeEntry | None:
        d = _to_date(r.get("date"))
        emp_id = _text(r.get("employeeid"))
        if d is None or not emp_id:
            return None
        return TimeEntry(
            work_date=d,
            employee_id=emp_id,
            in1=_to_time(r.get("in1")),
            out1=_to_time(r.get("out1")),
            in2=_to_time(r.get("in2")),
            out2=_to_time(r.get("out2")),
            in3=_to_time(r.get("in3")),
            out3=_to_time(r.get("out3")),
            lunch_deduct_min=max(_to_int(r.get("lunchdeductmin")), 0),
            notes=_text(r.get("notes")),
            salary_hours=_salary_hours(r.get("salaryhours")),
            hours_type=calc.hours_type(TimeEntry(d, emp_id, hours_type=_text(r.get("hourstype")))),
        )

    @staticmethod
    def _read_expense(r: dict[str, Any]) -> Expense | None:
        exp_id, d = _text(r.get("expenseid")), _to_date(r.get("date"))
        if d is None:
            return None
        check = _to_int(r.get("checknumber"), 0)
        status = _text(r.get("status")).capitalize()
        return Expense(
            expense_id=exp_id, expense_date=d, vendor=_text(r.get("vendor")), vendor_id=_text(r.get("vendorid")),
            category=_text(r.get("category")), amount=calc.money(_to_decimal(r.get("amount"))),
            tax=calc.money(_to_decimal(r.get("tax"))), payment_method=_text(r.get("paymentmethod")) or "Other",
            check_number=check or None, memo=_text(r.get("memo")), receipt_file=_text(r.get("receiptfile")),
            status=status if status in expenses_mod.STATUSES else "Approved", created=_text(r.get("created")),
            recurring_id=_text(r.get("recurringid")), person_id=_text(r.get("personid")),
            account_id=_text(r.get("accountid")), ro_id=_text(r.get("repairorderid")))

    @staticmethod
    def _read_vendor(r: dict[str, Any]) -> Vendor | None:
        vid, name = _text(r.get("vendorid")), _text(r.get("name"))
        if not vid or not name:
            return None
        return Vendor(vendor_id=vid, name=name, address1=_text(r.get("address1")), address2=_text(r.get("address2")),
                      phone=_text(r.get("phone")), email=_text(r.get("email")),
                      default_category=_text(r.get("defaultcategory")), is_1099=_to_bool(r.get("is1099")),
                      w9_on_file=_to_bool(r.get("w9onfile")), notes=_text(r.get("notes")),
                      active=_to_bool(r.get("active"), True), last_method=_text(r.get("lastmethod")),
                      last_account_id=_text(r.get("lastaccountid")))

    @staticmethod
    def _read_asset(r: dict[str, Any]) -> Asset | None:
        name = _text(r.get("name"))
        if not name:
            return None
        pct = _to_decimal(r.get("businesspct")) if _text(r.get("businesspct")) else Decimal("100")
        return Asset(asset_id=_text(r.get("assetid")), name=name, kind=_text(r.get("kind")) or "Other",
                     bought=_to_date(r.get("bought")), in_service=_to_date(r.get("inservice")),
                     cost=calc.money(_to_decimal(r.get("cost"))), vendor=_text(r.get("vendor")),
                     serial=_text(r.get("serial")), location=_text(r.get("location")),
                     business_pct=min(max(pct, ZERO), Decimal("100")),
                     depreciation=calc.money(_to_decimal(r.get("depreciation"))),
                     value=calc.money(_to_decimal(r.get("value"))), value_date=_to_date(r.get("valuedate")),
                     expense_id=_text(r.get("expenseid")), receipt_file=_text(r.get("receiptfile")),
                     gone=_to_date(r.get("gone")), gone_how=_text(r.get("gonehow")),
                     sold_for=calc.money(_to_decimal(r.get("soldfor"))), notes=_text(r.get("notes")))

    @staticmethod
    def _read_account(r: dict[str, Any]) -> Account | None:
        aid, name = _text(r.get("accountid")), _text(r.get("name"))
        if not aid or not name:
            return None
        return Account(account_id=aid, name=name, kind=_text(r.get("type")) or "Checking",
                       last4=re.sub(r"\D", "", _text(r.get("last4")))[-4:],
                       opening_balance=calc.money(_to_decimal(r.get("openingbalance"))),
                       active=_to_bool(r.get("active"), True))

    @staticmethod
    def _read_vendor_payment(r: dict[str, Any]) -> VendorPayment | None:
        num, d = _to_int(r.get("checknumber"), 0), _to_date(r.get("checkdate"))
        if not num or d is None:
            return None
        return VendorPayment(check_number=num, check_date=d, vendor_id=_text(r.get("vendorid")),
                             payee=_text(r.get("payee")), amount=calc.money(_to_decimal(r.get("amount"))),
                             memo=_text(r.get("memo")), expense_ids=_text(r.get("expenseids")),
                             account_id=_text(r.get("accountid")), voided=_to_bool(r.get("voided")))

    @staticmethod
    def _read_entry_money(r: dict[str, Any]) -> AccountEntry | None:
        entry_id, d = _text(r.get("entryid")), _to_date(r.get("date"))
        if not entry_id or d is None or not _text(r.get("kind")):
            return None
        return AccountEntry(entry_id=entry_id, entry_date=d, account_id=_text(r.get("accountid")),
                            kind=_text(r.get("kind")), amount=calc.money(_to_decimal(r.get("amount"))),
                            memo=_text(r.get("memo")), to_account_id=_text(r.get("toaccountid")),
                            person_id=_text(r.get("personid")), carried=_to_bool(r.get("carried")))

    @staticmethod
    def _read_advance(r: dict[str, Any]) -> Advance | None:
        adv_id, emp_id, d = _text(r.get("advanceid")), _text(r.get("employeeid")), _to_date(r.get("date"))
        if not adv_id or not emp_id or d is None:
            return None
        return Advance(advance_id=adv_id, employee_id=emp_id, advance_date=d,
                       amount=calc.money(_to_decimal(r.get("amount"))), memo=_text(r.get("memo")),
                       carried_over=_to_bool(r.get("carriedover")))

    @staticmethod
    def _read_trip(r: dict[str, Any]) -> Trip | None:
        trip_id, d = _text(r.get("tripid")), _to_date(r.get("date"))
        if not trip_id or d is None:
            return None
        return Trip(trip_id=trip_id, trip_date=d, person_id=_text(r.get("personid")), purpose=_text(r.get("purpose")),
                    from_place=_text(r.get("from")), to_place=_text(r.get("to")),
                    miles=calc.money(_to_decimal(r.get("miles"))), rate=_to_decimal(r.get("rate")),
                    notes=_text(r.get("notes")))

    @staticmethod
    def _read_recurring(r: dict[str, Any]) -> Recurring | None:
        rec_id, vendor = _text(r.get("recurringid")), _text(r.get("vendor"))
        if not rec_id or not vendor:
            return None
        every = _text(r.get("every")).capitalize()
        when_due = _text(r.get("whendue")).lower()
        return Recurring(recurring_id=rec_id, vendor=vendor, category=_text(r.get("category")),
                         amount=calc.money(_to_decimal(r.get("amount"))),
                         payment_method=_text(r.get("paymentmethod")) or "Other", memo=_text(r.get("memo")),
                         every=every if every in expenses_mod.REPEATS else "Monthly",
                         next_date=_to_date(r.get("nextdate")), active=_to_bool(r.get("active"), True),
                         day=min(max(_to_int(r.get("day"), 0), 0), 31),
                         when_due=when_due if when_due in expenses_mod.WHEN_DUE else expenses_mod.CHECK,
                         account_id=_text(r.get("accountid")))

    @staticmethod
    def _read_payroll(r: dict[str, Any]) -> PayrollRecord | None:
        num = _to_int(r.get("checknumber"), 0)
        emp_id = _text(r.get("employeeid"))
        check_date = _to_date(r.get("checkdate"))
        if not num or not emp_id or check_date is None:
            return None
        kwargs: dict[str, Any] = {}
        for header, name in zip(PAYROLL_HEADERS, PAYROLL_FIELDS):
            raw = r.get(header.lower())
            if name in ("check_number", "employee_id"):
                continue
            if name in ("check_date", "period_start", "period_end"):
                kwargs[name] = _to_date(raw) or check_date
            elif name in ("regular_hours", "overtime_hours", "leave_hours") or name in PAYROLL_MONEY:
                kwargs[name] = calc.money(_to_decimal(raw))
            elif name == "voided":
                kwargs[name] = _to_bool(raw)
            else:
                kwargs[name] = _text(raw)
        return PayrollRecord(check_number=num, employee_id=emp_id, **kwargs)

    # ------------------------------------------------------------ save

    def save(self, path: str | Path | None = None) -> Path:
        target = Path(path) if path is not None else self.path
        if target is None:
            raise WorkbookError("No file name chosen for this workbook.")
        target = target.resolve()
        if self.from_newer_app and self.path is not None and target == Path(self.path).resolve():
            raise WorkbookError(self.newer_message())
        before = (self.company.workbook_id, self.company.save_ids, self.company.last_saved_on,
                  self.company.last_saved_at)
        copies.stamp_save(self.company)   # so a PC copy and a USB copy can tell which has the newer work
        snap = history.snapshot(self)
        logged = len(self.history)
        self.history += history.changes(self._history_base, snap)   # what changed since it was opened / saved
        try:
            wb = self._build_workbook()
        except Exception:
            (self.company.workbook_id, self.company.save_ids, self.company.last_saved_on,
             self.company.last_saved_at) = before
            del self.history[logged:]
            raise
        tmp_name: str | None = None
        try:
            fd, tmp_name = tempfile.mkstemp(prefix=f".~{target.stem}-", suffix=".xlsx",
                                            dir=target.parent)
            os.close(fd)
            wb.save(tmp_name)
            os.replace(tmp_name, target)
            tmp_name = None
        except PermissionError as exc:
            (self.company.workbook_id, self.company.save_ids, self.company.last_saved_on,
             self.company.last_saved_at) = before
            del self.history[logged:]
            raise WorkbookError(LOCKED_MSG) from exc
        except OSError as exc:
            (self.company.workbook_id, self.company.save_ids, self.company.last_saved_on,
             self.company.last_saved_at) = before
            del self.history[logged:]
            raise WorkbookError(f"Could not save {target.name}: {exc}") from exc
        finally:
            if tmp_name and os.path.exists(tmp_name):
                try:
                    os.remove(tmp_name)
                except OSError:
                    pass
        self.path = target
        self.dirty = False
        self._history_base = snap
        self.disk_stamp = self._stamp(target)
        self.schema_version, self.saved_by = SCHEMA_VERSION, __version__
        return target

    # ------------------------------------------------------------ branding

    def set_logo(self, image: bytes | str | Path) -> None:
        """Store a company logo from image bytes or a file path (normalized to a small PNG)."""
        data = image if isinstance(image, bytes) else Path(image).read_bytes()
        self.logo_png = branding.normalize_logo(data)
        self.dirty = True

    def clear_logo(self) -> None:
        self.logo_png = b""
        self.dirty = True

    def set_check_background(self, image: bytes | str | Path) -> None:
        """Store the check-face picture from image bytes or a file path (cropped to the check, as a JPEG)."""
        data = image if isinstance(image, bytes) else Path(image).read_bytes()
        self.check_background = branding.normalize_background(data)
        self.dirty = True

    def clear_check_background(self) -> None:
        self.check_background = b""
        self.dirty = True

    @staticmethod
    def _read_logo(ws: Worksheet, key: str = "logo_png") -> bytes:
        """A picture stored on the Branding sheet as base64 chunks named key_000, key_001, ..."""
        chunks = [str(r[1].value) for r in ws.iter_rows(min_row=2, max_col=2)
                  if str(r[0].value or "").startswith(key + "_") and r[1].value]
        try:
            return base64.b64decode("".join(chunks), validate=True) if chunks else b""
        except (ValueError, binascii.Error):
            return b""  # a damaged logo shouldn't stop the workbook from opening

    def _write_branding(self, ws: Worksheet) -> None:
        """Logo and check picture as base64 text in chunks (a cell holds at most 32,767 characters). The sheet is
        hidden."""
        _write_header(ws, ["Key", "Value"], [14, 80])
        for key, data in (("logo_png", self.logo_png), ("check_bg", self.check_background)):
            text = base64.b64encode(data).decode("ascii")
            for i in range(0, len(text), LOGO_CHUNK):
                ws.append([f"{key}_{i // LOGO_CHUNK:03d}", text[i:i + LOGO_CHUNK]])
        ws.sheet_state = "hidden"

    def _build_workbook(self) -> openpyxl.Workbook:
        wb = openpyxl.Workbook()
        ws_company = wb.active
        ws_company.title = "Company"
        self._write_company(ws_company)
        self._write_employees(wb.create_sheet("Employees"))
        self._write_timelog(wb.create_sheet("TimeLog"))
        self._write_payroll(wb.create_sheet("Payroll"))
        self._write_summary(wb.create_sheet("Summary"))
        self._write_expenses(wb.create_sheet("Expenses"))
        self._write_categories(wb.create_sheet("Categories"))
        self._write_recurring(wb.create_sheet("Recurring"))
        self._write_mileage(wb.create_sheet("Mileage"))
        self._write_vendors(wb.create_sheet("Vendors"))
        self._write_accounts(wb.create_sheet("Accounts"))
        self._write_vendor_payments(wb.create_sheet("VendorPayments"))
        self._write_advances(wb.create_sheet("Advances"))
        self._write_expense_splits(wb.create_sheet("ExpenseSplits"))
        self._write_account_entries(wb.create_sheet("AccountEntries"))
        self._write_reconciliations(wb.create_sheet("Reconciliations"))   # and the Cleared sheet after it
        self._write_history(wb.create_sheet("History"))
        self._write_repair_orders(wb.create_sheet("RepairOrders"))   # and the RepairOrderLines sheet after it
        self._write_sales(wb.create_sheet("Sales"))
        self._write_assets(wb.create_sheet("Assets"))
        if self.logo_png or self.check_background:
            self._write_branding(wb.create_sheet("Branding"))
        return wb

    def _write_company(self, ws: Worksheet) -> None:
        _write_header(ws, ["Setting", "Value"], [28, 44])
        for f in dataclasses.fields(Company):
            ws.append([f.name, getattr(self.company, f.name)])
        ws.append(["schema_version", SCHEMA_VERSION])
        ws.append(["app_version", __version__])
        # Keep bank numbers as text so leading zeros survive.
        for row in ws.iter_rows(min_row=2):
            if row[0].value in ("routing_number", "account_number"):
                row[1].number_format = "@"

    def _write_employees(self, ws: Worksheet) -> None:
        _write_header(ws, EMPLOYEE_HEADERS, [12, 14, 16, 28, 28, 10, 12, 8, 30, 12, 14, 10, 12, 14, 12,
                                             22, 22, 18, 8, 8, 16, 14, 24, 22, 14, 10, 14])
        for emp in sorted(self.employees.values(), key=lambda e: e.employee_id):
            ws.append([emp.employee_id, emp.first_name, emp.last_name, emp.address1, emp.address2,
                       emp.pay_type, float(calc.money(emp.pay_rate)),
                       "Yes" if emp.active else "No", emp.notes,
                       ("Per Period" if calc.salary_is_per_period(emp) else "Annual")
                       if emp.pay_type.strip().lower() == "salary" else "",
                       emp.clock_pin, "Yes" if emp.w9_on_file else "No", emp.w9_date,
                       float(emp.advance_per_check), emp.hire_date, emp.legal_name, emp.business_name,
                       emp.tax_class, emp.tin_type, emp.tin_last4, emp.tin_enc, emp.phone, emp.email,
                       emp.emergency_contact, emp.emergency_phone, float(calc.money(emp.pto_rate)),
                       float(calc.money(emp.pto_allowance_hours)), float(calc.money(emp.full_week_hours))])
            ws.cell(ws.max_row, EMPLOYEE_HEADERS.index("TinLast4") + 1).number_format = "@"   # text: "0123"
            if emp.w9_date:
                ws.cell(ws.max_row, 13).number_format = FMT_DATE
            if emp.hire_date:
                ws.cell(ws.max_row, 15).number_format = FMT_DATE
            _fmt_row(ws, ws.max_row, {7: FMT_MONEY, 14: FMT_MONEY})

    def _write_timelog(self, ws: Worksheet) -> None:
        _write_header(ws, TIMELOG_HEADERS, [16, 12, 22, 11, 11, 11, 11, 15, 8, 30, 12, 11, 11, 11])
        for entry in sorted(self.entries.values(), key=lambda e: (e.work_date, e.employee_id)):
            r = ws.max_row + 1
            emp = self.employees.get(entry.employee_id)
            ws.append([entry.work_date, entry.employee_id, emp.display_name if emp else "",
                       entry.in1, entry.out1, entry.in2, entry.out2,
                       int(entry.lunch_deduct_min or 0), HOURS_FORMULA.format(r=r), entry.notes,
                       float(entry.salary_hours) if entry.salary_hours is not None else None,
                       "" if calc.hours_type(entry) == "Worked" else calc.hours_type(entry),
                       entry.in3, entry.out3])
            _fmt_row(ws, r, {1: FMT_DAY_DATE, 4: FMT_TIME, 5: FMT_TIME, 6: FMT_TIME, 7: FMT_TIME,
                             9: FMT_HOURS, 11: FMT_HOURS, 13: FMT_TIME, 14: FMT_TIME})

    def _write_payroll(self, ws: Worksheet) -> None:
        _write_header(ws, PAYROLL_HEADERS, [12, 12, 12, 12, 12, 22] + [13] * 11 + [24, 8, 12, 12, 14])
        for rec in sorted(self.payroll, key=lambda p: p.check_number):
            row: list[Any] = []
            for name in PAYROLL_FIELDS:
                v = getattr(rec, name)
                if isinstance(v, Decimal):
                    v = float(v)
                elif isinstance(v, bool):
                    v = "Yes" if v else "No"
                row.append(v)
            ws.append(row)
            formats = {2: FMT_DATE, 3: FMT_DATE, 4: FMT_DATE, 7: FMT_HOURS, 8: FMT_HOURS,
                       PAYROLL_FIELDS.index("leave_hours") + 1: FMT_HOURS}
            formats.update({PAYROLL_FIELDS.index(f) + 1: FMT_MONEY for f in PAYROLL_MONEY})
            _fmt_row(ws, ws.max_row, formats)

    def _write_expenses(self, ws: Worksheet) -> None:
        _write_header(ws, EXPENSE_HEADERS, [10, 12, 24, 10, 20, 12, 10, 14, 11, 30, 40, 10, 18])
        for e in sorted(self.expenses, key=lambda e: (e.expense_date, e.expense_id)):
            ws.append([e.expense_id, e.expense_date, e.vendor, e.vendor_id, e.category, float(e.amount), float(e.tax),
                       e.payment_method, e.check_number, e.memo, e.receipt_file, e.status, e.created,
                       e.recurring_id, e.person_id, e.account_id, e.ro_id])
            _fmt_row(ws, ws.max_row, {2: FMT_DATE, 6: FMT_MONEY, 7: FMT_MONEY})

    def _write_vendors(self, ws: Worksheet) -> None:
        _write_header(ws, VENDOR_HEADERS, [10, 28, 28, 28, 14, 24, 20, 8, 9, 30, 7, 14, 12])
        for v in sorted(self.vendors.values(), key=lambda v: v.vendor_id):
            ws.append([v.vendor_id, v.name, v.address1, v.address2, v.phone, v.email, v.default_category,
                       "Yes" if v.is_1099 else "No", "Yes" if v.w9_on_file else "No", v.notes,
                       "Yes" if v.active else "No", v.last_method, v.last_account_id])

    def _write_accounts(self, ws: Worksheet) -> None:
        _write_header(ws, ACCOUNT_HEADERS, [10, 24, 12, 8, 14, 7])
        for a in sorted(self.accounts.values(), key=lambda a: a.account_id):
            ws.append([a.account_id, a.name, a.kind, a.last4, float(a.opening_balance), "Yes" if a.active else "No"])
            _fmt_row(ws, ws.max_row, {5: FMT_MONEY})

    def _write_vendor_payments(self, ws: Worksheet) -> None:
        _write_header(ws, VENDOR_PAYMENT_HEADERS, [12, 12, 10, 28, 12, 30, 24, 10, 7])
        for p in sorted(self.vendor_payments, key=lambda p: p.check_number):
            ws.append([p.check_number, p.check_date, p.vendor_id, p.payee, float(p.amount), p.memo, p.expense_ids,
                       p.account_id, "Yes" if p.voided else "No"])
            _fmt_row(ws, ws.max_row, {2: FMT_DATE, 5: FMT_MONEY})

    def _write_repair_orders(self, ws: Worksheet) -> None:
        _write_header(ws, RO_HEADERS, [12, 12, 10, 24, 24, 12, 12, 11, 12, 9, 30, 9, 9, 9])
        lines = ws.parent.create_sheet("RepairOrderLines")
        _write_header(lines, RO_LINE_HEADERS, [12, 11, 22, 10])
        for ro in sorted(self.repair_orders, key=lambda ro: (ro.ro_date, ro.ro_id)):
            ws.append([ro.ro_id, ro.ro_date, ro.ro_number, ro.customer, ro.vehicle, float(ro.labor), float(ro.parts),
                       float(ro.sales_tax), float(ro.total), ro.paid_by, ro.memo, float(ro.tax_rate),
                       "Yes" if ro.tax_parts else "No", "Yes" if ro.tax_labor else "No"])
            _fmt_row(ws, ws.max_row, {2: FMT_DATE, 6: FMT_MONEY, 7: FMT_MONEY, 8: FMT_MONEY, 9: FMT_MONEY})
            for eid, hrs in ro.lines:
                emp = self.employees.get(eid)
                lines.append([ro.ro_id, eid, emp.display_name if emp else "", float(hrs)])
                _fmt_row(lines, lines.max_row, {4: FMT_HOURS})

    def _write_assets(self, ws: Worksheet) -> None:
        _write_header(ws, ASSET_HEADERS, [9, 30, 20, 12, 12, 12, 22, 20, 16, 9, 12, 12, 12, 10, 40, 12, 14, 12, 30])
        for a in sorted(self.assets, key=lambda a: a.asset_id):
            ws.append([a.asset_id, a.name, a.kind, a.bought, a.in_service, float(a.cost), a.vendor, a.serial,
                       a.location, float(a.business_pct), float(a.depreciation), float(a.value), a.value_date,
                       a.expense_id, a.receipt_file, a.gone, a.gone_how, float(a.sold_for), a.notes])
            _fmt_row(ws, ws.max_row, {4: FMT_DATE, 5: FMT_DATE, 6: FMT_MONEY, 11: FMT_MONEY, 12: FMT_MONEY,
                                      13: FMT_DATE, 16: FMT_DATE, 18: FMT_MONEY})

    def _write_sales(self, ws: Worksheet) -> None:
        _write_header(ws, SALE_HEADERS, [10, 12, 12, 26, 12, 12, 11, 12, 9, 30, 30])
        for s in sorted(self.sales, key=lambda s: (s.sale_date, s.sale_id)):
            ws.append([s.sale_id, s.sale_date, s.number, s.customer, float(s.amount), float(s.taxable),
                       float(s.sales_tax), float(s.total), s.paid_by, s.memo, s.source])
            _fmt_row(ws, ws.max_row, {2: FMT_DATE, 5: FMT_MONEY, 6: FMT_MONEY, 7: FMT_MONEY, 8: FMT_MONEY})

    def _write_expense_splits(self, ws: Worksheet) -> None:
        _write_header(ws, SPLIT_HEADERS, [10, 24, 12])
        for e in sorted(self.expenses, key=lambda e: e.expense_id):
            for cat, amt in e.splits:
                ws.append([e.expense_id, cat, float(amt)])
                _fmt_row(ws, ws.max_row, {3: FMT_MONEY})

    def _write_account_entries(self, ws: Worksheet) -> None:
        _write_header(ws, ENTRY_HEADERS, [10, 12, 10, 22, 12, 36, 11, 10, 8])
        for m in sorted(self.account_entries, key=lambda m: (m.entry_date, m.entry_id)):
            ws.append([m.entry_id, m.entry_date, m.account_id, m.kind, float(m.amount), m.memo, m.to_account_id,
                       m.person_id, "Yes" if m.carried else "No"])
            _fmt_row(ws, ws.max_row, {2: FMT_DATE, 5: FMT_MONEY})

    def _write_reconciliations(self, ws: Worksheet) -> None:
        _write_header(ws, RECONCILE_HEADERS, [10, 14, 16, 20])
        for r in sorted(self.reconciliations, key=lambda r: (r.account_id, r.statement_date)):
            ws.append([r.account_id, r.statement_date, float(r.statement_balance), r.finished])
            _fmt_row(ws, ws.max_row, {2: FMT_DATE, 3: FMT_MONEY})
        ws_cleared = ws.parent.create_sheet("Cleared")
        _write_header(ws_cleared, CLEARED_HEADERS, [18, 14])
        for key, d in sorted(self.cleared.items()):
            ws_cleared.append([key, d])
            _fmt_row(ws_cleared, ws_cleared.max_row, {2: FMT_DATE})

    def _write_history(self, ws: Worksheet) -> None:
        _write_header(ws, HISTORY_HEADERS, [20, 26, 10, 26, 90])
        for c in self.history:
            ws.append([c.when, c.who, c.action, c.record, c.details])

    def _write_advances(self, ws: Worksheet) -> None:
        _write_header(ws, ADVANCE_HEADERS, [10, 12, 22, 12, 12, 36, 12])
        for a in sorted(self.advances, key=lambda a: (a.advance_date, a.advance_id)):
            emp = self.employees.get(a.employee_id)
            ws.append([a.advance_id, a.employee_id, emp.display_name if emp else "", a.advance_date, float(a.amount),
                       a.memo, "Yes" if a.carried_over else "No"])
            _fmt_row(ws, ws.max_row, {4: FMT_DATE, 5: FMT_MONEY})

    def _write_mileage(self, ws: Worksheet) -> None:
        _write_header(ws, MILEAGE_HEADERS, [10, 12, 10, 22, 30, 20, 20, 9, 8, 11, 30])
        for t in sorted(self.trips, key=lambda t: (t.trip_date, t.trip_id)):
            emp = self.employees.get(t.person_id)
            ws.append([t.trip_id, t.trip_date, t.person_id, emp.display_name if emp else "", t.purpose, t.from_place,
                       t.to_place, float(t.miles), float(t.rate), float(t.amount), t.notes])
            _fmt_row(ws, ws.max_row, {2: FMT_DATE, 9: "$0.000", 10: FMT_MONEY})

    def _write_recurring(self, ws: Worksheet) -> None:
        _write_header(ws, RECURRING_HEADERS, [10, 24, 20, 12, 14, 30, 14, 12, 8, 6, 10, 10])
        for r in self.recurring:
            ws.append([r.recurring_id, r.vendor, r.category, float(r.amount), r.payment_method, r.memo, r.every,
                       r.next_date, "Yes" if r.active else "No", r.day or None, r.when_due, r.account_id])
            _fmt_row(ws, ws.max_row, {4: FMT_MONEY, 8: FMT_DATE})

    def _write_categories(self, ws: Worksheet) -> None:
        _write_header(ws, ["Category"], [28])
        for c in self.categories:
            ws.append([c])

    def _write_summary(self, ws: Worksheet) -> None:
        _write_header(ws, ["EmployeeID", "Employee", "Hours YTD", "Gross YTD", "Net YTD"],
                      [12, 24] + [12] * 13)
        # Everyone active plus former team members who worked or were paid this year, so
        # year-end (1099) totals stay complete after someone leaves.
        worked = {e.employee_id for e in self.entries.values()} | {p.employee_id for p in self.payroll}
        people = sorted((e for e in self.employees.values() if e.active or e.employee_id in worked),
                        key=lambda e: (not e.active, e.last_name.lower(), e.first_name.lower()))
        for emp in people:
            r = ws.max_row + 1
            ws.append([
                emp.employee_id, emp.display_name + ("" if emp.active else " (former)"),
                f"=SUMIFS(TimeLog!I:I,TimeLog!B:B,A{r})",
                f'=SUMIFS(Payroll!K:K,Payroll!E:E,A{r},Payroll!S:S,"<>Yes")',
                f'=SUMIFS(Payroll!Q:Q,Payroll!E:E,A{r},Payroll!S:S,"<>Yes")',
            ])
            _fmt_row(ws, r, {3: FMT_HOURS, 4: FMT_MONEY, 5: FMT_MONEY})

        # Monthly hours block, two rows below the YTD block.
        y = self.company.year
        head = ws.max_row + 2
        bold = Font(bold=True)
        for col, label in enumerate(["EmployeeID", "Employee", *MONTHS, "Total"], start=1):
            ws.cell(row=head, column=col, value=label).font = bold
        for i, emp in enumerate(people, start=1):
            r = head + i
            ws.cell(row=r, column=1, value=emp.employee_id)
            ws.cell(row=r, column=2, value=emp.display_name + ("" if emp.active else " (former)"))
            for m in range(1, 13):
                ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
                cell = ws.cell(row=r, column=2 + m, value=(
                    f'=SUMIFS(TimeLog!I:I,TimeLog!B:B,$A{r},'
                    f'TimeLog!A:A,">="&DATE({y},{m},1),TimeLog!A:A,"<"&DATE({ny},{nm},1))'))
                cell.number_format = FMT_HOURS
            total = ws.cell(row=r, column=15, value=f"=SUM(C{r}:N{r})")
            total.number_format = FMT_HOURS

    # ------------------------------------------------------------ employees

    def next_employee_id(self) -> str:
        return next_id("E", self.employees, 3)

    def upsert_employee(self, emp: Employee) -> None:
        """Add or update an employee. An existing employee's stored pay_rate is always kept."""
        new = dataclasses.replace(emp)
        if emp.employee_id in self.employees:
            new.pay_rate = self.employees[emp.employee_id].pay_rate
        else:
            new.pay_rate = calc.money(emp.pay_rate)
        self.employees[emp.employee_id] = new
        self.dirty = True

    def set_pay_rate(self, employee_id: str, rate: Decimal) -> None:
        rate = calc.money(rate)
        if rate < 0:
            raise ValueError("Pay rate cannot be negative")
        self.employees[employee_id].pay_rate = rate  # KeyError for an unknown id
        self.dirty = True

    def has_pay_rate(self, employee_id: str) -> bool:
        emp = self.employees.get(employee_id)
        return emp is not None and emp.pay_rate > 0

    def employee_records(self, employee_id: str) -> dict[str, int]:
        """What is recorded for a person, by kind, e.g. {"time card days": 3}. Kinds with nothing are left out."""
        counts = {
            "time card days": sum(1 for (eid, _d) in self.entries if eid == employee_id),
            "checks": sum(1 for r in self.payroll if r.employee_id == employee_id),
            "cash advances": sum(1 for a in self.advances if a.employee_id == employee_id),
            "expenses": sum(1 for e in self.expenses if e.person_id == employee_id),
            "mileage trips": sum(1 for t in self.trips if t.person_id == employee_id),
            "money in / out entries": sum(1 for m in self.account_entries if m.person_id == employee_id),
            "repair orders": sum(1 for ro in self.repair_orders if any(eid == employee_id for eid, _h in ro.lines)),
        }
        return {k: n for k, n in counts.items() if n}

    def remove_employee(self, employee_id: str) -> None:
        """Delete a person added by mistake (e.g. a duplicate) along with their time card days. Anything with money
        (checks, advances, expenses, trips, money entries) or book hours on repair orders must not exist: those people are marked "no longer with
        the company" instead, so the books keep them."""
        money = {k: n for k, n in self.employee_records(employee_id).items() if k != "time card days"}
        if money:
            raise ValueError("has " + ", ".join(f"{n} {k}" for k, n in money.items()))
        self.entries = {k: e for k, e in self.entries.items() if k[0] != employee_id}
        del self.employees[employee_id]
        self.dirty = True

    def active_employees(self) -> list[Employee]:
        return sorted((e for e in self.employees.values() if e.active),
                      key=lambda e: (e.last_name.lower(), e.first_name.lower(), e.employee_id))

    # ------------------------------------------------------------ time

    def get_entry(self, employee_id: str, d: date) -> TimeEntry:
        """A copy of the stored entry, or a blank one."""
        entry = self.entries.get((employee_id, d))
        return dataclasses.replace(entry) if entry else TimeEntry(work_date=d, employee_id=employee_id)

    def set_entry(self, entry: TimeEntry) -> None:
        if entry.is_empty():
            if self.entries.pop(entry.key, None) is not None:
                self.dirty = True
            return
        self.entries[entry.key] = dataclasses.replace(entry)
        self.dirty = True

    def entries_for(self, employee_id: str | None, start: date, end: date) -> list[TimeEntry]:
        """Entries in [start, end] for one employee (or all when None), sorted by date then id."""
        found = [e for e in self.entries.values()
                 if start <= e.work_date <= end and (employee_id is None or e.employee_id == employee_id)]
        return sorted(found, key=lambda e: (e.work_date, e.employee_id))

    # ------------------------------------------------------------ payroll

    def record_payroll(self, records: list[PayrollRecord]) -> None:
        if not records:
            return
        self.payroll.extend(records)
        highest = max(r.check_number for r in records)
        self.company.next_check_number = max(self.company.next_check_number, highest + 1)
        self.dirty = True

    def void_check(self, check_number: int) -> None:
        for rec in self.payroll:
            if rec.check_number == check_number:
                rec.voided = True
                self.dirty = True
                return
        raise KeyError(f"No check number {check_number}")

    def records_for_period(self, start: date, end: date) -> list[PayrollRecord]:
        """Checks recorded for exactly this pay period (voided included), by check number."""
        return sorted((r for r in self.payroll if r.period_start == start and r.period_end == end),
                      key=lambda r: r.check_number)
