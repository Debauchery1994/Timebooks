"""Shared data models. See DESIGN.md for the workbook schema these map to."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, time
from decimal import ROUND_HALF_UP, Decimal

# The two money constants live here, at the bottom of the package, so every module (models too) can share
# them; calc re-exports them.
ZERO = Decimal("0")
CENT = Decimal("0.01")


def next_id(prefix: str, ids, width: int) -> str:
    """The next ID after the highest of `ids` that is `prefix` + digits ("S00007" -> "S00008"), zero-padded to
    `width` digits (more when the number outgrows it). Anything that isn't prefix + digits is ignored. Each area's
    next_*_id calls this (CODING_STANDARDS D1)."""
    pat = re.compile(re.escape(prefix) + r"(\d+)")
    nums = [int(m[1]) for i in ids if isinstance(i, str) and (m := pat.fullmatch(i))]
    return f"{prefix}{max(nums, default=0) + 1:0{width}d}"


@dataclass
class Company:
    company_name: str = "My Company"
    address1: str = ""
    address2: str = ""
    phone: str = ""
    bank_name: str = ""
    bank_address: str = ""
    routing_number: str = ""
    account_number: str = ""
    year: int = date.today().year
    next_check_number: int = 1001
    pay_period: str = "Weekly"  # Weekly | Biweekly | Semimonthly | Monthly
    week_start: str = "Monday"  # Monday | Sunday
    # Which period Pay & Checks pays by default: "none" = the current pay period; "one" = hold one pay period
    # back (pay the period that has ended, as businesses that keep a week in hand do).
    pay_hold_back: str = "none"
    default_lunch_minutes: int = 30
    # Team members are paid as independent contractors: no overtime premium and no withholding
    # by default. The settings stay so a business can turn them on.
    overtime_enabled: bool = False
    overtime_threshold_weekly: float = 40.0
    overtime_multiplier: float = 1.5
    federal_withholding_pct: float = 0.0
    state_withholding_pct: float = 0.0
    social_security_pct: float = 0.0
    medicare_pct: float = 0.0
    # Annual statements flag contractors paid at least this much (1099-NEC reporting threshold;
    # $2,000 for payments made in 2026 — confirm each year with a tax professional).
    form_1099_threshold: float = 2000.0
    # IRS standard mileage rate ($ per business mile) for the Mileage log; confirm each year with a tax professional.
    mileage_rate: float = 0.70
    # Estimated tax helper (1.9, esttax.py; Company Settings > Estimated tax), for the owner's household: filing
    # status (esttax.FILING_STATUSES), other taxable income for the year (a spouse's wages, interest, ...) and the
    # federal tax withheld from it, itemized deductions (0 = the standard deduction), credits, last year's total
    # federal tax (0 = not set) for the "safe harbor", and whether 110% of it applies (last year's AGI over $150,000).
    est_tax_filing_status: str = "Single"
    est_tax_other_income: float = 0.0
    est_tax_withholding: float = 0.0
    est_tax_deductions: float = 0.0
    est_tax_credits: float = 0.0
    est_tax_last_year: float = 0.0
    est_tax_110: bool = False
    # Time off: the hours a PTO / Holiday / Sick day fills in on the Time Card when that type is chosen (the day can
    # still be changed, e.g. 4 for a half day), and whether hourly people are paid for those hours at their regular
    # rate. Salaried pay never changes. A "Closed" day (business closed) is always 0 hours and unpaid for hourly.
    pto_hours: float = 8.0
    holiday_hours: float = 8.0
    sick_hours: float = 8.0
    pto_paid: bool = True
    holiday_paid: bool = True
    sick_paid: bool = True
    # Features the business uses (Company Settings > Features). Turning one off hides its tabs; nothing is deleted.
    use_timecards: bool = True   # Time Card and Year Log (hourly pay comes from these hours)
    use_payroll: bool = True     # Pay & Checks
    use_expenses: bool = False   # Expenses (money spent, with receipts)
    use_vendors: bool = False    # Vendors (vendor list, unknown vendors, vendor payments by check)
    checks_account_id: str = ""  # the account checks are written from (payroll and vendor payments)
    # Phone clock-in (Company Settings): the page's port and the secret part of its address (in the printed QR code).
    clock_enabled: bool = False
    clock_port: int = 8770
    clock_code: str = ""
    clock_sign_host: str = ""    # the PC's network address when the sign was printed (warns if it has changed)
    # Tabs the owner has put behind the PIN (Company Settings > Locked by PIN). Company Settings itself is always
    # locked, since these switches live there. There is one PIN for the whole app, set up when it was installed.
    lock_timecard: bool = False
    lock_employees: bool = True
    lock_yearlog: bool = False
    lock_payroll: bool = False
    lock_expenses: bool = False
    lock_vendors: bool = False
    lock_accounts: bool = False
    # Branding. The logo image itself is stored by storage.py on a hidden "Branding" sheet (TimecardBook.logo_png).
    brand_color: str = "#1F3A5F"
    logo_on_checks: bool = True   # voucher stubs; the check face too on blank stock only
    logo_on_reports: bool = True  # time cards, payroll register, annual statements
    check_stock: str = "preprinted"  # preprinted | blank (print company, bank and MICR too)
    # voucher (QuickBooks-style, the business's stock) | laser_3up | manual_3up (binder checks with a
    # left stub, single copy only) | handwrite
    check_layout: str = "voucher"
    # Sheet measurements for manual_3up, entered by the user (inches).
    manual_sheet_width: float = 11.0
    manual_sheet_height: float = 10.5
    manual_stub_width: float = 2.5
    micr_font_path: str = ""
    print_offset_x: float = 0.0  # inches
    print_offset_y: float = 0.0  # inches
    signature_line_text: str = "Authorized Signature"
    # Faded picture behind the check face, blank stock only (the picture is stored with the logo,
    # TimecardBook.check_background). How strongly it shows, in percent: low keeps the writing easy to read.
    check_background_fade: int = 18
    # Which copy of the workbook this is (1.5), written on every save so a PC copy and a USB copy can be compared:
    # the workbook's own id, the ids of its last saves (newest first), and where / when it was last saved.
    # PTO balances (1.6): how long after the hire date PTO starts. The hours are set per person
    # (Employee.pto_allowance_hours): not everyone gets PTO.
    pto_waiting_months: int = 12
    # The tax ID password's salt and a check value (taxid.py); the password itself is never stored.
    tin_salt: str = ""
    tin_check: str = ""
    # Repair orders (1.6). Sales tax: the rate (percent) and what it applies to; set with the tax professional.
    use_jobs: bool = False
    lock_jobs: bool = False
    sales_tax_rate: float = 0.0
    card_fee_percent: float = 3.0   # shown on "Save this sale?" as the card total; never recorded (1.7)
    tax_parts: bool = True
    tax_labor: bool = False
    # Sales (1.6): the customer receipts from the shop's billing software and the sales tax report (Sales tab).
    use_sales: bool = False
    lock_sales: bool = False
    lock_dashboard: bool = True   # revenue and profit (1.7): locked unless the owner unticks it
    # Equipment and assets (1.9): what the business owns, for depreciation and appraisals (Assets tab).
    use_assets: bool = False
    lock_assets: bool = False
    # Books closed through this date (ISO, "" = open): nothing dated on or before it can be changed (1.5).
    closed_through: str = ""
    # Home's snoozed to-do items (1.10): JSON {item key: {"until": ISO date, "fp": what it showed}}; see home.py.
    home_snoozes: str = ""
    workbook_id: str = ""
    save_ids: str = ""
    last_saved_on: str = ""
    last_saved_at: str = ""


@dataclass
class Employee:
    employee_id: str
    first_name: str
    last_name: str
    address1: str = ""
    address2: str = ""
    # Hourly | Salary | Owner (no payroll checks; expenses and mileage on their account) | Flat rate (1.6: paid only
    # for work done: book hours on repair orders x pay_rate; clock hours are tracked but not paid)
    pay_type: str = "Hourly"
    pay_rate: Decimal = ZERO  # stored in workbook only; never shown in the GUI
    active: bool = True
    notes: str = ""
    # Salary only: what pay_rate means. "Annual" = yearly salary (each check is a share of it);
    # "Per Period" = the amount of every check.
    salary_basis: str = "Annual"
    clock_pin: str = ""        # 4-digit phone clock-in PIN, stored hashed (timeclock.hash_clock_pin); "" = none
    w9_on_file: bool = False   # a signed W-9 is on file (kept on paper; no tax IDs stored here)
    w9_date: date | None = None
    advance_per_check: Decimal = ZERO   # taken off each paycheck until cash advances are paid back (1.5)
    hire_date: date | None = None               # PTO starts after the waiting period from this date (1.6)
    pto_allowance_hours: Decimal = ZERO  # PTO hours this person is given a year; 0 = they don't get PTO
    full_week_hours: Decimal = Decimal("36")   # hours worked that make a full week (Dashboard, 1.7)
    # Flat rate only: the negotiated hourly rate PTO is paid at (0 = PTO unpaid). Never shown, like pay_rate.
    pto_rate: Decimal = ZERO
    # W-9 details and contact (1.6). The tax ID itself is only ever stored encrypted (taxid.py): tin_enc, plus its
    # last 4 digits to tell people apart. Never shown in full without the tax ID password, never exported.
    legal_name: str = ""          # on the W-9, when it differs from the name above
    business_name: str = ""       # business / "doing business as" name on the W-9
    tax_class: str = ""           # federal tax classification on the W-9 (taxid.TAX_CLASSES)
    tin_type: str = ""            # SSN | EIN
    tin_last4: str = ""
    tin_enc: str = ""
    phone: str = ""
    email: str = ""
    emergency_contact: str = ""
    emergency_phone: str = ""

    @property
    def display_name(self) -> str:
        """'Last, First' for lists and the TimeLog Employee column."""
        return f"{self.last_name}, {self.first_name}".strip(", ")

    @property
    def full_name(self) -> str:
        """'First Last' for check payee lines."""
        return f"{self.first_name} {self.last_name}".strip()


@dataclass
class TimeEntry:
    work_date: date
    employee_id: str
    in1: time | None = None
    out1: time | None = None
    in2: time | None = None
    out2: time | None = None
    lunch_deduct_min: int = 0
    notes: str = ""
    # The day's hours typed directly (replaces the punches when set): salaried people's hours, or a time off day's
    # hours (filled from Company Settings when the type is chosen). PTO / Holiday / Sick hours are time off, not
    # hours worked; a Closed day (business closed) is 0 hours. An hourly person's worked hours are always punches.
    salary_hours: Decimal | None = None
    hours_type: str = "Worked"   # calc.HOURS_TYPES: Worked | PTO | Holiday | Sick | Closed | Unpaid leave |
    #                              No call no show (the last three are 0-hour days)
    # A third In/Out pair for extra breaks (1.3.2); last, so existing positional use keeps working.
    in3: time | None = None
    out3: time | None = None

    @property
    def key(self) -> tuple[str, date]:
        return (self.employee_id, self.work_date)

    def is_empty(self) -> bool:
        return not any((self.in1, self.out1, self.in2, self.out2, self.in3, self.out3, self.lunch_deduct_min,
                        self.notes)) \
            and self.salary_hours is None and (self.hours_type or "").strip().lower() in ("", "worked")


@dataclass
class PayrollRecord:
    check_number: int
    check_date: date
    period_start: date
    period_end: date
    employee_id: str
    employee_name: str
    regular_hours: Decimal = ZERO
    overtime_hours: Decimal = ZERO
    regular_pay: Decimal = ZERO
    overtime_pay: Decimal = ZERO
    gross_pay: Decimal = ZERO
    federal_tax: Decimal = ZERO
    state_tax: Decimal = ZERO
    social_security: Decimal = ZERO
    medicare: Decimal = ZERO
    other_deductions: Decimal = ZERO
    net_pay: Decimal = ZERO
    memo: str = ""
    voided: bool = False
    # Paid time off (PTO / Holiday / Sick) on this check: the hours and, for hourly people, the pay for them (part
    # of gross_pay). Salaried checks record the hours with no extra pay.
    leave_hours: Decimal = ZERO
    leave_pay: Decimal = ZERO
    # Cash advance paid back out of this check (1.5): comes off the check amount like an adjustment, but not off the
    # pay (gross), so the 1099 total is unchanged. Voiding the check puts it back on what the person owes.
    advance_repaid: Decimal = ZERO


@dataclass
class Advance:
    """A cash advance: money advanced to a person, interest free, paid back in full out of their checks (1.5).
    Not an expense of the business: it's owed back."""
    advance_id: str
    employee_id: str
    advance_date: date
    amount: Decimal = ZERO
    memo: str = ""
    carried_over: bool = False   # last year's unpaid balance, opening a new year's workbook (not advanced this year)


