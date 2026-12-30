# TimeBooks coding standards

How TimeBooks code is written, and where it goes. `DESIGN.md` says *what* the app does (workbook schema, business
rules, check layouts); this file says *how* the code is built. The pre-release reviewer
(`.claude/agents/timebooks-reviewer.md`) checks every change against both.

Each rule has a level:

- **MUST**: breaking it is a bug. The reviewer reports it as a finding.
- **SHOULD**: the normal way. A change that doesn't follow it says why (in a comment or the commit message).
- **DEBT**: known places where the code doesn't follow the standard yet (section 7). Don't add to them. Fix
  them when you're working in that code anyway.

Most rules came from a real bug. Those carry a tag such as *(1.3.0)*, and section 8 lists what happened.

---

## 1. Where code lives: the layers

The package is built in layers. A module may import from its own layer or the layers below it, **never above**.

| Layer | Modules | What belongs here | May import |
|---|---|---|---|
| 0. Foundations | `models`, `paths`, `branding`, `security`, `updates`, `receipt_inbox`, Windows bridges (`receipt_watch`, `receipt_printer`, `receipts_ocr`) | Dataclasses and the money constants `ZERO` / `CENT`; file locations; colors; OS calls wrapped in plain Python. No business rules. | stdlib, each other only when needed |
| 1. Core math | `calc` | Money (`money`, `fmt_money`; re-exports `ZERO` / `CENT`), time and hours, pay, amount in words | layer 0 |
| 2. Business rules | `advances`, `setup_menu`, `setup_check`, `diskspace`, `previous_version`, `problem_report`, `expenses`, `pto`, `repairs`, `sales`, `invoice_import`, `alldata_import`, `reports`, `dashboard`, `money`, `vendors`, `bank`, `scanning`, `timeclock`, `phone_upload`, `taxid`, `backup`, `copies`, `history`, `yearend`, `taxpack`, `esttax`, `assets`, `home`, `employment_letter` | One business area each: its rules, IDs, totals. Works on models and a `TimecardBook`. | layers 0–1, and other layer-2 modules |
| 3. Workbook | `storage` | Load and save the `.xlsx`. The only module that knows sheet and column names. | layers 0–2 |
| 4. Output | `checks` (the PDF engine), `statements`, `vendor_payments`, the `render_*` functions in layer-2 modules | PDFs and printed pages | layers 0–3 |
| 5. Window | `ui/common`, `ui/pin`, `ui/dialogs`, `ui/*_tab`, `ui/app` | tkinter only: show things, take input, call layers 0–4 to do the work | everything below |

Rules:

- **MUST** — no module outside `ui/` imports `tkinter` or anything from `ui/`. Business rules have to work in
  tests and scripts with no window.
- **MUST** — a layer-2 module imports `TimecardBook` only for type hints (`if TYPE_CHECKING:`). It receives the book
  as an argument; it never loads or saves a workbook itself.
- **MUST** — a layer-2 module's `render_*` function (layer 4 work) imports the PDF engine *inside the function*
  (`from . import checks as ck`), never at the top of the module, so the business rules load without it. Today
  `sales.render_tax_report` does this; the private helpers it uses are DEBT D3.
- **MUST** — sheet names, column headers and cell formats live in `storage.py` only.
- **SHOULD** — the window doesn't do the math. A total, balance, due date or "is this allowed" check that a tab
  works out goes in the layer-2 module for that area, where it can be tested. The tab calls it and shows the
  answer.
- **SHOULD** — one business area per module. A new feature with its own rules gets its own layer-2 module, its own
  `ui/<area>_tab.py` (or a dialog in the closest tab), and its own `tests/test_<area>.py`. The three share the
  area's name.
