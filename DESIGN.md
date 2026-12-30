# TimeBooks — design contract

Windows desktop app (Python 3.15 + tkinter/ttk) that tracks hours worked per employee for a
calendar year, stores everything in a GridCraft-compatible `.xlsx` workbook (the "client file"),
runs payroll and prints checks to PDF. Modeled on timecardcalculator.net (weekly card, in/out
punches, break deduction, daily/weekly totals, overtime).

Packaging: PyInstaller one-folder build, installed per-user to
`%LOCALAPPDATA%\Programs\TimeBooks` with Start Menu + Desktop shortcuts.

Dependencies (venv at `../.venv`): `openpyxl`, `reportlab`. Standard library otherwise.
Run from source: `..\.venv\Scripts\python -m timecard` (package dir `timecard/timecard/`).

## Hard requirements from the user
1. Track time worked by employee and log it for the given **year** (one workbook per business per year).
2. Each day has a **lunch deduct in minutes** next to it, for days a team member forgets to
   clock out for lunch. Hours for the day = punched time − deduct minutes.
3. **Pay rate is stored in the client file (workbook), never displayed on screen.** The GUI may
   *set* a rate through a masked dialog and may show "rate on file: yes/no", but never shows the value.
   Check amounts / net pay necessarily appear on the payroll screen and on checks.
4. Print **checks** for businesses (PDF, standard letter-size voucher check stock: check on top,
   two stubs below).
5. Data storage is an `.xlsx` that opens cleanly in **GridCraft** (`C:\Program Files\GridCraft\gridcraft.exe`,
   CLI `gridcraft-cli.exe info|cat|check|convert`).

## Package layout (`timecard/timecard/`)
| module | owner | purpose |
|---|---|---|
| `models.py` | lead (done) | dataclasses shared by everyone — DO NOT change signatures without telling the lead |
| `calc.py` | agent A | time parsing/formatting, daily/weekly hours, overtime, pay & withholding, amount-to-words, YTD |
| `storage.py` | agent A | load/save/create the workbook with openpyxl |
| `checks.py` | agent B | reportlab PDFs: checks, payroll register, printable time card |
| `app.py` + `__main__.py` | agent C | entry point (`app.py` re-exports `ui.app.main`) |
| `ui/` | | tkinter GUI, one module per tab: `common` (themes, settings, helpers, widgets), `pin` (PIN dialogs and lock overlay), `dialogs`, `update_dialogs`, `timecard_tab`, `employees_tab`, `yearlog_tab`, `payroll_tab`, `company_tab`, `app` (main window) |
| `tests/` | each agent | `unittest` tests, run with `.venv\Scripts\python -m unittest discover -s tests` from the repo root |

## Workbook schema (sheet names and column headers are exact; row 1 = headers)

### `Company` — two columns `Setting`, `Value`, one row per key
Keys (match `models.Company` field names exactly, snake_case):
`company_name, address1, address2, phone, bank_name, bank_address, routing_number, account_number,
year, next_check_number, pay_period, week_start, default_lunch_minutes, overtime_threshold_weekly,
overtime_multiplier, federal_withholding_pct, state_withholding_pct, social_security_pct,
medicare_pct, check_stock, micr_font_path, print_offset_x, print_offset_y, signature_line_text` (plus every later
`models.Company` field, e.g. `pay_hold_back`, the branding keys, the time off keys `pto_hours` … `sick_paid`, and
the Features keys `use_timecards`, `use_payroll`, the Locked by PIN keys `lock_timecard`, `lock_employees` (default on), `lock_yearlog`, `lock_payroll`).

Then two rows that aren't settings: `schema_version` (`storage.SCHEMA_VERSION`: 1 = 1.1.0–1.1.1, no marker;
2 = 1.1.2; 3 = 1.2.0) and `app_version` (the version that saved the file). Bump `SCHEMA_VERSION` whenever a sheet or
column is added. A workbook whose `schema_version` is higher than the app's opens with a warning and is **never
saved over** (no autosave; File > Save refuses; Save As to a separate copy works), so an older copy can't drop columns
it doesn't know. Copies older than 1.2.0 don't read the marker, so they still have to be updated by hand.

### `Employees`
`EmployeeID | FirstName | LastName | Address1 | Address2 | PayType | PayRate | Active | Notes | SalaryBasis`
- PayType: `Hourly` or `Salary`; hours are tracked either way.
- SalaryBasis (Salary only, blank for Hourly): `Annual` (default, and what a workbook without the column means):
  PayRate = yearly salary, each check = annual ÷ periods per year (52/26/24/12). `Per Period`: PayRate = the amount
  of every check. Changing PayType or SalaryBasis in the app clears the rate so it is re-entered in the new terms.
  Added last so existing column letters don't move.
- Active: `Yes`/`No`. PayRate cell number format `$#,##0.00`.

### `TimeLog` — one row per employee per day worked
`Date | EmployeeID | Employee | In1 | Out1 | In2 | Out2 | LunchDeductMin | Hours | Notes`
- Date: Excel date, format `yyyy-mm-dd` (weekday shown via format `ddd yyyy-mm-dd` is fine).
- In/Out: Excel time values (fraction of day), format `h:mm AM/PM`; blank if not punched.
- Out earlier than In = crosses midnight (add 24h).
- `Employee` is a display name ("Last, First") for people reading it in GridCraft; app ignores it on load.
- `Hours` is written as a **formula** so it stays live in GridCraft, e.g. row 2:
  `=MAX(0,ROUND((IF(AND(D2<>"",E2<>""),MOD(E2-D2,1),0)+IF(AND(F2<>"",G2<>""),MOD(G2-F2,1),0))*24-H2/60,2))`
  (`MAX(0, …)` keeps it in line with the never-negative rule; verified in GridCraft.)
  The app never relies on cached formula values; it recomputes in Python with `calc.day_hours`.
- Rows sorted by Date then EmployeeID on save.

### `Payroll` — one row per check
`CheckNumber | CheckDate | PeriodStart | PeriodEnd | EmployeeID | Employee | RegularHours |
OvertimeHours | RegularPay | OvertimePay | GrossPay | FederalTax | StateTax | SocialSecurity |
Medicare | OtherDeductions | NetPay | Memo | Voided | LeaveHours | LeavePay`
- Money columns format `$#,##0.00`; Voided `Yes`/`No`.
- `LeaveHours` / `LeavePay`: paid time off on the check (see Time off below); `GrossPay` includes `LeavePay`.
  Workbooks without the columns load them as 0.

### `Summary` — regenerated on every save, formulas only (for viewing in GridCraft)
Per active employee plus former (Active=No) employees with hours or checks this year, name suffixed " (former)": `EmployeeID | Employee | Hours YTD | Gross YTD | Net YTD` using
`SUMIFS` over TimeLog/Payroll (Payroll formulas exclude Voided="Yes"). Then a monthly hours
block: rows = employees, columns Jan..Dec, `SUMIFS(TimeLog!I:I, TimeLog!B:B, id, TimeLog!A:A, ">="&DATE(y,m,1), TimeLog!A:A, "<"&DATE(y,m+1,1))`.

Freeze header rows, bold headers, reasonable column widths on all sheets.

## Business rules
- Day hours = Σ(Out−In for complete pairs) − LunchDeductMin/60, never negative, rounded to 2 dp.
- Overtime: per **workweek** (starting `company.week_start`, "Monday" or "Sunday"); hours over
  `overtime_threshold_weekly` (default 40) are OT at `overtime_multiplier` (default 1.5).
  A pay period's reg/OT = sum over the workweeks that fall in the period (only days inside the period count;
  a workweek straddling the period boundary is computed using only the in-period days).
- Pay periods: `Weekly`, `Biweekly` (anchored to the first `week_start` day on or before Jan 1 of `year`),
  `Semimonthly` (1–15, 16–end), `Monthly`.
- Hourly gross = reg×rate + ot×rate×multiplier. Salary gross = calc.salary_per_period(annual rate), OT not paid.
- Withholding = flat percentages of gross from Company (fed/state default 0, SS 6.2, Medicare 1.45).
  This is a simple estimate — the UI must label it as such. OtherDeductions entered manually per check.
- Net = gross − all deductions, rounded to cents (use `Decimal`, ROUND_HALF_UP).
- Check numbers come from `company.next_check_number`, incremented when payroll is recorded.

## Checks
- `check_stock = "preprinted"` (default): stock already has bank/MICR/company printed; app prints only
  date, payee, numeric amount, amount in words, memo, address block, stubs.
- `check_stock = "blank"`: also prints company name/address, bank name, check number, signature line
  and a MICR line `⑈check⑈ ⑆routing⑆ account⑈` using the TTF at `micr_font_path` (E-13B font the user
  supplies). If no font is set, print the MICR line in a placeholder font and add a warning on the PDF
  margin: "MICR font not configured — not bank-processable".
- `print_offset_x/y` (inches) shift everything for printer alignment.
- Stubs show: employee, period, check #, date, hours (reg/OT), current and YTD gross, each deduction, net.
  **Stubs do not show the pay rate.**
- Amount in words: `"One Thousand Two Hundred Thirty-Four and 56/100"` followed by asterisks to fill the line.

## Module APIs (exact signatures — the GUI codes against these in parallel)

### `calc.py`
```python
def parse_time(text: str) -> time | None        # "8", "8:30", "830a", "5:15 pm", "17:15", "" -> None; ValueError on junk
def format_time(t: time | None) -> str          # "8:30 AM", "" for None
def pair_hours(t_in: time | None, t_out: time | None) -> Decimal   # 0 if either missing; crosses midnight
def day_hours(e: TimeEntry) -> Decimal          # rule above, 2 dp, >= 0
def week_start_for(d: date, week_start: str) -> date
def period_for(d: date, company: Company) -> tuple[date, date]     # pay period containing d
def periods_in_year(company: Company) -> list[tuple[date, date]]   # every pay period touching company.year
def summarize_hours(entries: list[TimeEntry], company: Company,
                    start: date, end: date) -> HoursSummary        # only entries within [start, end]
def compute_payroll(employee: Employee, hours: HoursSummary, company: Company, *,
                    check_number: int, check_date: date, period_start: date, period_end: date,
                    other_deductions: Decimal = Decimal("0"), memo: str = "") -> PayrollRecord
def amount_to_words(amount: Decimal) -> str     # "One Thousand Two Hundred Thirty-Four and 56/100"
def ytd_totals(records: list[PayrollRecord], employee_id: str, through: date,
               entries: list[TimeEntry] | None = None) -> YtdTotals   # excludes voided; hours from entries if given
def money(x) -> Decimal                          # quantize to cents, ROUND_HALF_UP
```