@dataclass
class RepairOrder:
    """One job for a customer (1.6), which is also the sale (customers pay at pickup) and where flat-rate
    mechanics' book hours come from. `lines` = [(employee_id, book hours)]."""
    ro_id: str
    ro_date: date
    ro_number: str = ""          # the shop's repair order / invoice number
    customer: str = ""
    vehicle: str = ""
    labor: Decimal = ZERO
    parts: Decimal = ZERO
    sales_tax: Decimal = ZERO
    paid_by: str = "Card"        # Cash | Card | Check | Other
    memo: str = ""
    lines: list = field(default_factory=list)
    tax_rate: Decimal = ZERO   # % for this sale (0 = no tax); new ones start at the Company Settings rate
    tax_parts: bool = True             # what this sale's tax is charged on
    tax_labor: bool = False

    @property
    def total(self) -> Decimal:
        return self.labor + self.parts + self.sales_tax


@dataclass
class Sale:
    """One customer receipt (1.6), typed in or (later) imported from the shop's billing software; it can also be a
    day's or month's total. These are the shop's sales and what the sales tax report adds up. See sales.py."""
    sale_id: str
    sale_date: date
    number: str = ""                   # the receipt / invoice number on the billing software's receipt
    customer: str = ""
    amount: Decimal = ZERO     # the sale before tax
    taxable: Decimal = ZERO    # the part of `amount` that was taxed
    sales_tax: Decimal = ZERO  # tax collected (owed to the state, not income)
    paid_by: str = "Card"              # Card | Cash | Check | Other
    memo: str = ""
    source: str = ""                   # "" = typed in; else the file it was imported from

    @property
    def total(self) -> Decimal:
        return self.amount + self.sales_tax