- **SHOULD** — the order inside a module: module docstring (what it's for and its rules), imports, constants,
  small pure functions, classes, then the `render_*` / I/O functions last.

### Where does a new helper go?

Put it in the **lowest layer that every caller can import**:

1. Used only in one module: a function in that module (leading `_` if nothing else uses it).
2. Used by several business modules: `calc.py` if it's money, hours or dates; otherwise the area module that owns it.
3. Used by several tabs: `ui/common.py` (widgets, parsing typed text, formatting for the screen, app-wide checks).
4. Used by several PDF makers: `checks.py` for now (see DEBT D3), as a **public** name.

---

## 2. Make it common, don't repeat it

- **MUST** — check the reuse list below before writing a helper. Don't write a second version of
  something that already exists.
- **MUST** — a name used from another module is public (no leading `_`). `ck._money(...)` called from `sales.py`
  means the helper is shared, so rename it and treat it as public (DEBT D3).
- **SHOULD** — the rule of three. The second copy of a few lines is a warning sign; the third copy must become one
  shared function, in the layer chosen by section 1. That covers repeated blocks of logic, and also repeated
  wording that must stay the same, such as a status message used by several tabs.
- **MUST** — constants have one home. `ZERO` and `CENT` are defined in `models` (the bottom layer, so `models`
  itself can use them) and re-exported by `calc`: use `from .calc import ZERO` or `calc.ZERO` (layer 0 modules:
  `from .models import ZERO`). Never write `Decimal("0")` / `Decimal("0.01")` or define another `ZERO`. Other shared constants sit
  beside the code that owns their meaning (`sales.PAID_BY`, `pin.PIN_UNLOCK_SECONDS`).
- **SHOULD** — repeated layout becomes data plus a loop, not copy-pasted blocks. Example: the label/entry rows in
  `SaleDialog.body` use one `row()` helper.
- Don't merge code that only *looks* alike. Two pieces of security code (e.g. the two phone servers) can stay
  separate when merging them would make either harder to check. Say so in a comment.

### Reuse list (use these; don't rewrite them)

| Need | Use |
|---|---|
| A new ID (`S00008`, `X0012`, ...) | `models.next_id(prefix, ids, width)` (each area's `next_*_id` calls it) |
| Anything (or None) to a Decimal | `calc.to_decimal(x)` |
| Zero, one cent, round to cents (ROUND_HALF_UP) | `calc.ZERO`, `calc.CENT`, `calc.money(x)` |
| Money as text (`$1,234.50`; `symbol=""` for checks) | `calc.fmt_money` (also as `ui.common.fmt_money`) |
| Typed money / date / hours to values | `ui.common.parse_money`, `ui.common.parse_date`, `calc.parse_hours`, `calc.parse_time` |
| Hours and pay periods as text | `ui.common.fmt_hours`, `ui.common.fmt_period`, `calc.format_time` |
| Pay periods | `calc.period_for`, `calc.periods_in_year`, `ui.common.period_index_for` |
| Amount in words on checks | `calc.amount_to_words` |
| Brand colors for PDFs | `branding.pdf_colors(company)`, `branding.ink_color` |
| PDF page, header, table style, logo | `checks._doc`, `_header_fn`, `_table_style`, `_logo`, `_canvasmaker`, `_prep_out` (DEBT D3: to become public) |
| A closed period (books closed) | `money.is_closed(book, d)`, `money.closed_message(book)` |
| An OK/Cancel dialog | subclass `ui.common.ModalDialog` (`body`, `apply`, optional `buttons`) |
| Lock a tab behind the PIN | mix in `ui.pin.PinLockable` and set `pin_key`, `pin_what`, `pin_purpose` |
| Run something that belongs to a lockable tab, from outside it (a menu) | `App.run_unlocked(tab, action, what)`: now if open, else after the PIN on that tab |
| Table look, scrolling, wrapping rows | `ui.common.style_tree` (also gives every table its sideways scrollbar, 1.8), `ScrollFrame`, `FlowFrame` |
| Pick a month / quarter / year for a report | `ui.dialogs.PeriodDialog(master, year, title, prompt)` |
| A chart | `ui.charts.ColumnChart` (periods x money, bars side by side / stacked) or `RowChart` (one bar per row); colours from `charts.series_colors()` (theme-aware); a table of the same numbers beside it |
| A form beside a tab's list | `ui.common.side_panel(tab, title)` (scrolls; keeps its room before the list) |
| A page that must never cut anything off | `ui.common.scroll_page(parent)` (fills the window, scrolls when it doesn't fit) |
| A row of buttons / filters | `ui.common.FlowFrame` with `.group()`s (wraps instead of cutting off; never `pack(side="right")` in a bar) |
| Tab names that fit | `ui.common.fit_tabs(notebook)` (App calls it on resize, text size and feature changes) |
| Open a made file; safe file names | `ui.common.open_file`, `ui.common.safe_filename` |
| Copy a receipt next to the workbook (never over another file) | `expenses.copy_receipt` (`expenses.file_receipt` for an expense, `assets.file_receipt` for an asset) |
| Is the app waiting on the user? | `ui.common.app_busy(root)` (see 4.4) |
| Per-PC settings | `App.settings` (`ui.common.Settings`); paths stored with `paths.store_path` / `resolve_path` |
| Folders (portable or installed) | `paths.settings_dir`, `paths.documents_dir`, `paths.default_workbook_dir`, `paths.downloads_dir`; any other Windows folder: `paths.windows_known_folder(FOLDERID)` |
| The text inside a PDF (not scanned) | `receipts_ocr.pdf_text_lines(path)` ([] when it has none: then OCR) |
| Print a PDF on a printer (no dialog) | `receipt_printer.print_pdf(path, printer)` (raises `PrintError` with a plain message) |
| Set up the TimeBooks printer as administrator (UAC) | `receipt_printer.run_setup_elevated(incoming, result, hwnd)`, off Tk's thread |
| A printer's port (is a printer there?) | `receipt_watch.printer_port(name)` ("" missing, None unknown) |
| Is a tab's feature on? Its name? The backup warning | `App.tab_shown(tab)`, `App.tab_label(tab)`, `App.backup_warning()` |
| Tell the user something happened | `App.status(msg)`; after a change `app.mark_dirty()` and `msg + app.save_hint()` |
| Is a list dropped down somewhere? | `ui.common.list_open(root)` (1.10) |
| A form in a dialog that may be taller than the screen | `ScrollFrame(f, fit_width=True)`, then `fit_screen()` once it's filled in (1.10) |
| A "Paid from" list | `ui.common.account_choices(book, keep_id)` (1.10) |
| Is a Windows message or file window open over this window? | `ui.common.window_disabled(w)` (1.10) |
| Add a new sale | `sales.add_sale(items, sale)` (never `append`: its ID may be taken by now, 1.10) |
| Start another TimeBooks program; a message with no window; wait for a program to close | `previous_version.own_env`, `say`, `wait_for_exit` (1.10) |
| Is a window of ours holding the grab? (never `grab_current()` alone: it raises with a list dropped down) | `ui.common.grab_open(root)` (1.10) |
| Free space before writing to the drive | `diskspace.check(path, portable)`, `diskspace.warning`, `diskspace.before_save` (1.10) |
| A Home reminder about this PC | `home.pc_notice(text, kind, state=…)` from `App.pc_notices()` (1.10) |
| What's set up on this PC; why the receipt pop-up can't work | `setup_check.rows(facts)`, `setup_check.popup_problem(facts)`, facts from `App.setup_facts()` (1.10) |
| Text that leaves the PC (a report, a link) | through `problem_report.Scrub` (`scrub_for(book, workbook)`), never raw (1.10) |
| Read an invoice PDF (text, else OCR); which PDF to fill from; keep it after | `invoice_import.read_any`, `invoice_import.choose`, `invoice_import.file_away` (1.10) |
| Keep / restore the program an update replaced | `previous_version.keep_previous`, `previous_version.restore` (1.10) |

When you add a shared helper, add it to this list in the same change.

---

## 3. Money and numbers

- **MUST** — money is `Decimal`, never `float`, from typing through saving. Round with `calc.money` (cents,
  ROUND_HALF_UP) and nothing else. Check amounts, the amount in words and totals must agree.
- **MUST** — screens and PDFs show money through `fmt_money`, so they round the same way as the math.
- **MUST** — reading a number from the workbook or from typed text never crashes and never invents money: text
  that isn't a number becomes 0 (workbook) or a clear "not a number" message (typing). That includes "NaN" and
  "Infinity" *(1.7)*.
- **SHOULD** — totals are added from the rounded line amounts that were printed, so a column always adds up to its
  total.

## 4. Rules by area

### 4.1 Workbook and data safety

- **MUST** — saves are atomic: write a temp file, then replace. Loading an older workbook loses nothing; saving
  keeps sheets, columns and rows it doesn't understand. An older copy never saves over a newer workbook (schema
  version).
- **MUST** — history is kept: former team members, written checks (only voided, never changed or deleted),
  advances, payments. Delete only what was entered by mistake, and say so in the message.
- **MUST** — IDs and check numbers are never reused. New IDs come from the area's `next_*_id`; check numbers from
  `Company.next_check_number`.
- **MUST** — nothing irreversible (moving a file, writing settings, recording a payment) happens before the last
  step that can still fail or be cancelled *(1.3.0)*.

### 4.2 Privacy and the PIN

- **MUST** — pay rates are never shown or printed (screens, checks, stubs, memos, logs, error messages). Bank and
  tax ID numbers stay masked.
- **MUST** — a locked tab shows nothing and can't be reached with the keyboard. Any new way into a locked area
  (a pop-up, a shortcut, a search, a report) either asks for the PIN or is *add-only and reveals nothing*. The
  receipt pop-up is the example: it can add a sale while Sales is locked, but it shows no customer list, and its
  checks and messages don't confirm what's there (no "receipt #N is already recorded") *(1.7)*.
- **MUST** — a list or hint in an unlocked area mustn't leak a locked area's data. Example: customer names
  from Repair Orders showing on an expense.

### 4.3 Dialogs and the window (tkinter)

- **MUST** — never read a widget after `show()` returns. The window is gone. Copy what the caller needs to
  plain attributes in `apply()` *(1.3.0)*.
- **MUST** — `apply()` checks everything and returns `False` with a message before setting `result`. It changes
  nothing outside the dialog; the caller saves the result.
- **MUST** — a window that holds the grab is always one the user can see and answer. If making it fails it's
  destroyed; a pop-up that can be hidden or minimized lets go of the grab meanwhile *(1.10)*.
- **MUST** — table columns get plain widths, never `scaled()`: `apply_tk_colors` scales them *(1.10)*.
- **SHOULD** — every dialog subclasses `ModalDialog`; custom button words go in `buttons()`.
- **MUST** — every field and button can be reached at the largest text size on a small laptop screen: a long
  form scrolls (`ScrollFrame`; beside a list, `side_panel`; a stacked page, `scroll_page`), a button bar wraps
  (`FlowFrame`). Widgets packed after one with `expand=True` are the first to vanish when space runs out. Check
  new screens at 200% text in a 1366x728 window *(1.7)*.
- **MUST** — Tk sizes from `cget("width")` / `cget("height")` may be screen distances ("10c"), not pixels:
  use `winfo_reqwidth()` / `winfo_width()` for numbers *(1.7)*.
- **SHOULD** — a tab's after-a-change steps (mark dirty, refresh, status with the save hint) go through one
  method. Today that's `_changed` in each tab (DEBT D2).

### 4.4 Background work, timers and pop-ups

- **MUST** — only Tk's own thread touches widgets. A background thread hands results over through a
  `queue.Queue` that an `after()` loop reads.
- **MUST** — an `after()` loop reschedules itself in `finally`, so one error doesn't stop it for the rest of the
  session. It logs the error and shows a status line *(1.7)*.
- **MUST** — a background thread that stops by itself says so through its error callback, not only in the log.
  The UI then shows it and stops polling *(1.7)*.
- **MUST** — stopping or replacing a worker also drops the work it already queued (a fresh queue), and a worker
  reports nothing after `stop()` *(1.7)*.
- **MUST** — anything that pops up uninvited (a reminder, the receipt pop-up) first checks
  `ui.common.app_busy(root)`. `grab_current()` alone misses Windows message boxes and Open/Save dialogs: Tk
  timers keep running under them and they take no grab *(1.7)*.
- **MUST** — no busy loops. Every wait has a timeout, and when a wait fails (not a timeout) the code falls back
  or stops. It doesn't retry at full speed *(1.7)*.

### 4.5 Windows and the portable app

- **MUST** — nothing is installed on the PC. The app runs from a flash drive. Windows features are reached
  through `ctypes` or packages bundled in the build. The one exception is the TimeBooks printer (1.8): it adds a
  printer and port that use Windows' own driver, only after the owner says yes and an administrator OKs it. Since
  1.10 that's done by a copy of TimeBooks itself (`--setup-printer`) through winspool, which refuses any path but an
  `incoming.pdf` in a folder that exists. Nothing else changes Windows. A new package goes in `requirements.txt` with an exact
  version and must be bundled by PyInstaller.
- **MUST** — every Windows API call has `argtypes` and `restype` set, and its return value is checked. A failed
  call means "unknown", never "empty" (an empty print queue is not the same as an unreadable one) *(1.7)*.
- **MUST** — nothing that needs an administrator runs through PowerShell or another script host. An unsigned program
  that starts hidden, elevated PowerShell is what virus scanners weigh most; use Windows' own functions through
  `ctypes`, run by TimeBooks itself (`receipt_printer.run_setup_elevated`), and check every path it's given *(1.10)*.
- **MUST** — a Windows-only feature checks `sys.platform == "win32"` (or the module's `available()`), and the
  rest of the app works without it.

### 4.6 Settings: per PC or per business

- **MUST** — choose where a setting lives:
  - **Per business**, in the workbook's `Company` sheet: anything about how the business works (features on/off,
    PIN locks, pay rules). It travels with the workbook.
  - **Per PC**, in `App.settings`: anything about this computer (printer names, window size, theme, recent
    files, backup folder).
- **MUST** — tests and check scripts never write the real settings file or open the owner's real workbooks.
  Use temp folders, and stub `Settings.save` or point `TIMEBOOKS_SETTINGS_DIR` and `APPDATA` at a temp
  folder.

### 4.7 Dates and the workbook year

- **MUST** — one workbook is one year. Anything dated (a sale, a check, an expense) checks that the date falls in
  `book.company.year`. Anything automatic that can't save (e.g. a receipt printed in January with last year's
  workbook open) tells the user plainly how to record it. It must never drop the item with only a status line
  *(1.7)*.
- **SHOULD** — use "today if it's in the workbook's year, else Dec 31" as the default date in a dialog.

### 4.8 Errors and logging

- **MUST** — no bare `except:`. `except Exception` only at a boundary (a thread, an `after()` loop, a call into
  Windows), with `log.exception(...)` and a message the user can act on.
- **SHOULD** — expected problems (a file in use, a printer gone) get a plain message saying what to do. They
  don't get a traceback.

### 4.9 Words the user sees

- **MUST** — public text (README, roadmap, release notes, any message in the app) never mentions the app's old name
  or that it was renamed.
- **SHOULD** — plain words for a small-business owner: "the receipt printer", "Save this sale?", "Skip". Messages
  say what happened and what to do next.

---

## 5. Style

- Python 3.15, `from __future__ import annotations` first in every module, lines up to **120** characters.
- Every module starts with a docstring: what it's for, the version it arrived in, and its rules as a short bullet
  list. Read it before changing the module, and update it when the rules change.
- Docstrings and comments explain *why* and the business rule, not what the next line does.
- Names: `snake_case` functions, `PascalCase` classes, `UPPER_CASE` constants; tabs are `ui/<area>_tab.py` with
  class `<Area>Tab`; dialogs end in `Dialog`; IDs are a letter plus zero-padded digits (`S00001`).
- Imports: stdlib, then third-party, then the package's own. Modules come in **one** grouped
  `from .. import (...)` statement per package level (`from .. import calc, money, sales`). Shared constants and
  the most-used helpers may be imported by name on their own line just above it (`from ..calc import ZERO`).
- Keep functions short enough to read in one screen; split by step, not by line count.
- Dead code, unused imports and commented-out code are removed, not left behind.

## 6. Tests and checks

- **MUST** — every layer-2 rule has a `unittest` test in `tests/test_<area>.py`, with temp workbooks only.
- **SHOULD** — while working, run only what the change touches: `.venv\Scripts\python tests\run.py` runs the test
  files that import a changed module or anything that uses it (a change to `models`, `calc`, `storage` or `paths`
  runs everything), and names changed code no test covers (most of `ui/`), which gets checked in the app instead.
  `tests\run.py sales reports` runs just those files.
- **MUST** — before a commit, run everything (`tests\run.py --all`, about 16 seconds); all tests pass. A full run
  prints no warnings: a test that leaves a file or connection open is fixed, not ignored.
- **MUST** — a bug fix comes with a test that fails without the fix, where the code can be tested without a window.
- **SHOULD** — code that talks to Windows is split so its logic (e.g. `JobTracker`) can be tested with plain lists,
  and the thin `ctypes` part is checked once against the real thing (e.g. a print job sent to "Microsoft Print to
  PDF").
- **MUST** — before a release, dialogs are driven the way a person uses them, through `ok()` / `cancel()` in a
  test script. A test-launched TimeBooks is stopped by its process ID, never by name (the owner's copy may be
  open).

## 7. Known debt (don't add to it)

| ID | Where | What | The fix |
|---|---|---|---|
| D1 | — | Paid off in 1.8: ten copies of `next_*_id` | (done: `models.next_id(prefix, ids, width)`; the area functions call it) |
| D2 | `ui/accounts_tab`, `ui/jobs_tab`, `ui/sales_tab` | The same `_changed(msg)` three times | A small tab base or mixin in `ui/common.py` |
| D3 | `checks.py` used by `sales`, `statements`, `vendor_payments`, `reports` (1.8), `employment_letter` (1.10) | Private PDF helpers (`_money`, `_date`, `_doc`, `_header_fn`, `_table_style`, `_logo`, ...) used from other modules | Move the shared ones to a public `pdf.py` (layer 4) |
| D4 | — | Paid off in 1.8: two "anything to Decimal" helpers | (done: `calc.to_decimal`) |
| D5 | — | Paid off in 1.7: `Decimal("0")` was written out in about 49 places | (done: `ZERO` / `CENT` in `models`) |
| D6 | `ui/common.is_salaried`, `pay_kind`, `salary_amount_text` | Pay rules living in the window layer | Move the rule to `calc`; keep only the wording in `ui/common` |
| D7 | — | Paid off in 1.8: `ui/common.documents_dir` wrapper | (done: call `paths.documents_dir`) |

## 8. Lessons learned

| When | What happened | Rule it gave |
|---|---|---|
| 1.3.0 | Every expense-form save failed: the caller read the dialog's widgets after `show()` | 4.3 never read widgets after `show()` |
| 1.3.0 | A receipt file could be moved before the save that could still be cancelled | 4.1 nothing irreversible before the last fallible step |
| 1.6 | With Repair Orders locked and Expenses not, the "tag to a repair order" list shows customer names (found in review, still open for the owner to decide) | 4.2 lists mustn't leak locked data |
| 1.6 | Repair order hours plus job profit gave away a flat-rate pay rate | 4.2 a lock covers anything a rate can be worked out from |
| 1.7 | The receipt pop-up could open under File > Open; `grab_current()` doesn't see Windows dialogs | 4.4 `app_busy` before any uninvited pop-up |
| 1.7 | A failed print-queue read looked like an empty queue, so old jobs popped up again | 4.5 a failed call means "unknown", not "empty" |
| 1.7 | A failed wait handle could spin a CPU core | 4.4 no busy loops; fall back on failure |
| 1.7 | One exception in a pop-up stopped every later pop-up | 4.4 `after()` loops reschedule in `finally` |
| 1.7 | A workbook cell typed as "Infinity" stopped a tab from drawing | 3 unreadable numbers load as 0 |
| 1.7 | At large text the Employees form's lower buttons were off the screen with no way to scroll | 4.3 every field reachable at 200% text; `side_panel` |
| 1.7 | At 200% text on a laptop screen: the Time Card grid, the Pay & Checks record buttons, Employees / Sales bar buttons and every tab name were cut off | 4.3 `scroll_page`, `FlowFrame` bars, `fit_tabs` |
| 1.7 | `int(canvas.cget("width"))` raised ValueError: the width was "10c" | 4.3 use `winfo_*` for sizes |
| 1.7 | The invoice PDF was deleted as soon as it filled the form, before Save could still be refused or skipped | 4.1 delete / move files only after the dialog has closed and its result is saved |
| 1.7 | A Sick day with clock times left on it would have paid them as sick hours | time off counts only the hours typed in (`calc.leave_hours`) |
| 1.7 | With Sales locked, the pop-up's "receipt #N is already recorded" question told whether a number was in the locked tab | 4.2 an add-only path's messages mustn't confirm or echo locked data |
| 1.8 | The TimeBooks printer's setup script quoted paths for PowerShell with only the plain `'`; a curly ’ (O’Neil) ended the string early, and that script runs as administrator | (1.8: every kind of quote doubled; replaced in 1.10, below) |
| 1.8 | After setting up the TimeBooks printer the pop-up could stay off (Sales locked, or the dialog cancelled), so its receipts printed but were never asked about | a setup that needs a setting on turns it on itself, not through a dialog on a lockable tab |
| 1.9 | Home (not lockable itself) kept showing money and names after the other tabs locked, until another tab was picked; with Vendors locked, its 1099 reminder still named vendors | 4.2 a tab that sums up lockable tabs is built again on every lock change (`App._locks_changed`), and a shared helper takes a flag per locked area, not one flag for several |
| 1.10 | Windows Defender removed TimeBooks 9 seconds after the TimeBooks printer was set up on the shop PC (Trojan:Win32/Bearfoos.A!ml): the setup ran hidden, elevated PowerShell | 4.5 nothing that needs an administrator goes through PowerShell; TimeBooks does it itself through winspool |
| 1.10 | TimeBooks froze at the shop (12/18): a list dropped down made every look for a receipt fail, 3 times a second; and a pop-up whose invoice couldn't be read stayed half-open, holding the grab | 4.3 a window holding the grab is always one the user can answer; 4.4 an `after()` loop waits longer after an error |
| 1.10 | The Repeating Expenses table was 4 times as wide at 200% text: its columns were scaled twice | 4.3 plain column widths |
| 1.10 | "Paid within 10 days" let one payment clear two weekly bills | a window around a due date is less than half the period |
| 1.10 | Clearing old receipts removed every file in a "Done" folder inside the owner's Downloads (found in review) | 4.1 delete only files the app put there, from a list it keeps; never everything in a folder the owner chose |
| 1.10 | The repeating form's filled-in "Day of the month" overrode the date the owner typed (found in review) | a field the app filled in never overrides one the owner typed |
| 1.10 | A sale added behind the minimized pop-up got the same ID, and the Sales tab stopped drawing (found in review) | an ID is settled when the record is added, not when its form opens |
| 1.10 | The problem report hid names from the workbook but not file names, and Setup's had no workbook to go by (found in review) | what leaves the PC hides by kind (any document's name), not only by a list of known names |
| 1.10 | A check printed 17.15 hours with a memo saying 13.95: Calculate kept its own first memo as if the owner had typed it | only what the owner typed is kept over a recalculation; what the app made is made again |
| 1.10 | Closing TimeBooks with the pop-up open filed the receipt as skipped (found in review) | a window that went away isn't an answer |