### `storage.py`
```python
class WorkbookError(Exception): ...

class TimecardBook:
    path: Path | None
    company: Company
    employees: dict[str, Employee]          # by employee_id
    entries: dict[tuple[str, date], TimeEntry]
    payroll: list[PayrollRecord]
    dirty: bool

    @classmethod
    def new(cls, company: Company) -> "TimecardBook"
    @classmethod
    def load(cls, path: str | Path) -> "TimecardBook"     # raises WorkbookError with a friendly message
    def save(self, path: str | Path | None = None) -> Path  # writes all sheets atomically (temp file + replace); clears dirty
                                                          # raises WorkbookError if file is locked (open elsewhere)
    # employees
    def next_employee_id(self) -> str                   # "E001", "E002", ...
    def upsert_employee(self, emp: Employee) -> None    # for an existing id, ALWAYS keeps the stored pay_rate
                                                        # (rates change only via set_pay_rate)
    def set_pay_rate(self, employee_id: str, rate: Decimal) -> None
    def has_pay_rate(self, employee_id: str) -> bool
    def active_employees(self) -> list[Employee]        # sorted by last, first
    # time
    def get_entry(self, employee_id: str, d: date) -> TimeEntry   # returns a blank entry if none
    def set_entry(self, entry: TimeEntry) -> None       # removes it if entry.is_empty()
    def entries_for(self, employee_id: str | None, start: date, end: date) -> list[TimeEntry]  # sorted
    # payroll
    def record_payroll(self, records: list[PayrollRecord]) -> None   # appends; sets next_check_number = max+1
    def void_check(self, check_number: int) -> None
    def records_for_period(self, start: date, end: date) -> list[PayrollRecord]
```

### `checks.py`
```python
def render_checks(records: list[PayrollRecord], book: TimecardBook, out_path: str | Path) -> Path
    # one letter page per check: check top third, employee stub, company stub. Uses book.company,
    # book.employees (address), calc.ytd_totals(book.payroll, ...). Skips voided records.
def render_register(records: list[PayrollRecord], book: TimecardBook, out_path: str | Path,
                    title: str = "Payroll Register") -> Path   # landscape table with totals
def render_timecard(employee: Employee, entries: list[TimeEntry], start: date, end: date,
                    book: TimecardBook, out_path: str | Path) -> Path  # printable card w/ signature lines, NO pay rate
def render_alignment_test(book: TimecardBook, out_path: str | Path) -> Path  # sample "VOID" check for printer alignment
```

## CHANGE 2026-10-23 — independent contractors, 3-per-sheet business checks (supersedes above)
- Team members are **independent contractors**. `Company.overtime_enabled` (default **False**) — when off,
  every hour is regular. All withholding percentages default to **0**; the payroll UI shows no tax columns.
  Check amount = hours × rate (or flat Salary/per-period amount) − OtherDeductions, where OtherDeductions
  is shown in the UI as **"Adjustment"** (positive = deduct, negative = add, e.g. reimbursement).
- Checks print on a **regular business checkbook: 3 checks per letter sheet, no stubs** (each check 3.5"
  tall at y = 0, 3.5", 7.0" from the top). No pay-stub/YTD summary. `render_checks(..., start_position=1)`
  where start_position 1–3 = which slot on the first sheet to print into, so partially used sheets aren't wasted.
- Memo line defaults to e.g. `"Contract labor 09/21–10/04/2026 · 80.00 hrs"` (never the rate).
- Summary sheet's Gross YTD column = total paid per contractor for the year (useful for 1099-NEC).
- **Former team members** (Active = No) are never deleted: their Employees row, TimeLog and Payroll history stay
  in the workbook and in the Summary sheet, but the app does not list them in pickers (Time Card, Pay & Checks,
  Year Log filter) or the Employees list unless "Show former team members" is ticked.

## CHANGE — check layouts (`Company.check_layout`)
The business currently uses Vistaprint-style **manual 3-to-a-page binder checks** (left tear-off stub, 7-ring
holes, single or carbonless duplicate). Those are made for handwriting; duplicates cannot go through a printer.
The app offers four layouts; `check_stock` (preprinted/blank) applies to the printed ones.
| key | page | content |
|---|---|---|
| `laser_3up` | US letter, 3 checks at y = 0, 3.5", 7.0" | check only; `start_position` 1–3 |
| `manual_3up` | custom `manual_sheet_width` × `manual_sheet_height`; 3 equal-height rows; left stub `manual_stub_width` wide | stub (check #, date, payee, amount, memo, hours) + check face to the right of the stub; `start_position` 1–3; single-copy sheets only |
| `voucher` (default — the business has QuickBooks voucher checks) | US letter, check top 3.5", two stubs below | stubs: payee, check #, date, period, hours, amount, adjustment, check amount, memo, year to date (1.10, below) — no tax lines |
| `handwrite` | US letter | "Checks to Write" list: check #, date, payee, amount, amount in words, memo, plus a signature/initial column — for writing a manual checkbook by hand |

## Annual statements export (`statements.py`) — Employees tab, behind the PIN
"Export Annual Statements…" writes `<Company> Annual Statements <year>.pdf` + `.xlsx` (everyone, or one person).
Cash basis: checks count in the year of their check date; voided checks excluded; former team members included
when they had hours or checks. PDF: summary page (hours, compensation, adjustments, total paid, checks,
"At/over threshold" vs `Company.form_1099_threshold`, default $2,000) + one statement page per payee (address,
totals, paid by month, every check). XLSX sheets: Summary, Payments, Monthly. Never includes pay rates; no TINs are
stored (collect W-9s).

## Portable mode (`paths.py`) and backups (`backup.py`)
- **Portable:** Setup.exe → "Portable copy on a USB or external drive" extracts the app to
  `<drive>\TimeBooks Portable\` with `portable.txt`. When that marker sits next to TimeBooks.exe, settings, PIN,
  log and the default workbook folder are `Data\Settings` and `Data\Workbooks` on the drive; nothing is written to
  the computer (no shortcuts/registry). Paths on the program's drive are stored as `portable:<relative>` so a new
  drive letter still works. Updating a portable copy replaces `_internal` + the exe only; `Data` is never touched.
- **Backups:** Employees tab → Backup… (behind the PIN). Folder = any synced folder; "Use Google Drive" detects
  Google Drive for desktop (`G:\My Drive`, `~\Google Drive\My Drive`, …). Copies go to
  `<folder>\TimeBooks Backups\<workbook>\<workbook> YYYY-MM-DD HHMMSS.xlsx`, newest N kept (default 30).
  Optional automatic backup after every save; a missing drive only shows a status-bar warning.
  Google sign-in/API was deliberately not used (needs an OAuth app + Google verification).

## Branding (`branding.py`)
- Company Settings → Branding: logo (any PNG/JPG/BMP/GIF, normalized to PNG ≤ 800×400, transparent border trimmed)
  stored **inside the workbook** on a hidden `Branding` sheet as base64 chunks of ≤ 30,000 chars
  (`TimecardBook.logo_png`), so it travels with backups/portable copies; GridCraft shows it as "Branding (Hidden)".
- `Company.brand_color` (#RRGGBB): app header in the Light theme (text via `text_on`), report headings/rules
  (`ink_color` falls back to near-black if the color is too light to read on paper). Never on the check face.
- `logo_on_checks`: voucher stubs; the check face only on blank stock (preprinted QuickBooks checks are untouched).
  `logo_on_reports`: time cards, register, Checks-to-Write list, annual statements.

## Updates (`updates.py`, installer `--update`)
- Help → **Check for Updates…**, plus "Check for updates at startup" (default on; frozen builds only, at most once a
  day, silent unless a newer version that wasn't skipped exists; errors only logged).
- Source of truth: `GET https://api.github.com/repos/Debauchery1994/Timebooks/releases/latest` (anonymous; the repo is
  public). Tag `vX.Y.Z` compared numerically with `__version__`; asset `TimeBooks-Setup.exe`.
- Dialog: version, release notes, View on GitHub, **Download and Install / Skip This Version / Later**.
- Download only from `https://github.com/<repo>/releases/download/…` (redirects to GitHub asset hosts only); size
  and GitHub's `sha256` asset digest are verified before running. Installed copies download to `%TEMP%\TimeBooks-Update`,
  portable copies to `Data\Updates` on the drive.
- The app asks to save, starts `Setup.exe --update <TimeBooks.exe> --wait-pid <pid>` and closes. The installer waits
  for that process, updates the same copy (portable in place, `Data` untouched; installed copy keeps whichever
  shortcuts exist), retries while files are locked, then restarts the app. Nothing about the user is sent.

## Default workbook folder and the workbook Setup creates
- Installed copies keep workbooks in **Documents\TimeBooks**, or the Documents\TimeCard Pro folder already there
  (`paths.default_workbook_dir`), created automatically;
  Documents is the real known folder from Windows (`SHGetKnownFolderPath`), so a OneDrive-redirected Documents is used.
  Portable copies keep `Data\Workbooks` on the drive. Every New/Save As/Open/export dialog starts there.
  Never inside the program folder: updates replace it and uninstall deletes it.
- Setup → "Timecard workbook": **Company name** (required) and a live preview of the path. After installing it creates
  `<Company> Timecards <year>.xlsx` (`paths.workbook_filename`) for the current year, never overwriting an existing file,
  and writes it to settings.json as `last_workbook` + top of Recent Files, so the app opens it on first launch.
  If settings already point at a workbook that exists, Setup shows it as kept and asks nothing.
  Silent installs: `--company "Name"`.

## Autosave, pay timing and the Company Settings lock
- **Autosave** (File → Save automatically, default on, `settings.json` `autosave`): every `mark_dirty` schedules a save
  2 s later. A locked file (open in GridCraft/Excel) only shows a status-bar error and retries every 30 s. Autosaves don't
  make backup copies; one is made when the workbook is closed or another is opened. With autosave on, closing saves
  instead of asking.
- Autosave never overwrites outside edits: the book remembers the file's (mtime, size) at load/save
  (`TimecardBook.changed_on_disk`). If it changed (GridCraft, Excel, another PC) autosave pauses with a status-bar
  message, and File → Save asks before replacing the file. Before the first autosave of each opened book a copy of the
  file as opened goes to the backup folder (or `TimeBooks Backups` next to the workbook), so autosave can be undone.
- Changing the pay period (Company Settings, or a New Year workbook carrying people over) clears salaries entered
  per pay period, after a warning, so they are re-entered for the new schedule.