@dataclass
class Expense:
    """Money the business spent (cash basis: recorded when paid). See DESIGN.md "Expenses"."""
    expense_id: str
    expense_date: date
    vendor: str = ""
    category: str = ""
    amount: Decimal = ZERO     # total paid, tax included
    tax: Decimal = ZERO        # the tax part of `amount` (shown separately, not added)
    payment_method: str = "Card"       # Cash | Card | Check | Bank transfer | Other
    check_number: int | None = None    # when paid by check
    memo: str = ""
    receipt_file: str = ""             # relative to the workbook's folder, e.g. Receipts\2026\... .jpg
    status: str = "Approved"           # Approved | Draft (scanned, not reviewed yet)
    vendor_id: str = ""                # the Vendors list (1.4.0)
    created: str = ""                  # when it was entered, ISO date-time
    recurring_id: str = ""             # made from this recurring expense (1.3.0)
    person_id: str = ""                # on whose account (e.g. an owner's gas), "" = the business
    account_id: str = ""               # which bank account / card paid it (Accounts), "" = not said
    # Split across categories (1.5): [(category, amount)] adding up to `amount`; `category` is then "Split".
    splits: list = field(default_factory=list)
    ro_id: str = ""                    # a part / sublet bought for this repair order (job cost, 1.6)