- **Pay timing** (`Company.pay_hold_back`, Company Settings → Pay): `none` (default for new workbooks; workbooks from
  before the setting existed load as `one`, matching 1.1.1) = Pay & Checks opens on the pay period containing today; `one` = hold one pay period back and open on the period before it. Until the user picks a
  period, opening the tab re-applies this. Calculate names hourly people skipped for having no hours in the period when
  they have unpaid hours in another one.
- **Pay & Checks calculates by itself** when the tab is opened (or unlocked, when it is behind the PIN) and after
  checks are recorded: `calculate(quiet=True)` says everything in the note under the list, never in pop-ups, and keeps
  typed adjustments, advances and memos for the same period. The Calculate button still shows the pop-ups.
- **One check at a time**: Record & Print Selected records and prints only the people selected in the calculated
  list; Record Pay & Print Checks does everyone. Both take the next check numbers.
- **Already paid** (`AlreadyPaidDialog`): someone with a non-voided check for the period never gets a second one from
  these buttons. Don't Print leaves them out; Reprint prints the check they already have (same number, nothing
  recorded), in the same PDF as any new checks. A real second check means voiding the first.
- **Company Settings is behind the PIN** like Employees (bank routing/account numbers live there): same LockOverlay,
  the settings form is removed from the layout while locked, and it relocks with the other locked tabs (when the
  PIN's 20 minutes are up, or from File → Lock PIN-Protected Tabs Now). Both lock screens share one wrong-PIN count/lockout,
  a screen built before a PIN existed can't be used to replace it, and unsaved Company edits survive a relock.

## Year Log
- One row per **pay period × employee** (`calc.period_log` / `PeriodLog`): Pay period | Employee | Hours worked |
  Lunch (min, total deducted) | Notes, where Notes joins every day's note in the period as `Tue 10/20: …; Thu 10/22: …`.
  Expanding a row shows its days with the In/Out punches. Double-click opens the day (or the period's first day) on the
  Time Card.
- Filters: employee (current team members; former ones show under All) and month. With a month selected, a pay period
  that crosses the month edge only counts that month's days and is labelled "(partial)", so totals match the monthly
  summary. Column headings sort (click again to reverse).
- Export CSV: PeriodStart, PeriodEnd, Employee, HoursWorked, TimeOffHours, TimeOff, LunchDeductMin, Notes, EmployeeID,
  plus a total row.

## Salary hours and time off (Time Card)
- `TimeEntry.salary_hours` (Decimal, optional) and `TimeEntry.hours_type` (`Worked` default | `PTO` | `Holiday` | `Sick`
  | `Closed`), stored in two TimeLog columns at the end: `SalaryHours`, `HoursType` (blank for Worked). Workbooks without
  them load as punches only / Worked. A day with a type other than Worked is kept even with no hours.
- The Time Card shows the hours box and **Type** for everyone. Salaried people type their hours there (`8`, `7.5`,
  `7:30`; replaces the In/Out punches). For hourly people worked hours are always the punches; the box (headed "Time off
  hrs") is only open on a PTO / Holiday / Sick day.
- **Choosing a type:** PTO / Holiday fills the day's hours from Company Settings → Time off
  (`Company.pto_hours`, `holiday_hours`, default 8; editable for a part day). A Sick day starts with no hours (1.7,
  owner's decision: filling them in paid sick hours nobody meant to pay); type them in if they should count, and they
  are paid only when "Sick" is ticked. `Company.sick_hours` stays in the workbook but is no longer shown or used.
  Closed (business closed), Unpaid leave and No call no show (1.7) are always 0 hours (so salaried hours don't look like overwork); going back to Worked clears the time off hours. The hours
  are stored on the day, so changing the setting later doesn't change past days.
- **Pay:** hourly people are paid for PTO / Holiday / Sick hours at their regular rate when that type's switch is on
  (`Company.pto_paid`, `holiday_paid`, `sick_paid`, default on); otherwise the day is only noted. Paid time off never
  counts toward overtime (`HoursSummary.paid_leave`, `PayrollRecord.leave_hours` / `leave_pay`). Closed, Unpaid leave and
  No call no show days are unpaid for hourly people. Salaried pay is the salary whatever the days say, except Unpaid
  leave (1.7, owner's rule): each working day (Mon-Fri) of Unpaid leave takes its share off the period's salary
  (`calc.unpaid_salary_days`: salary x (working days - unpaid days) / working days; 4 of 5 unpaid in a weekly period
  pays 1/5, all of them pays nothing and Pay & Checks says so). Unpaid leave on a weekend changes nothing. No call no
  show is tracking only: it never changes pay.
- `calc.entry_hours` = all hours on the day (0 when Closed); `calc.day_hours` = hours **worked** (0 for PTO/Holiday/Sick/Closed), which is what
  pay, overtime, the Year Log, monthly summary, statements and memos count; `calc.leave_hours` = time off. The TimeLog
  `Hours` formula follows the same rule (verified in GridCraft). Time Card footer shows Time off; Year Log has a Time
  off column ("PTO 8.00, Sick 4.00"); the printed time card notes the time off. Salaried pay never depends on hours.

## Locked by PIN (Company Settings)
- One PIN for the whole app, set up by Setup (the lock screen can create it only if none exists, e.g. a silent install
  without `--pin`). File > Change PIN changes that one PIN.
- Company Settings > Locked by PIN has a box per tab (Time Card, Employees, Year Log, Pay & Checks), stored as
  `Company.lock_<tab>`; Employees is on by default (and for older workbooks). Company Settings is always locked, since
  the switches and bank numbers live there.
- `ui/pin.py: PinLockable` is the one lock every tab uses: locking takes the tab's widgets off the screen (so Tab can't
  reach them) and shows the PIN screen; unlocking puts them back. Tabs hook `on_pin_lock` / `on_pin_unlock`.
- **One PIN entry opens every locked tab for 20 minutes** (1.6.1; `pin.PIN_UNLOCK_SECONDS`, `App.start_pin_session`):
  it's the same PIN for all of them, so the tabs no longer lock when you leave them and there is no idle lock. They
  all lock again 20 minutes after the PIN was typed (not extended by use; the status bar warns a minute before),
  with File > Lock PIN-Protected Tabs Now, and when a workbook is opened. When the time runs out under an open
  dialog the lock waits for it to close. The lock can now come down mid-edit, so Employees sets unsaved typing in
  its form aside on a lock and puts it back on unlock (same workbook only), as Company Settings keeps its edits.
  Opening a workbook applies its settings (the open tab too); saving Company Settings applies them to the other tabs
  (a tab newly ticked there stays open until the 20 minutes are up).
  Wrong-PIN count and the 30-second lockout are shared by every lock screen.
- A tab that shows another tab's amounts locks with it (`pin_required`): Accounts also locks when Pay & Checks or
  Expenses is locked; Repair Orders also locks when Pay & Checks is (job profit takes off flat-rate pay, and with
  the book hours beside it a pay rate could be worked out).
- **PTO balances** (`pto.py`): the yearly hours are set per person (`Employee.pto_allowance_hours`, Employees tab,
  `PtoHours` column; 0 / blank = that person gets no PTO, and nothing about PTO is shown for them). The waiting
  period (`Company.pto_waiting_months`) counts from the hire date; the full hours count from the year it ends;
  nothing carries over.
- **Tax ID key**: the unlocked key (`App.tin_key`) is only reused when `taxid.key_fits` says it belongs to the open
  workbook's current password, and is dropped when another workbook opens or the Employees tab is left or locked.

## Features on/off (Company Settings)
- `Company.use_timecards` (Time Card and Year Log tabs) and `Company.use_payroll` (Pay & Checks), both on by default
  and for older workbooks. Off hides the tabs (`ttk.Notebook.hide`); nothing is deleted, and turning it back on shows
  them in the same place. `App.tab_specs` is the registry: (tab, label, feature switch or None).
- With time cards off, Pay & Checks pays salaried people every period (no hours, memo without hours) and notes that
  hourly people aren't paid there. Setup asks "What does your business need?" and sets both switches in the first
  workbook (`--no-timecards` / `--no-payroll` for a silent install).

## Renamed from TimeCard Pro (1.3.0)
- The app, installer, shortcuts, window and printouts say **TimeBooks**: `TimeBooks.exe`, `TimeBooks-Setup.exe`,
  `%LOCALAPPDATA%\Programs\TimeBooks`, settings in `%APPDATA%\TimeBooks`. The Python package stays `timecard`.
- No in-place upgrade from TimeCard Pro: 1.2.0 was only ever on the owner's PC, which uninstalls it and installs 1.3.0.
  What carries over (`timecard.paths`): `%APPDATA%\TimeCardPro` (PIN, recent files, last workbook) is copied to
  `%APPDATA%\TimeBooks` (temporary folder first, `pin.json` moved in last, existing files never replaced; an
  interrupted copy is finished next time) when the app first reads settings or Setup installs on this computer. Setup
  only reads the old folder until Install is clicked: choosing portable, cancelling or uninstalling copies nothing.
  The old folder is left alone. Folders the owner already has keep being used (`paths.kept_folder`): Documents\TimeCard
  Pro for workbooks, "TimeCard Pro Backups" in a backup folder, "TimeCard Pro Output" next to a workbook.

## Expenses (1.3.0)
- Company Settings > Features > Expenses (`Company.use_expenses`, off by default) shows the **Expenses** tab;
  Locked by PIN has an Expenses box (`lock_expenses`). Cash basis: an expense is recorded when it is paid.
- `Expenses` sheet: `ExpenseID | Date | Vendor | VendorID | Category | Amount | Tax | PaymentMethod | CheckNumber |
  Memo | ReceiptFile | Status | Created`. Amount is the total paid, tax included; Tax is the part of it that was tax.
  Status `Approved` or `Draft` (scanned, not reviewed; drafts are left out of totals). IDs `X0001`, ... `VendorID` is
  for the Vendors list (1.3.0). `Categories` sheet: the owner's list, seeded with the IRS Schedule C lines
  (`expenses.DEFAULT_CATEGORIES`); a category typed on an expense is added to it. Schema version 4.
- Receipts are never stored in the workbook: `expenses.file_receipt` copies the picture/PDF to
  `Receipts\<year>\<vendor>\<date> <vendor> <amount>.<ext>` next to the workbook ("Unknown vendor" until the
  vendor is known; correcting an expense's vendor, date or amount moves and renames its receipt to match) (never overwriting; " (2)" etc.), and the
  expense keeps that path relative to the workbook's folder. Deleting an expense keeps its receipt file. Backups also
  copy new receipt files to "<workbook> Receipts" in the backup folder (`backup.backup_receipts`).
- The tab: Month / Category / Vendor filters, sortable columns, Add / Edit (double-click) / View Receipt / Delete,
  a total row and totals by category for what is shown. Choosing a vendor suggests the category used for them last.

## Scanning receipts (1.3.0)
- Expenses > **Scan Receipt** menu: From the scanner (Windows' own WIA scan dialog via PowerShell, `scanning.
  acquire_from_scanner`; saves a PNG to %TEMP%\TimeBooks Scans), From a photo or PDF, Check Scanner Folder, Choose
  Scanner Folder. The scanner folder is a per-computer setting (`scanner_folder` in settings.json, with the files
  already brought in remembered by name/size/time in `scanner_seen`); it is checked when the Expenses tab opens.
- Reading: `receipts_ocr.read_receipt` (Windows.Media.Ocr in process through the PyWinRT packages, PowerShell fallback;
  PDFs page 1 via pypdfium2; see docs/ocr-findings.md), told the vendors already used. `scanning.expense_from_receipt`
  makes a **Draft**: vendor, date, total, tax, payment method, items in the memo, and the vendor's last category.
- Review screen (`ReceiptReviewDialog`): the receipt picture on the left, the fields on the right, "check this" next to
  every field the reader wasn't sure of (a vendor is only sure when it is a known one). OK approves; "Keep as draft"
  saves it for later. Scanner-folder receipts go straight in as drafts; double-clicking a draft opens the review.
  Nothing is approved without a person. Fully offline; no online AI reading.

## Recurring expenses (1.3.0)
- Rebuilt in 1.10 ("1.10: Repeating expenses, rebuilt" below); what follows is how it started.
- Choosing **Repeats** (Monthly / Quarterly / Yearly) on an expense makes a `Recurring` entry (sheet `Recurring`:
  `RecurringID | Vendor | Category | Amount | PaymentMethod | Memo | Every | NextDate | Active | Day`) due one period
  later on the same day of the month (`Day`; the 31st falls back to the last day of shorter months).
- When the workbook opens and when the Expenses tab opens, every due one becomes a **Draft** expense (with
  `Expenses.RecurringID`), catching up missed periods; a period that already has an expense from it is never added
  twice. Expenses > Recurring… stops/restarts one (restarting starts from today) or skips its next time. Schema 5.

## Mileage and owners (1.3.0)
- **Owner** pay type on Employees (`calc.is_owner`): a sole proprietor takes draws, so Pay & Checks never pays owners
  and annual (1099) statements leave them out; their time cards and history stay.
- Expenses > **Mileage…**: the `Mileage` sheet (`TripID | Date | PersonID | Person | Purpose | From | To | Miles | Rate |
  Amount | Notes`); each trip keeps the rate it was logged at (`Company.mileage_rate`, $0.70 default, Company Settings >
  Pay, "confirm each year"). Amount = miles × rate, cents ROUND_HALF_UP.
- An expense can be **on a person's account** (`Expenses.PersonID`, e.g. an owner's gas). The Mileage window shows each
  person's miles, mileage amount and expenses on account for the year (`expenses.account_totals`, drafts left out).

## Bank statements (1.3.0)
- Expenses > **Bank Statement…** takes a CSV, a PDF or a scan (`timecard/bank.py`, `ui/bank_dialog.py`). CSV: the
  date / description / amount (or debit / credit) columns are guessed from the headers, can be picked, and are
  remembered per header layout (`bank_columns` in settings.json). PDF: its own text when it has some, else every page
  read with the receipt reader; rows are lines that start with a date and end with an amount (and maybe a balance).
  Money in or out comes from the running balance when printed (balance rows like BEGINNING BALANCE only seed it),
  else from words like DEPOSIT. Month/day dates take the workbook's year.
- Matching: money out to an expense of the same amount within 3 days ("matched") or 10 days ("possible"), each expense
  used once; the rest is "not in expenses" and is ticked to become a Draft (vendor tidied from the description, the
  vendor's last category, memo "From bank statement: ..."). Money in is listed but kept for Sales (1.5.0). The rows
  can be saved as a CSV. Nothing changes until OK.

## Phone photos over Wi-Fi (1.3.0)
- Scan Receipt > **From my phone (Wi-Fi)…** (`timecard/phone_upload.py`): a small upload page served by TimeBooks on
  this PC's local-network address, a random port and a one-time code in the path (`http://<ip>:<port>/<code>/`),
  shown as a QR code (`qrcode` package) and as text. It answers only at that code, accepts pictures and PDFs only
  (safe, unique file names; 40 MB per send), and stops when the window closes. Each photo is filed with a Draft
  expense the same way as the scanner folder. Windows Firewall asks once (allow private networks); when blocked, a
  phone photo-sync folder used as the scanner folder is the fallback.
- Limits on the phone page (it is the only part of TimeBooks that listens on the network): one send at a time (memory
  stays bounded), 40 MB per send, 300 files per window, 30 s socket timeout, and after 30 wrong addresses the page
  stops (no guessing the code). The server header says only "TimeBooks". Plain HTTP on the local network: the window
  says to use it on business/home Wi-Fi only. Phone photos and scanner-dialog scans are deleted from
  %TEMP%\TimeBooks Scans once filed in Receipts (files in the owner's own scanner folder are never deleted).

## 1.3.2: third punch pair, phone clock-in, W-9, duplicates, text PDFs, small screens
- **Third In/Out pair**: `TimeEntry.in3 / out3` (last fields), TimeLog `In3 | Out3` appended (columns M/N, included in
  the Hours formula), schema 6. Time Card grid, printed time card, Year Log and Copy previous day use all three.
- **Phone clock-in** (`timecard/timeclock.py`, Company Settings > Pay > Phone clock-in; `Company.clock_enabled /
  clock_port / clock_code`): while the workbook is open, `http://<LAN ip>:<port>/<code>/` asks for a 4-digit clock PIN
  (`Employee.clock_pin`, PBKDF2-hashed, unique among active people; set on the Employees tab). The match's next empty
  In/Out for today is filled (an Out after midnight closes yesterday's open shift within 16 h); a double tap within a
  minute, an Out earlier than the last punch, a full day, or a day with time off / Closed / typed hours is refused
  with a message for the phone. Limits: guesses counted on arrival, 5 wrong per phone → 5-minute lockout, 40 wrong or
  30 wrong addresses → the page stops, at most 8 checks waiting, 15 s timeout, 200-byte requests; the UI thread
  answers punches through a queue. Time Card > Clock-in QR… shows / prints the code and can make a new one. Saving
  Company Settings keeps the running page unless its port or code changed.
- **W-9 on file**: `Employee.w9_on_file / w9_date` (Employees sheet `W9OnFile | W9Date`); no tax IDs stored.
- **Duplicate check**: `expenses.possible_duplicates` (same amount within 3 days, similar or missing vendor). The
  expense form asks before saving one; drafts are marked "⚠ duplicate?" in the list and on the review screen.
- **Text PDFs**: `receipts_ocr.read_receipt` reads a PDF's own text when it has some; scanned PDFs still use OCR.
- **Small screens**: Setup's content scrolls inside a window no taller than the screen; dialogs are kept on screen;
  the receipt picture on the review screen shrinks to fit.

## 1.4: Vendors, accounts, vendor payments
- **Vendors tab** (Company Settings > Features > Vendors; Locked by PIN > Vendors), three sections:
  - *Vendors*: `Vendors` sheet (`VendorID | Name | Address1 | Address2 | Phone | Email | DefaultCategory | Is1099 |
    W9OnFile | Notes | Active`). Adding or saving a vendor links expenses typed with that name (`Expense.vendor_id`);
    renaming one renames its expenses and moves their receipts.
  - *Unknown vendors*: expenses with no vendor, or a name not on the list (`vendors.unknown_vendor_expenses`); assigning
    a vendor (existing, or a new one typed) sets name, VendorID and the default category where blank, and moves each
    receipt into `Receipts\<year>\<vendor>` (`vendors.assign_vendor` → `expenses.refile_receipt`).
  - *Vendor checks* live on the **Pay & Checks** tab ("keep money with money"): its Vendor Checks page
    (`ui/vendor_checks_panel.py`, shown when Vendors is turned on, locked with the tab) uses
    `timecard/vendor_payments.py`, a separate feature. Pay Bills writes a check to the chosen
    vendor for the ticked bills (approved expenses paid by Check with no check number; the amount must equal them) or,
    with none ticked, for an amount (an expense is made for it, marked `*` in `ExpenseIDs`). `VendorPayments` sheet
    (`CheckNumber | CheckDate | VendorID | Payee | Amount | Memo | ExpenseIDs | AccountID | Voided`). Check numbers
    come from the one sequence shared with payroll (`next_check_number` skips any number already used). Void: the
    bills are unpaid again, an expense the check made is removed, the number is never reused. Printing borrows
    `checks.py` (check face, 3-up, binder, handwrite, offsets, logos, MICR) through a stand-in record with no hours;
    the voucher stub is its own and lists the bills paid. Check Register: payroll + vendor checks by number.
- **Accounts** (`Accounts` sheet: `AccountID | Name | Type | Last4 | OpeningBalance | Active`; only the last 4
  digits). Expenses say which account paid them (`Expenses.AccountID`, "Paid from" on the form; bank imports take the
  statement's account); `Company.checks_account_id` is the account checks are written from. The Accounts window shows
  money out per account this year (expenses not paid by check + checks; a bill paid by check counts once).
- **Vendor 1099 totals**: vendors marked "send a 1099", paid by check, cash or bank transfer in the year (card payments
  are reported by the card companies); a "Vendor 1099" sheet in the annual statements workbook.
- **Positive pay** (parked; no button yet): `vendors.write_positive_pay` writes a CSV of the checks issued or voided in
  a date range (`AccountNumber | CheckNumber | IssueDate | Amount | Payee | Void`); kept as the blueprint until the
  bank and its format are known. Schema 7.
- **History is never rewritten**: a written check keeps the payee, amount and date it was written for (renaming a
  vendor doesn't change it); the only change is voiding it, and its number is never reused.

## 1.7: Receipt pop-up and invoice PDFs
- **Receipt pop-up** (`receipt_watch.py`; Sales > Receipt Pop-up…, settings for this PC: on/off, the receipt
  printer, the invoice PDF folder, default Downloads): a job added to the receipt printer opens the Sale form as
  "Save this sale?" (Save / Skip, and Don't Ask Again: after a yes/no that names any receipts waiting, it turns
  the pop-up off on this PC and skips this receipt and the waiting ones; not shown when Sales is locked by the PIN,
  since turning it off is a Sales setting). Only that printer counts, so checks never bring it up. Jobs come from Windows' job
  notices (each job once; reading the queue every second when notices aren't available). It waits while the app is
  waiting on the user (`ui.common.app_busy`). With Sales locked it can still add the sale but shows nothing about the
  others and asks no "already recorded" question. With another year's workbook open it says which one to open.
- **Fill from the invoice PDF** (`invoice_import.py`): the billing software's invoice, saved as a PDF in the invoice
  folder in the last 10 minutes, fills the pop-up (each PDF once); New Sale and the pop-up also have "Fill from
  invoice PDF…". Read by label: invoice # (receipt #), Date, R/O, customer "Name (CODE)", vehicle line, VIN,
  Labor / Parts / Hazmat* / Supplies* / Taxes, Invoice Total, PAYMENTS method. Sale before tax = Invoice Total -
  Taxes; taxed part = whichever of the Company Settings rule, labor, parts, both or everything gives the printed tax
  at the Company Settings rate; paid by Cash / Check / Card (any card) / Other (anything else or a mix); date = the
  payment date, else the invoice date; vehicle, VIN and R/O go in the note; `Sale.source` = the PDF's file name.
  The form is always shown for a person to check; figures that don't add up to the total are pointed out.
  Once read, the PDF is deleted if it's in the invoice folder (owner's decision: no copies kept; the billing
  software can print the invoice again). A PDF picked from elsewhere is left alone.
- **The TimeBooks printer** (1.8; `receipt_printer.py`, `receipt_inbox.py`): a print job never says what's on the
  page, so to fill the pop-up without a saved PDF TimeBooks is the printer. "Receipts (TimeBooks)" = Windows' own
  Microsoft Print to PDF on a port that is a fixed file, `incoming.pdf` in the receipt inbox
  (`paths.receipt_inbox_dir`: the drive's Data\Invoices when portable, else %APPDATA%\TimeBooks\Invoices). Staff
  print the invoice to it; TimeBooks renames the file "waiting <stamp>.pdf" once Windows lets go of it, prints it
  on the receipt printer (pages as pictures at up to 300 dpi, shrunk to fit, never enlarged; job name "TimeBooks
  receipt", which the printer watch ignores), renames it "printed ...", then asks "Save this sale?" filled in from
  it and deletes it once answered. Pop-up off: printed and deleted. Another year's workbook open: renamed "kept ..."
  and the message says where it is. A receipt left over when TimeBooks closed carries on next time (a "waiting" one
  is printed, a "printed" one asked about). Setup needs an administrator's OK (UAC; how it's done: "1.10: TimeBooks
  printer setup without PowerShell" below), offered once
  per PC when a workbook with Sales opens (settings `timebooks_printer`: "" / "done" / "declined"), again when the
  printer is gone or saves to an old folder (new drive letter), and any time from Sales > Receipt Pop-up.
- **Check ALLDATA Export** (1.8; `alldata_import.py`, Sales tab button): reads ALLDATA's sales export (Sales.csv:
  Document, InvDate, CustName, Acct, Goods, Tax, Gross, PayStatus) and checks it against the Sales tab. A sale is in
  when its invoice number is there, or a sale with no number has the same date and total (each once). Only the
  workbook's year; rows whose Goods + Tax isn't Gross are listed, not offered. Each missed sale is asked about on its
  own ("This sale isn't in TimeBooks. Add it?" Yes / No / Cancel = stop). Added: Sale = Goods, tax = Tax, taxed
  part = Tax / the Company rate (capped at the sale), paid by Other, note "Added from the ALLDATA export" (+ "UNPAID
  in ALLDATA"), source "ALLDATA export <file>". Closed months aren't offered.
- **Credit card total**: "Save this sale?" shows, large at the top, "Credit card total: $X" = the customer's
  total + `Company.card_fee_percent` (Company Settings > "Card fee shown (%)", default 3; 0 = not shown), to the
  cent (`sales.card_total`), so nobody works it out and the customer isn't surprised. Display only: the fee isn't
  the shop's money, so it is never recorded; the sale keeps the invoice total.
- **Dashboard tab** (`dashboard.py`, `ui/dashboard_tab.py`, `ui/charts.py`; first tab, but the app still opens on
  the Time Card; Locked by PIN > Dashboard, on by default): Show Day / Week / Month / Year with < > and Today (one
  row above both pages). **Revenue**: tiles (revenue before tax, expenses, payroll, profit or loss, sales tax
  collected, sales), a column chart (Year: months, Month: days, Week: its days, Day: the 14 days up to it) with
  Revenue beside Expenses + Payroll stacked, hover figures, and the same numbers in a table. Revenue = sales before
  tax; expenses = approved, less "Sales tax" payments; payroll = gross on non-voided checks by check date (paychecks
  aren't expenses, so nothing counts twice). **Employees**: hours worked per person (chart) and days worked, hours,
  PTO / Holiday, Sick, Unpaid leave, No call no show, missed days (Sick + Unpaid + No call no show), full weeks and
  average hours a week. A **full week** = at least `Employee.full_week_hours` worked in a workweek (Employees tab >
  Full week; default 36; column FullWeekHours); counted over the finished workweeks that touch the range and have
  something on the person's time card. Charts drawn on a Tk canvas (nothing installed), in the theme's colours.
- Schema 10 (1.7): Employees FullWeekHours; HoursType Unpaid leave / No call no show; lock_dashboard,
  card_fee_percent.

## 1.8: Profit & loss report
- Dashboard > **Profit & Loss…** (`reports.py`; the period picker `ui.dialogs.PeriodDialog` is shared with the sales
  tax report): a PDF for a month, quarter or the year. Same rules as the Dashboard's money (`dashboard.money_between`),
  and a test holds them equal: income = sales before tax; expenses = approved expenses by category, largest first,
  without the "Sales tax" category (a split's tax part too); payroll = gross pay on checks written, by check date,
  voided left out; profit = income - expenses - payroll, cash basis. Sales tax collected is shown in the note, not
  counted; owner draws / contributions / loans / transfers aren't counted. A quarter or the year adds a by-month
  table. Saved to the output folder like the other reports.

## 1.9: Spending and sales reports
- Dashboard > Reports > **Spending…** and **Sales…**, with the same period picker as Profit & Loss: PDFs for a month,
  a quarter or the year, saved to the output folder. `reports.spent_parts` is the one rule for which expense parts
  count (approved, not the "Sales tax" category, blank category = "Other"), shared with the P&L; tests hold the
  spending total equal to the P&L's expenses and the sales total equal to its income.
- **Spending** (`reports.spending`): by category (amount, expenses, share), by vendor (the Vendors list's name when
  the expense is linked by id or its typed name matches; else the typed name with spaces tidied; "(no vendor)" when
  blank; with the category most of it went to and the last date paid) and, for a quarter or the year, by month. A
  split expense counts once in each of its categories and once for its vendor.
- **Sales** (`reports.sales_report`): before tax with the sales tax collected beside it, by month (quarter or year),
  by customer (same name in any capitals or spacing is one customer; "(no name)" when blank; last sale date) and by
  how they paid (Card, Cash, Check, Other, then anything else typed).
- Nothing new in the workbook.

## 1.9: Reports menu
- The Dashboard's reports are under one **Reports ▾** button: Profit & Loss…, Spending…, Sales…, then Estimated Tax,
  1099 Reference Sheet and Tax Pack…. All are behind the Dashboard's PIN lock; what shows a contractor's pay (the
  1099 sheet, the annual statements and contractors on the tax pack's 1099 list) also needs the Employees tab
  unlocked. The Estimated Tax PDF shows the household's income and tax from Company Settings, so it needs Company
  Settings unlocked (the PIN entered); the tax pack leaves it out until then. Vendor names, addresses and W-9 status
  on the 1099 sheet and tax pack go with the Dashboard's lock: they're what a tax professional needs, and the PIN's
  20 minutes opens every tab at once.

## 1.9: Estimated tax and the 1099 reference sheet
- Reports > **Estimated Tax** (`esttax.py`): a PDF of the workbook year's federal estimated tax by Form 1040-ES
  quarter, worked like the 1040-ES worksheet for the owner's household. Business profit = the P&L profit; until the
  year is over the whole year is projected from the profit so far (per day). Self-employment tax = 12.4% of 92.35%
  of the profit up to the Social Security wage base plus 2.9% of all of it (none under $400); Additional Medicare
  0.9% over $200,000 / $250,000 joint / $125,000 separate. AGI = profit - half the SE tax + other income. Taxable =
  AGI - the standard deduction for the filing status (or itemized deductions when larger) - the QBI deduction (20% of
  profit less half the SE tax, at most 20% of taxable income before it; phased out above the threshold over the
  phase-in range with no W-2 wages; from 2026 at least $400 when that income is $1,000+). Income tax = the year's rate
  schedule for the filing status, less credits. The figures by year (`esttax.BRACKETS`, `STANDARD_DEDUCTION`,
  `QBI_LIMITS`, `SS_WAGE_BASE`) are 2025 (Rev. Proc. 2024-40 as amended by Public Law 119-21) and 2026 (Rev. Proc.
  2025-32; SSA); a later year uses the latest and the report says so: **add each new year's figures** (released each
  October/November). To pay by each due date: a quarter of the smaller of 90% of this year's total tax and 100%
  (110% with **est_tax_110**) of **est_tax_last_year**, less withholding, cumulative, less what's paid; nothing when
  under $1,000 is owed after withholding. Due Apr 15, Jun 15, Sep 15 and Jan 15, moved past weekends, MLK Day and DC
  Emancipation Day. Not included: state tax, AMT, capital gains rates, NIIT, SE health insurance and retirement.
- Company Settings > **Estimated tax**: filing status (**est_tax_filing_status**), the household's other taxable
  income (**est_tax_other_income**) and federal tax withheld from it (**est_tax_withholding**), itemized deductions
  (**est_tax_deductions**, 0 = standard), credits (**est_tax_credits**), last year's total tax and the 110% box.
- Payments: Accounts > Money Out, kind **Estimated tax** (`money.ESTIMATED_TAX`; kept out of profit and loss like
  owner draws). The memo "2026 Q1" or "Q1 2026" says which quarter; otherwise the quarter whose due date comes next,
  and January counts for last year's Q4. The Accounts tab's owner line shows the year's total.
- Reports > **1099 Reference Sheet** (`taxpack.recipients_1099`, `render_1099_sheet`): contractors paid on payroll
  checks (compensation = gross pay; owners never) and vendors marked "send a 1099" (paid by check, cash or transfer),
  with address, W-9, whether a tax ID is on file (never the number), amount and the threshold; who still needs a
  W-9; due January 31 (next weekday). Also in the tax pack, with the Estimated Tax PDF.
- Schema 11 (1.9): the "Estimated tax" kind; the est_tax_* settings.

## 1.9: Tax pack
- Dashboard > Reports > **Tax Pack…** (`taxpack.py`): the workbook's year as a folder `<Company> Tax Pack <year>` in the output
  folder (made again = files replaced), then the folder opens:
  - **Tax Pack Summary <year>.pdf**: "Before handing this over" (unreviewed scanned expenses, books not closed through
    Dec 31, 1099 vendors at or over the threshold with no W-9, categories that went to line 27a); income and
    expenses on Schedule C lines; mileage; vendors who get a 1099; what's in the folder.
  - **Tax Pack <year>.xlsx**: Summary (line, category, amount), Expenses (every counted expense part with its line),
    Sales by month, 1099 list (contractors and vendors), Mileage.
  - Profit and Loss, Spending, (if there were sales) Sales, 1099 Reference Sheet and Estimated Tax PDFs for the year,
    and the Annual Statements PDF and Excel. While the Employees tab is locked the statements and the contractors on
    the 1099 list are left out (they show what each person was paid).
- Schedule C: line 1 = sales before tax. Each expense category goes on a line by its name (`taxpack.CATEGORY_LINES`:
  the default categories, matched ignoring case, spacing, punctuation and "&" vs "and"); any other category goes to
  line 27a "Other expenses" and is listed by name for the tax professional. Gross pay on payroll checks is shown on
  line 11 (Contract labor) beside the Contract labor category: TimeBooks pays contractors, no W-2 payroll. Totals equal
  the Profit & Loss (a test holds them). Mileage is listed (miles and the amount at the logged rates), not added in.
  Line numbers are from the 2025 form. No tax ID numbers are written. Nothing new in the workbook.

## 1.9: Equipment and assets
- **Assets tab** (`assets.py`, `ui/assets_tab.py`), shown with Company Settings > Features > Equipment & assets
  (`use_assets`, off by default) and lockable (`lock_assets`). For anything the business owns and uses for more than
  a year. Each asset: what it is, kind (`assets.KINDS`), bought, first used (blank = the day bought), cost (price,
  sales tax, delivery and setup), bought from, serial # / VIN, where it's kept, business use %, a receipt
  (`Receipts\Assets\<id> <name>.<ext>` next to the workbook, or the paying expense's receipt), depreciation taken so
  far on tax returns (from the tax professional), value now and its date (an estimate or appraisal; not used for
  taxes), notes, and once it's gone: the date, how (`assets.GONE_HOW`) and what it sold for (or the trade-in credit).
  Filter Owned / Sold or gone / All, and find by name, serial, kind, vendor, place or notes.
- **Add from an Expense…** fills a new asset in from the expense that paid for it (date, vendor, amount, receipt,
  memo as the name; `assets.from_expense`). It lists the expenses, so it needs the Expenses tab unlocked; it can't be
  done in a closed month (it changes the tax pack). One expense can pay for several assets (asked first).
- TimeBooks doesn't pick a depreciation method or work out a gain: Section 179, bonus depreciation or depreciation
  over several years, and the gain or loss on a sale, are the tax professional's. The list gives them the records.
- **Print List…**: `Equipment & Assets <year>.pdf`: owned at Dec 31 (today, while the year is going), bought or put
  in service this year (with the paying expense), and sold or gone this year.
- **Tax pack**: an expense that paid for an asset bought this year (`assets.purchase_expense_ids`) isn't on a
  Schedule C line: line 28 leaves it out and the summary shows it below as "Equipment and assets bought", so the
  lines + that amount = the P&L's expenses + pay, and the profit still equals the P&L's (a test holds them). The
  Excel Expenses sheet marks those rows `Asset`; an Assets sheet and the assets PDF are added while the Assets tab is
  unlocked. The P&L, Spending report and Dashboard still count the money spent (cash basis).
- **New year's workbook**: every asset not gone before Jan 1 carries over as it was (`assets.carry_over`); one gone
  during a year stays in that year's workbook. The expense link stays and points into the year it was bought.
- Change history records assets (name, bought, cost, depreciation taken, value, gone, sold for).
- Schema 12 (1.9): the `Assets` sheet:
  `AssetID | Name | Kind | Bought | InService | Cost | Vendor | Serial | Location | BusinessPct | Depreciation |
  Value | ValueDate | ExpenseID | ReceiptFile | Gone | GoneHow | SoldFor | Notes`. A row with no name is skipped; a
  blank or repeated AssetID gets a new one; a blank BusinessPct is 100 and any other is kept between 0 and 100.

## 2.0: Home tab
- The first tab (`home.py`, `ui/home_tab.py`); always shown, not locked itself, because it only shows what the
  unlocked tabs would: each item belongs to an area (the lock key of the tab that handles it) and `home.build` gets
  the open areas. Money (this month so far and last month: sales before tax in; expenses and pay on checks out;
  profit) is the Dashboard's; cash in the accounts is Accounts'. Backups and the year-end checklist carry no figures
  and always show. A feature that's off shows nothing. A note lists the tabs whose items are hidden. Home is built
  again whenever any tab locks or unlocks (the 20 minutes running out, Lock Now, the PIN entered, a workbook opened),
  not only when it's selected. The estimated tax to pay also needs Company Settings open (the household's figures),
  and the 1099 reminder names vendors only while the Vendors tab is open.
- To do, late first then by date ("Soon" = within 30 days); double-click or Open goes to the tab (or the Backup /
  Year-End Checklist window):
  - Waiting for review: Draft expenses (scanned, or added by a repeating expense).
  - Coming due: repeating expenses due within 30 days (late if past); bills marked "paid by check" with no check
    yet, per vendor (late once the oldest is over 30 days); the pay period before this one, when active people (not
    owners) with hours in it, or salaried people when time cards are off, have no check for it; estimated tax
    quarters still to pay that are due within 30 days or past due.
  - Reminders: the backup warning (as in the status bar); each active account not reconciled through last month's
    end (from the 10th; the month before until then; never past Dec 31); from December 1 the year-end checklist's
    steps left; from December 1 to the 1099 due date, how many are at or over the threshold and who has no W-9.
- Nothing in the workbook changes.

## 1.10: Settings menu in the top bar
- A **⚙ Settings ▾** button in the top bar, left of A−/A+, opens every setup step in one menu (`setup_menu.py` has
  its contents and rules; `App.run_setup_step` runs each with the method the tab's button or the File / Help menu
  already uses). Nothing moved: the tab buttons and the File / Help items stay.
- Groups (a submenu each): **Printers** (Set Up TimeBooks Printer… / …Again…, Receipt Pop-up…, Print Alignment
  Test), **Backups** (Back Up Now, Backup Settings…, Restore from Backup…), **Year** (New Year Workbook…, Year-End
  Checklist…), **Security** (Change PIN…, Change Security Question…, Lock PIN-Protected Tabs Now), **Phones**
  (Clock-in QR Code…, Phone Photos for Receipts…), then **Repeating Expenses…**, **This computer** (Save
  automatically ✓, Check for updates at startup ✓, Open TimeBooks when Windows starts ✓, Open Output Folder) and
  **Company Settings…** as plain items.
- A step whose feature is off is left out (Phones without the time clock or Expenses, the receipt steps without
  Sales, the alignment test without Pay & Checks); a group left empty isn't shown. The TimeBooks printer only on
  Windows; Open when Windows starts only in the installed or portable app. Without a workbook open, the steps that
  need one are greyed out and the feature steps aren't shown.
- A step that belongs to a tab behind the PIN (Receipt Pop-up: Sales; alignment test: Pay & Checks; Clock-in QR:
  Time Card; Phone Photos and Repeating Expenses: Expenses; Company Settings) goes through `App.run_unlocked`: if the
  tab is locked, TimeBooks switches to it so its own lock screen asks for the PIN (same tries and lockout), and the
  step runs once the PIN is entered there. Picking another tab instead, Lock Now or opening a workbook drops it.
  The other steps show and change nothing a lock protects.
- Set Up TimeBooks Printer from this menu is also the way back after "no" to the offer: it clears the "declined"
  answer first, and on success turns the receipt pop-up on (as the first-time setup does).
- Back Up Now saves first, so the backup has what's on the screen.
- At 200% text in a 1366x728 window, when the top bar has no room for the words, the button shows just ⚙; pointing at
  it or tabbing to it names it in the status bar.

## 1.10: Repeating expenses, rebuilt
- **Expenses > Repeating…** (also Settings > Repeating Expenses… and Vendors > Make This Repeat…) lists each one:
  paid to, category, amount, how it's paid (and from which account), how often, next due, when it comes due, and
  Stopped. Buttons: **Add…**, **Edit…** (or double-click), **Stop / Restart** (restarting starts from today, not every
  missed period), **Skip Next**, **Delete** (asks; expenses it added stay). Close keeps the changes.
- The form has the expense's own fields (paid to, category, amount, paid by, paid from, memo) plus **Repeats**
  (Weekly, Every 2 weeks, Monthly, Quarterly, Yearly), **Next due**, **Day of the month** (monthly / quarterly / yearly;
  31 = the last day of shorter months; `expenses.due_on_day`; the date typed is the date saved, and the day moves it only
  when the day itself was changed, `expenses.typed_due`) and **When it comes due**:
  - **Record it for me** (`record`, autopay or a fixed bill): on its date it's added as an approved expense, with the
    account it's paid from; the status bar says what was recorded (only how many while Expenses is locked).
  - **Add it for me to check** (`check`, a bill that changes): added as a Draft, as every repeat was before 1.10;
    Home says "check the amount".
  - **Remind me only** (`remind`, paid by check): nothing is added. Home lists it under Coming due (late once past)
    until an expense for that vendor is recorded, from 10 days before the due date until 10 days before the next one
    (3 days for a weekly one, 6 for every 2 weeks), so a late payment counts and none counts for two bills
    (`expenses.paid_near`). Then it moves to its next date. One paid later than that still shows: Skip Next.
- `expenses.due_drafts` is the one rule for what comes due and how it's added; Home's Coming due uses
  `expenses.coming_due`. Each period is added at most once, dated its own due date, also when catching up after the
  workbook wasn't opened for a while. Weekly ones step 7 or 14 days from the last due date; monthly ones keep their day.
- A Next due in the past that would add more than one expense at once asks first, with how many and the total.
- **Closed months**: nothing is ever added to a closed month. One due on or before `closed_through` is added on the
  first open day after it, with "(due MM/DD/YYYY; that month was closed)" in its memo. If the whole year is closed it
  isn't added (the owner closed the year as final).
- **One workbook, one year**: a new year's workbook made in December carries over bills still due in December. Those
  belong to the old workbook, so here they only move on to their first date in the new year (reminders still show).
- Editing changes the future only: expenses already added are never touched. A deleted one's ID is never reused
  (`next_recurring_id` also looks at the IDs past expenses carry).
- **Make this repeat**: Repeats on an expense's form (as before; added as "check"); Make This Repeat… on a vendor
  opens the form filled in from the vendor's last expense (category, amount, paid by, paid from), due on
  that day of the month from today on, or a month from today with the vendor's default category when there's none. It asks for the Expenses PIN when
  that tab is locked.
- Schema 13: the `Recurring` sheet gets `WhenDue | AccountID`. A blank or unknown WhenDue reads as `check`, so
  older workbooks behave as before; an older copy of TimeBooks won't save a schema-13 workbook.

## 1.10: TimeBooks printer setup without PowerShell
- TimeBooks starts a copy of itself with an administrator's OK (ShellExecuteEx "runas", as before):
  `TimeBooks.exe --setup-printer <…\incoming.pdf> <…\setup-result.txt>` (a portable copy runs its own exe; run from
  source it's `python -m timecard …` from the repository folder). That copy opens no window and does only this
  (`receipt_printer.setup_main`):
  - checks the two paths (`check_setup_paths`): an absolute path to a file named `incoming.pdf` in a folder that
    already exists, the answer file `setup-result.txt` beside it, and no quote, comma, `|`, tab or line break in
    either. Anything else is refused (exit 2) and nothing is changed;
  - removes an old "Receipts (TimeBooks)" printer (OpenPrinterW + DeletePrinter) and, if it saved to another
    `…\incoming.pdf` (another drive letter), that old port (XcvDataW "DeletePort" on `,XcvMonitor Local Port`;
    if Windows won't remove it, it's left and logged);
  - adds the port (XcvDataW "AddPort" with the full path; already there is fine) and the printer (AddPrinterW,
    PRINTER_INFO_2: driver "Microsoft Print To PDF", that port, print processor "winprint", datatype RAW);
  - writes "OK" or what went wrong to the answer file and exits 0 (set up) or 1 (failed).
- The window side is unchanged: the same exit code / None when the OK is cancelled, the answer file read for the
  message, then the printer's port checked (`timebooks_printer_state`) before it counts as set up.
- No PowerShell anywhere in the printer setup; the old setup script and its quoting helper are gone.


## 1.10: Setup checklist ("What's set up on this computer")
- Settings > This computer > **Setup Checklist…** (`setup_check.py` has the rules, `ui/setup_checklist.py` the
  window): one row each with ✓, ✗ or ? (Windows couldn't say) and a **Fix…** button for what isn't ✓:
  backups (the backup warning or the last backup's time), the TimeBooks printer (set up / missing / old folder;
  Windows and Sales only), the receipt pop-up (on and watching which printer, or what's wrong; Sales only), PIN set,
  security question set, phone clock-in (on and the address phones use; time clock only), opens when Windows starts
  (installed or portable app only), checks for updates, and company details (name, address, and bank details when
  Pay & Checks is on: only whether they're filled in, never the numbers).
- Fix… closes the checklist and runs the same Settings menu step (a tick box that's off is turned on). The checklist
  shows no money, pay or tax IDs, so it needs no PIN; a fix that does asks for it (run_unlocked).
- Shown once by itself on a new PC, after its first workbook is open (setting `setup_checklist_shown`).

## 1.10: Home's to-do items do the job, and can be snoozed
- Every Home item has a kind and a subject (`home.Item.kind`, `.ref`). Open (or double-click) goes straight to the
  work, through that tab's PIN lock:
  - "N expenses to review" → Expenses with Show = Drafts to review (new filter), oldest first, the first one open;
  - "Pay <vendor> by check" → Pay & Checks > Vendor Checks, Pay Bills for that vendor with all their unpaid bills
    ticked (untick any the check doesn't pay);
  - "Reconcile <account> through <date>" → that account's Reconcile window;
  - "Pay period … not paid yet" → Pay & Checks on that period, calculated;
  - a repeating expense → the Repeating list with it picked;
  - estimated tax → Accounts > Money In / Out with kind Estimated tax, memo "<year> Q<n>" and the estimate filled in;
  - backups → File > Backup; the year-end checklist → its window; this PC's notices → the fix (below).
- **Snooze…** hides the selected item for 1 day, 1 week, or until a date. Snoozes are kept in the workbook
  (Company `home_snoozes`, JSON keyed by the item's kind and subject, with what it showed: amount and date).
  Snoozes of items about this PC (backups, the drive, the pop-up; `home.PC_KINDS`) are kept in this PC's settings. An
  item comes back when its snooze ends or when it changes (a larger amount, a new due date, a drive gone from low to
  critical, another person over the 1099 threshold). The note under the list
  counts snoozed items, and the late ones among them, with **Show Snoozed** to bring them all back. Items from locked
  tabs still aren't built at all. A new Company key, not a column: folded into schema 13.

## 1.10: Home warns when the receipt pop-up isn't working
- While Sales is on and its tab unlocked, Home's Reminders say so (late) when the pop-up can't do its job
  (`setup_check.popup_problem`): the TimeBooks printer that was set up is gone or saves to an old folder, the
  receipt printer the pop-up watches is no longer on this PC, or watching its print queue stopped (the watcher's
  error, also logged). The words say what to do (Settings > Printers > …); Open shows the Setup Checklist. When
  Windows can't say whether a printer is there, nothing is shown.

## 1.10: Warn before the drive fills up
- `diskspace.py`. The workbook's drive (and the backup folder's, when it's another one) is checked when a workbook
  opens, before each save and every 10 minutes (`shutil.disk_usage`).
- **Low**: under 50 MB free or under 20 saves' worth (the workbook's size × 20), whichever is larger: a red line in
  the status bar ("The drive D: is almost full (1.8 MB free). Move TimeBooks Portable to a larger drive soon." for a
  portable copy; an installed copy names the workbook's folder) and a Reminder on Home.
- **Critical**: under 5 saves' worth. File > Save asks first; an automatic save says so in the status bar if it
  fails. Saves already go through a temporary file, so a full drive leaves the workbook as last saved (a test fakes
  "No space left" on the write).
- **Clear Old Copies…** (Settings > Backups, the status line, or Home's item): removes the copies TimeBooks kept in the
  "TimeBooks Backups" folder beside the workbook, keeping the newest 3, after asking. The backup folder is never
  touched; nothing is removed without a yes.

## 1.10: A vendor remembers how you pay them
- Saving an expense (not a draft) for a vendor on the list remembers on the vendor how it was paid and from which
  account (`Vendor.last_method`, `last_account_id`; `vendors.remember_payment`). Checks written on Pay & Checks >
  Vendor Checks don't change it.
- A new expense starts with them as soon as its vendor is typed or picked, along with the category (the vendor's
  default category, else the one used last time; `vendors.payment_defaults`). What's already been chosen on the form
  is left alone, and an account that's no longer there isn't offered.
- Vendors tab: **Usually paid by** and **Usually paid from**, shown and editable with the rest of the vendor.
- Schema 13 (folded into item 2's bump): the `Vendors` sheet gets `LastMethod | LastAccountID`.

## 1.10: Uninstalling while TimeBooks is open
- Before anything is removed, Setup looks for a TimeBooks.exe started from the install folder
  (`installer.running_from`, through Windows' process list). If one is open it says so ("TimeBooks is open. Save
  your work and close it, then click Retry. Nothing has been removed yet.") with Retry / Cancel. It never closes
  TimeBooks for the owner. A silent uninstall exits with code 1 and removes nothing.
- `uninstall()` says what happened: removed, handed off to the %TEMP% copy, or left. When the program folder (or part
  of it) is still there, Setup says so plainly with its path, whether it was the uninstaller itself or the %TEMP%
  copy that tried (a silent uninstall exits with code 2). Only then is "TimeBooks was removed" not said.
- The Previous version folder (below) is removed with the program.

## 1.10: Updates you can undo
- Before an update replaces anything, Setup (`--update … --from-version X.Y.Z`) copies the program it's about to
  replace (TimeBooks.exe and _internal; never data) to a **Previous version** folder: installed, next to the
  install folder (`%LOCALAPPDATA%\Programs\TimeBooks Previous version`); portable, inside TimeBooks Portable. Only one
  is kept; the next update replaces it. It's skipped when it would leave the drive with under 50 MB (the update
  still goes ahead; Go Back isn't offered). A copy that fails partway (the drive filled up) is removed, and the exe is
  copied last, so half a program is never offered.
- Before starting Setup, TimeBooks copies the open workbook through the normal backup (the backup folder, encrypted
  when backups are; else beside the workbook) as "<workbook> before update to X.Y.Z" (`backup.before_update`). One
  such copy per workbook; it isn't pruned with the dated copies, and File > Restore from Backup lists it. When the
  TimeBooks being replaced is too old to make it (no `--from-version`), Setup does (`copy_workbook_before_update`):
  1.9.0 can't save a workbook 1.10 has saved. Never a plain copy in an encrypted backup folder: then beside the workbook.
- Setup never replaces or removes a TimeBooks that's open from that folder (`running_from`, `ask_closed`). When
  Windows can't say what's running, it asks; a silent uninstall stops.
- **Help > Go Back to the Previous Version…** (also Settings > This computer): says which version it goes back to,
  that a workbook saved by the newer version can be opened by the older one but not saved, and where the "before
  update" copy of the workbook is (File > Open it there; an encrypted one through File > Restore from Backup: 1.9.0's Restore
  doesn't list it). On yes, a copy of the running program
  in %TEMP% (`TimeBooks.exe --go-back <program folder> --wait-pid N`) waits for TimeBooks to close, moves the
  current program aside, moves the previous one in (undone if anything fails), and starts TimeBooks again. It refuses
  any folder that isn't a TimeBooks program folder with a previous version. The older version doesn't offer the one just
  left at its next start (`skip_version`); Check for Updates still does. Leftover %TEMP% copies are removed at the
  next start.
- If TimeBooks.exe itself is gone (an antivirus program removed it, as on 12/6), TimeBooks can't help from inside:
  the release notes say to put it back with Help > Go Back from the previous version, or reinstall from the GitHub
  release. TimeBooks and Setup never add a Windows Defender exclusion; the owner adds one by hand if needed.
- After an update, a portable copy removes the installer it downloaded into Data\Updates (this version or older)
  once the new version is running (found 12/7: 57 MB left on a 124 MB drive).

## 1.10: Report a Problem (to Claude, or on GitHub)
- **Help > Report a Problem…** (also Settings > This computer; `problem_report.py`, `ui/report_dialog.py`). TimeBooks
  makes a new folder `Reports\<date> <time>` (portable: `Data\Reports`; installed: `%APPDATA%\TimeBooks\Reports`)
  with `report.md` (versions, text size, features on, the TimeBooks printer and receipt pop-up state, the setup
  checklist, workbook schema and size, free space; the report ID; what the person typed; the error, if one started
  it), `timebooks-log.txt` (the last 500 lines of app.log) and `update-log.txt` (the last 100 of update.log, which
  Setup now writes beside the settings). The dialog says what's in it in plain words, asks for one line about what
  went wrong, and offers **Report to Claude**, **Report on GitHub** and Cancel (Cancel removes the folder).
- **Report to Claude** opens `claude://cowork/new?q=…&folder=…&file=…` (only the report folder; file = report.md;
  q = the prompt asking for `Claude-report.md` in that folder and a Claude Doc "TimeBooks problem report – <date>").
  Claude asks the owner to allow the folder; nothing is sent until they press Enter. When the link can't be opened
  (no Claude app, `claude://` not registered), the prompt is copied, the folder opened, and the owner is told to
  open Claude, attach the folder and paste. Report on GitHub then comes first.
- **Report on GitHub** first says "GitHub issues are public. Anyone can read what you post.", then opens
  `github.com/Debauchery1994/Timebooks/issues/new` with title "Problem report: <their line>", their line and
  report.md (never the logs) in the body, label `problem-report`, under 6,000 characters (the report is cut, never
  their words), and the report folder beside it to drag timebooks-log.txt in after looking at it. They sign in and
  press Submit themselves. The issue template `.github/ISSUE_TEMPLATE/problem-report.md` has the same headings.
- **Never in any file or link** (`Scrub`, tested with a workbook full of them): pay rates or amounts, tax IDs, bank
  numbers, the clock-in code, the PIN or its hash, the security answer, names of employees, customers, vendors,
  accounts or the company; IP addresses. The Windows user folder becomes `%USERPROFILE%`, the workbook's folder
  `<workbook folder>`, its name `<workbook>.xlsx`. Any other document (.xlsx, .pdf, pictures…) becomes `<file>.pdf`
  and its folders `<folder>`: files get named after customers and shops. Only the names TimeBooks and the billing
  software make up (receipt stamps, WorkFile.pdf) stay. Setup's report reads the workbook for the names to hide. Dates, times, receipt stamps, versions and report IDs stay. The
  workbook's folder and the Data folder are never attached. TimeBooks signs in to nothing and holds no tokens.
- **Report ID**: date + 4 letters (`20261207-ABCD`), in the dialog and report.md, so a Claude Doc, an issue and the
  fix's commit can name the same report. The newest 10 report folders are kept; the rest are offered for removal.
- **When something breaks**: an error TimeBooks didn't expect (Tk's report_callback_exception, sys.excepthook, the
  receipt pop-up's loop) is logged and shows one red status line, "Something went wrong. Report to Claude… (click
  here)", once a session, opening the dialog with the error's type and TimeBooks file and line (never its values).
  No pop-up over the owner's work. A workbook problem the owner can act on still gets its message.
- **When TimeBooks itself is gone**: running TimeBooks-Setup.exe again finds an installed or portable copy whose
  TimeBooks.exe is missing (`installer.broken_copies`) and shows a box at the top: Repair (install below), Go Back to
  the Previous Version (when one is kept), Report to Claude / Report on GitHub (`installer.broken_report`, the same
  files with what Setup can see).
- **Release gate**: the timebooks-release skill reads open `problem-report` issues before a release; each is fixed
  or written down as left for later.

## 1.10: Receipt pop-up always shows
- On 12/7 (1.9.0) "Save this sale?" was created but never shown: a hidden window, and later receipts queued behind it.
  The pop-up is no longer tied to the main window (`ModalDialog(transient=False)`: a transient window is hidden with
  a minimized or hidden parent). When it opens: deiconify, lift, focus, and topmost for 1.5 seconds (then off) so it
  comes up over Edge. 0.8 seconds later, if Windows still has it hidden, it's shown again and that's logged.
- A receipt printed while one is open brings the open one to the front and shows "2 more receipts waiting" on it,
  rather than queueing silently. The cursor stays where someone is typing in it.
- A sale's ID is settled when it's saved (`sales.add_sale`): another sale can be added behind a minimized pop-up.
  A workbook with a repeated sale ID gives the later one a new ID when it's opened.
- Closing TimeBooks with the pop-up open isn't an answer: that receipt is asked about at the next start.
- Checked by hand on the shop PC (timebooks-ui-checker can't minimize Edge): open the pop-up with the main window
  minimized and with Edge in front; it must show both times.

## 1.10: Fill the sale from the invoice
- The TimeBooks printer's capture ("printed <stamp>.pdf", Edge > Microsoft Print to PDF) has no text: its letters
  are drawn as lines. So the pop-up never filled a sale (checked 12/7). `invoice_import.read_any`: a PDF with text is
  read exactly; one without is rendered and read with Windows OCR (`receipts_ocr.ocr_image`), and the form says to
  check the numbers.
- `invoice_import.choose`: a text PDF saved in the invoice folder in the last 10 minutes (Edge's Ctrl+S: WorkFile.pdf,
  WorkFile (1).pdf…) beats the capture; never an older one, never one that already filled a pop-up, never the
  printer's own files, and never a PDF that isn't an invoice (a bank statement just saved to Downloads).
- The form says which: "Filled from WorkFile.pdf", "Read from the printed receipt (check the numbers)" or "Couldn't
  read this invoice. Type it in."
- PDFs are kept, no longer deleted: once the form closes they're moved into `Done` (saved) or `Skipped` beside them
  (the capture loses its "printed " prefix). They're removed 90 days after they were filed, at startup, or sooner with
  Clear Old Copies when the drive is short of room. Only PDFs TimeBooks filed itself (listed in `TimeBooks filed.json`
  there) are ever removed: the invoice folder can be Downloads, with a Done folder of the owner's own. A PDF that
  couldn't be read as an invoice isn't moved. This replaces the 2026-12-04 "delete once read" rule.
- The invoice folder setting defaulted to Downloads; setting up the TimeBooks printer now sets it to the printer's
  own folder (Data\Invoices), so a Ctrl+S there is found. A folder the owner chose stays.

## 1.10: Log every receipt step
- Each step is logged with the file's name in quotes: captured "waiting <stamp>.pdf" (size), renamed, sent to the
  receipt printer (print job number, pages), pop-up shown, filled from (file; its text, OCR or nothing readable),
  saved as sale <SaleID> / skipped / closed without saving, moved to Done or Skipped. Failures with the reason:
  incoming.pdf still being written after 30 seconds (once), didn't print (with the printer), couldn't be renamed.
  On 12/7 "...: waiting <stamp>.pdf" was read as "stuck"; the quotes make the name a name.
- Item 6's Home warning uses the watcher's own error rather than reading the log back.

## 1.10: Smaller fixes found 12/7
- **KeyError 'popdown'**: `grab_current()` raises while a combobox's list is dropped down. `ui.common.grab_open`
  treats that as a grab; the PIN's 20-minute check, the startup update check and `app_busy` use it. The error
  report itself can no longer fail (it catches everything and falls back to the status line).
- **Installer left on the drive**: a portable copy removes `Data\Updates\TimeBooks-Setup-*.exe` for this version or
  older once the new version is running.
- **Autosave named the program**: `paths.app_dir()` resolved TimeBooks.exe itself, which Windows refuses while Defender
  is removing it ([Errno 22]); it now resolves only the folder, once, so saving never touches the exe.
- **Defender**: 1.10.0 should be submitted to Microsoft as a false positive before release (owner, by hand:
  https://www.microsoft.com/wdsi/filesubmission). Items 3 and 10 take away the PowerShell setup and add Go Back.

## 1.10: Freezing when a drop-down is open (12/18)
- The shop's window froze after a receipt printed while a list was dropped down (1.9.0). Every look for a receipt
  failed (KeyError 'popdown') and tried again 0.3 seconds later. `grab_open` (above) fixes that: the receipt waits, and
  the pop-up shows once the list closes.
- Nothing about the pop-up can hold the main window any more:
  - A window that fails while it's being made is destroyed (`ModalDialog`), never left behind hidden or holding the grab.
  - An invoice that can't be read, for any reason, still opens "Save this sale?" to be typed in. Before, the
    half-opened window stayed and kept the main window from taking clicks until TimeBooks was restarted.
  - Minimized or hidden, the pop-up lets the main window take clicks; shown again, it's modal again.
  - A second receipt doesn't raise the pop-up over its own open list.
  - After an error the receipt check waits 5 seconds (`RECEIPT_RETRY_MS`), not 0.3.
- Dialogs are never bigger than the screen: the buttons keep their room, tables scroll sideways, and "Save this sale?"
  scrolls. At 200% text on a 1366x768 screen its Save and Skip were below the bottom edge.
- `tests/test_receipt_popup_window.py` drives all of this in the real window (in its own process; it shows for a few
  seconds, and is skipped where there's no screen).

## 1.10: Year to date on the voucher stub (12/30)
- Under CHECK AMOUNT on both stubs (payee and company copy): **YEAR TO DATE <year>** with Total Hours (hours worked on
  the checks; left out when there are none, e.g. a salary with no hours kept), Total Time Off Hours (only when there
  are some) and Total Pay (gross, the 1099 total: before adjustments and advances paid back).
- `calc.ytd_through_check`: non-voided checks of that person with a check date in the same year, up to and including
  this one (by date, then number), so a reprint shows the same totals. Only checks in this workbook count. The other
  check layouts have no payment detail section, so they don't show it.
- Pay & Checks: a memo the owner didn't type is made again on every Calculate. It was kept from the first one, so a
  check could print 17.15 hours beside a memo saying 13.95. A typed memo stays (`memo_typed`).

## 1.10: Proof of employment letter (12/30)
- Employees > **Proof of Employment Letter…** (`employment_letter.py`, `EmploymentLetterDialog`): a one-page PDF on the
  business's letterhead (logo, address, phone) to print and sign. It opens in the PDF viewer from a temp folder
  (`letter_path`) and no copy goes to the output folder: printed, signed and handed over; nothing is kept, unlike the check PDFs. Save As in the viewer
  keeps one when it's needed. Letters over a day old are cleared from the temp folder.
- The owner says whether the person is an employee or an independent contractor, and the letter uses those words. It
  starts at contractor (TimeBooks pays contractors by default) unless a withholding percentage is set.
- Started comes from Hired and can be left blank (then the letter doesn't say). A former team member's letter needs a
  last day (starts as their last day worked) and is in the past tense. Owners get no letter.
- Total pay so far in the workbook's year (gross, non-voided checks, through the letter's date) is on it only when
  ticked. The pay rate never is. Nothing is saved in the workbook. Behind the Employees tab's PIN lock.