@dataclass
class Vendor:
    """Someone the business buys from or pays (1.4)."""
    vendor_id: str
    name: str
    address1: str = ""
    address2: str = ""
    phone: str = ""
    email: str = ""
    default_category: str = ""
    is_1099: bool = False      # gets a 1099-NEC (services); W-9s are kept on paper, no tax IDs here
    w9_on_file: bool = False
    notes: str = ""
    active: bool = True
    # How they were paid last time (1.10): a new expense for them starts with it, as it does with the category
    last_method: str = ""      # expenses.PAYMENT_METHODS, "" = not known
    last_account_id: str = ""  # the account it was paid from, "" = not said

    @property
    def full_name(self) -> str:   # what the check printing calls the payee
        return self.name

    @property
    def display_name(self) -> str:
        return self.name


@dataclass
class Account:
    """A bank account, card or cash drawer money is paid from (1.4)."""
    account_id: str
    name: str
    kind: str = "Checking"     # Checking | Savings | Credit card | Cash | Other
    last4: str = ""            # the last 4 digits only, to tell accounts apart (never the full number)
    opening_balance: Decimal = ZERO   # on Jan 1 of the workbook's year (1.5: balances start from it)
    active: bool = True


@dataclass
class AccountEntry:
    """Money in or out of an account that isn't an expense or a check (1.5): deposits, owner contributions and
    draws, loans, transfers between accounts, interest. Owner and loan money is kept out of profit and loss.
    `amount` is positive and the kind says which way it goes (money.KINDS), except a carried item, which keeps the
    sign it had (+ in, - out)."""
    entry_id: str
    entry_date: date
    account_id: str
    kind: str
    amount: Decimal = ZERO
    memo: str = ""
    to_account_id: str = ""     # Transfer: the account the money went into
    person_id: str = ""         # Owner draw / contribution: which owner
    carried: bool = False       # last year's uncleared item, brought into a new year's workbook for reconciling
                                # (already in the opening balance, so it doesn't change the balance again)


@dataclass
class Reconciliation:
    """An account reconciled against a bank statement (1.5): everything ticked as cleared through the statement
    date added up to the statement's ending balance."""
    account_id: str
    statement_date: date
    statement_balance: Decimal = ZERO
    finished: str = ""          # when it was finished, ISO date-time


@dataclass
class VendorPayment:
    """A check written to a vendor (1.4). Shares the check-number sequence with payroll checks."""
    check_number: int
    check_date: date
    vendor_id: str
    payee: str                       # the vendor's name when the check was written
    amount: Decimal = ZERO
    memo: str = ""
    expense_ids: str = ""            # the expenses this check paid, comma separated
    account_id: str = ""
    voided: bool = False


@dataclass
class Trip:
    """One business trip in the Mileage log."""
    trip_id: str
    trip_date: date
    person_id: str = ""
    purpose: str = ""
    from_place: str = ""
    to_place: str = ""
    miles: Decimal = ZERO
    rate: Decimal = ZERO       # $ per mile when the trip was logged (the rate can change each year)
    notes: str = ""

    @property
    def amount(self) -> Decimal:
        return (self.miles * self.rate).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Recurring:
    """An expense that repeats (rent, phone, software). What happens when it comes due is `when_due` (1.10): recorded
    as an approved expense, added as a Draft to check, or only a reminder on Home. See expenses.due_drafts."""
    recurring_id: str
    vendor: str
    category: str = ""
    amount: Decimal = ZERO
    payment_method: str = "Card"
    memo: str = ""
    every: str = "Monthly"             # Weekly | Every 2 weeks | Monthly | Quarterly | Yearly
    next_date: date | None = None      # when it's next due
    active: bool = True
    day: int = 0                       # day of the month it's due (31 = last day of short months); 0 = next_date's
    when_due: str = "check"            # record | check | remind (1.10; "check" is how every one worked before)
    account_id: str = ""               # which bank account / card pays it (Accounts), "" = not said (1.10)


@dataclass
class Asset:
    """Equipment, a vehicle, tools or anything else the business owns and uses for more than a year (1.9): the
    purchase record a tax professional needs to depreciate it, and what it's worth for insurance or a sale. It
    carries into each new year's workbook until it's sold or gone. See assets.py."""
    asset_id: str
    name: str
    kind: str = "Machinery & equipment"   # assets.KINDS
    bought: date | None = None            # purchase date
    in_service: date | None = None        # first used in the business; None = the day it was bought
    cost: Decimal = ZERO                  # what it cost: price, tax, delivery and setup
    vendor: str = ""
    serial: str = ""                      # serial number or VIN
    location: str = ""
    business_pct: Decimal = Decimal("100")   # share of its use that's for the business
    depreciation: Decimal = ZERO          # depreciation taken on tax returns so far (from the tax professional)
    value: Decimal = ZERO                 # what it's worth now: an estimate or an appraisal (0 = not known)
    value_date: date | None = None
    expense_id: str = ""                  # the expense that paid for it (in the workbook for the year it was bought)
    receipt_file: str = ""                # relative to the workbook's folder, like an expense's receipt
    gone: date | None = None              # sold, traded in, scrapped, lost or stolen on this day
    gone_how: str = ""                    # assets.GONE_HOW
    sold_for: Decimal = ZERO              # money (or trade-in credit) received
    notes: str = ""


@dataclass
class YtdTotals:
    """Year-to-date totals for one employee, excluding voided checks."""
    gross_pay: Decimal = ZERO
    federal_tax: Decimal = ZERO
    state_tax: Decimal = ZERO
    social_security: Decimal = ZERO
    medicare: Decimal = ZERO
    other_deductions: Decimal = ZERO
    net_pay: Decimal = ZERO
    hours: Decimal = ZERO
    leave_hours: Decimal = ZERO   # paid time off on the checks (1.10); never part of hours


@dataclass
class HoursSummary:
    regular: Decimal = ZERO
    overtime: Decimal = ZERO
    by_week: list[tuple[date, Decimal]] = field(default_factory=list)  # (week start, total hours)
    # Time off hours the company pays hourly people for (Company Settings); never part of regular/overtime.
    paid_leave: Decimal = ZERO

    @property
    def total(self) -> Decimal:
        return self.regular + self.overtime
