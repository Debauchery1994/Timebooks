"""Report a problem (1.10): gather what's needed to work out what went wrong, with nothing private in it, and hand it
to the owner's own Claude (the Claude desktop app) or to a GitHub issue the owner files themselves.

On 12/5 the receipt pop-up was off and nothing said so; on 12/6 the cause had to be pieced together from Windows' logs.
Now one button (Help > Report a Problem…, Settings > This computer) collects it.

What's made, in a new folder Reports\\<date> <time> (portable: TimeBooks Portable\\Data\\Reports; installed:
%APPDATA%\\TimeBooks\\Reports):
  * report.md: TimeBooks and Windows versions, text size, which features are on, the TimeBooks printer and receipt
    pop-up state, the setup checklist, the workbook's schema version and size, free space on its drive, and the
    error that started it, if one did (its type and the TimeBooks file and line, never the values)
  * timebooks-log.txt: the last LOG_LINES lines of TimeBooks' log; update-log.txt: the last UPDATE_LINES of the
    update log

Rules:
  * Only the report folder is ever attached or opened, never the workbook's folder or the Data folder: the workbooks,
    settings, PIN and receipts stay out of reach.
  * Nothing private goes in any of the three files, nor in a link (`Scrub`): no pay rates or other amounts, tax IDs,
    bank numbers, the PIN or its hash, the security answer, or names of employees, customers or vendors. Log lines go
    through the same filter. The Windows user folder becomes %USERPROFILE%, the workbook's folder <workbook folder>,
    its file name (it carries the company's name) <workbook>.xlsx. A test builds a report from a workbook full of
    them and checks none is in any file.
  * TimeBooks never signs in to Claude, GitHub or anything else, and holds no tokens or passwords. The owner's own
    Claude does the work after they press Enter; on GitHub they press Submit themselves.
  * Every value in a link is URL-encoded. The Claude prompt stays well under the app's ~14,000 characters (the facts
    are in the files); a GitHub link stays under GITHUB_MAX characters by cutting the report, never the description.
  * GitHub issues are public: the dialog says so first, only the filtered report goes in the issue, and the log is
    attached by the person, who can look at it first.
  * Each report has an ID (date + 4 letters), in the dialog and in report.md, so a Claude Doc, a GitHub issue and the
    fix's commit can name the same report.
  * Old report folders: the newest KEEP are kept; the window offers to clear the rest.
"""
from __future__ import annotations

import os
import platform
import re
import secrets
import string
import traceback
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from . import __version__, paths

if TYPE_CHECKING:
    from .storage import TimecardBook

REPORT_MD, LOG_TXT, UPDATE_TXT = "report.md", "timebooks-log.txt", "update-log.txt"
CLAUDE_MD = "Claude-report.md"
LOG_LINES, UPDATE_LINES = 500, 100
KEEP = 10
CLAUDE_MAX = 14_000
GITHUB_MAX = 6_000
REPO = "Debauchery1994/Timebooks"
LABEL = "problem-report"
GITHUB_WARNING = "GitHub issues are public. Anyone can read what you post."
_AMOUNT = re.compile(r"(?<![\w.])-?\$?\s?\d{1,3}(?:,\d{3})*\.\d{2}(?![\d.])|\$\s?\d[\d,]*(?:\.\d+)?")
_LONG_NUMBER = re.compile(r"(?<!\d)\d[\d -]{4,}\d(?!\d)")   # bank, routing, tax ID, phone numbers: 6+ digits
_HEX = re.compile(r"\b[0-9a-fA-F]{16,}\b")                  # hashes, keys
_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# digits that say nothing private and help find the problem: dates, times, receipt stamps, report IDs, versions
_KEEP = re.compile(r"\d{4}-\d{2}-\d{2}|\d{8}-\d{6}(?:-\d+)?|\d{8}-[A-Z]{4}\b"
                   r"|(?<![\d.])\d{1,2}:\d{2}(?::\d{2}(?:,\d+)?)?(?!\d)"
                   r"|(?<![\d.])\d{1,2}\.\d{1,2}\.\d{1,6}(?![\d.])")
_PHONE = re.compile(r"\(?(?<!\d)\d{3}\)?[ .-]?\d{3}[ .-]\d{4}(?!\d)")
# Documents are named after people and businesses ("Richard Berry invoice.pdf", another shop's workbook), so a name
# is never kept, nor the folders it's in, unless it's one TimeBooks or the billing software makes up. An unquoted name
# can't be told from the words before it: those go too, back to the log level.
_DOC = re.compile(r"((?:[A-Za-z]:|%USERPROFILE%|\\\\)[\\/]*(?:[^\\/:*?\"<>|\r\n]+[\\/]+)*)?"
                  r"([^\\/:*?\"<>|\r\n]+)"
                  r"\.(xlsx|xlsm|xls|csv|tbk|pdf|docx?|jpe?g|png|gif|bmp|tiff?|webp|heic|zip)\b", re.I)
_OUR_DOC = re.compile(r"(?:^|.*[\s'])(?:(?:waiting|printed|kept) )?"
                      r"(?:\d{8}-\d{6}(?:-\d+)?|incoming|WorkFile|ReportViewer)"
                      r"(?: \(\d+\))?", re.I | re.S)
_LEVEL = re.compile(r".*\b(?:DEBUG|INFO|WARNING|ERROR|CRITICAL)\b:? ?", re.S)


@dataclass
class Scrub:
    """What must never leave the PC, gathered from the open workbook and this PC (see the module docstring)."""
    names: list[str] = field(default_factory=list)       # people, customers, vendors, the company
    secrets: list[str] = field(default_factory=list)     # bank numbers, tax IDs, codes: any exact text to drop
    paths: list[tuple[str, str]] = field(default_factory=list)   # (path, what it becomes), longest first

    def __call__(self, text: str) -> str:
        for raw, alias in sorted(self.paths, key=lambda p: -len(p[0])):
            if raw:
                text = re.sub(re.escape(raw).replace(r"\\", r"[\\/]+"), lambda _m, a=alias: a, text, flags=re.I)
        for s in sorted((s for s in self.secrets if s and len(s) >= 4), key=len, reverse=True):
            text = text.replace(s, "<private>")
        for n in sorted((n for n in self.names if n and len(n) >= 3), key=len, reverse=True):
            text = re.sub(r"(?<!\w)" + re.escape(n) + r"(?!\w)", "<name>", text, flags=re.I)
        text = _DOC.sub(_doc, text)
        out, last = [], 0
        for m in _KEEP.finditer(text):   # mask between the digits worth keeping, keep those as they are
            out.append(_mask(text[last:m.start()]))
            out.append(m.group(0))
            last = m.end()
        out.append(_mask(text[last:]))
        return "".join(out)


def _doc(m: re.Match) -> str:
    """A document's name (and its folders) hidden, its kind kept; see _DOC."""
    folder, name, ext = m.group(1) or "", m.group(2), m.group(3)
    if _OUR_DOC.fullmatch(name):
        return m.group(0) if not folder else f"<folder>\\{name}.{ext}"
    level = None if folder else _LEVEL.match(name)
    return f"{'<folder>' + chr(92) if folder else ''}{level.group(0) if level else ''}<file>.{ext}"


def _mask(text: str) -> str:
    text = _AMOUNT.sub("<amount>", text)
    text = _PHONE.sub("<number>", text)
    text = _HEX.sub("<hex>", text)
    text = _IP.sub("<address>", text)
    return _LONG_NUMBER.sub("<number>", text)


def scrub_for(book: "TimecardBook | None", workbook: str | Path | None = None,
              home: str | None = None) -> Scrub:
    """The Scrub for this PC and the open workbook."""
    s = Scrub()
    home = home if home is not None else os.environ.get("USERPROFILE") or str(Path.home())
    if workbook:
        wb = PureWindowsPath(str(workbook)) if "\\" in str(workbook) else Path(workbook)
        s.paths += [(str(wb), "<workbook folder>\\<workbook>.xlsx"), (str(wb.parent), "<workbook folder>"),
                    (wb.name, "<workbook>.xlsx"), (wb.stem, "<workbook>")]
    if home:
        s.paths.append((home, "%USERPROFILE%"))
        s.names.append(PureWindowsPath(home).name if "\\" in home else Path(home).name)   # the Windows user name
    s.paths = [(raw, alias) for raw, alias in s.paths if len(raw) >= 3]
    if book is not None:
        c = book.company
        s.names += [c.company_name, c.bank_name, c.address1, c.address2]
        s.secrets += [c.routing_number, c.account_number, c.clock_code, c.phone]
        for e in book.employees.values():
            s.names += [e.full_name, e.first_name, e.last_name, getattr(e, "legal_name", ""),
                        getattr(e, "business_name", ""), e.address1, e.address2]
            s.secrets += [getattr(e, "tin_last4", ""), e.clock_pin]
            s.secrets += [str(e.pay_rate), f"{e.pay_rate:.2f}"] if e.pay_rate else []
        for v in book.vendors.values():
            s.names += [v.name, v.address1, v.address2]
        s.names += sorted({x.customer for x in book.sales if x.customer})
        s.names += sorted({x.customer for x in book.repair_orders if x.customer})
        s.names += sorted({x.vendor for x in book.expenses if x.vendor})
        s.names += [a.name for a in book.accounts.values()]
        s.secrets += [a.last4 for a in book.accounts.values() if getattr(a, "last4", "")]
    s.names = [n.strip() for n in s.names if n and n.strip()]
    s.secrets = [str(x).strip() for x in s.secrets if x and str(x).strip()]
    return s


def report_id(now: datetime | None = None, letters: str | None = None) -> str:
    now = now or datetime.now()
    letters = letters or "".join(secrets.choice(string.ascii_uppercase) for _ in range(4))
    return f"{now:%Y%m%d}-{letters}"


def reports_root() -> Path:
    override = os.environ.get(paths.SETTINGS_ENV)
    if override:
        return Path(override) / "Reports"
    if paths.is_portable():
        return paths.portable_data_dir() / "Reports"
    return paths.installed_settings_dir(migrate=False) / "Reports"


def error_details(exc_type, tb) -> str:
    """An error's type and the TimeBooks file and line it came from, never its message or values (they can hold
    names or amounts): "KeyError in ui/app.py line 782"."""
    where = ""
    for frame in reversed(traceback.extract_tb(tb) if tb is not None else []):
        f = frame.filename.replace("\\", "/")
        if "/timecard/" in f:
            where = f" in {f.split('/timecard/', 1)[1]} line {frame.lineno}"
            break
    return f"{getattr(exc_type, '__name__', 'Error')}{where}"


def tail(path: str | Path, lines: int) -> list[str]:
    """The last `lines` lines of a text file ([] when it isn't there)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()[-lines:]
    except OSError:
        return []


def windows_version() -> str:
    try:
        return f"{platform.system()} {platform.release()} ({platform.version()})"
    except Exception:  # noqa: BLE001 - only for the report
        return "unknown"


def report_md(rid: str, facts: dict[str, str], checklist: list[tuple[str, str, str]], what: str = "",
              error: str = "") -> str:
    """report.md: the facts (label -> value), the setup checklist rows (mark, title, detail), what the person typed
    and the error that started it. Scrubbed by the caller."""
    out = [f"# TimeBooks problem report {rid}", ""]
    if what:
        out += ["## What happened", "", what, ""]
    if error:
        out += ["## Error", "", error, ""]
    out += ["## This PC", ""] + [f"- {k}: {v}" for k, v in facts.items()] + [""]
    if checklist:
        out += ["## Setup checklist", ""] + [f"- {mark} {title}: {detail}" for mark, title, detail in checklist]
    return "\n".join(out).rstrip() + "\n"


def write(folder: Path, report: str, log_lines: list[str], update_lines: list[str], scrub: Scrub) -> list[Path]:
    """Write the three files into `folder` (made here), each through `scrub`."""
    folder.mkdir(parents=True, exist_ok=False)
    files = [(REPORT_MD, report), (LOG_TXT, "\n".join(log_lines)), (UPDATE_TXT, "\n".join(update_lines))]
    out = []
    for name, text in files:
        p = folder / name
        p.write_text(scrub(text) + ("\n" if text and not text.endswith("\n") else ""), encoding="utf-8")
        out.append(p)
    return out


def new_folder(root: Path, now: datetime | None = None) -> Path:
    now = now or datetime.now()
    folder, n = root / f"{now:%Y-%m-%d %H%M%S}", 1
    while folder.exists():
        n += 1
        folder = root / f"{now:%Y-%m-%d %H%M%S} ({n})"
    return folder


def prompt(when: datetime | None = None) -> str:
    when = when or datetime.now()
    return ("TimeBooks had a problem on this PC. Read report.md and the two logs in this folder, work out what went "
            f"wrong and what to try, and write it up as {CLAUDE_MD} in this same folder. Also make a Claude Doc "
            f"called 'TimeBooks problem report – {when:%Y-%m-%d}' with the same write-up.")


def claude_link(folder: Path, text: str) -> str:
    """The Claude desktop app's link that opens a new session with the prompt typed in and only the report folder
    attached (the owner allows the folder and presses Enter; nothing is sent before that)."""
    q = urllib.parse.urlencode({"q": text, "folder": str(folder), "file": str(folder / REPORT_MD)},
                                quote_via=urllib.parse.quote)
    link = f"claude://cowork/new?{q}"
    if len(link) > CLAUDE_MAX:
        raise ValueError("The link is too long for the Claude app.")
    return link


def github_link(summary: str, what: str, report: str, scrub: Scrub) -> str:
    """The repo's new-issue page with the title and text filled in. The facts only (never the logs); the report is
    cut, never the description, to keep the link under GITHUB_MAX."""
    title = scrub(f"Problem report: {summary.strip() or 'something went wrong'}")[:120]
    head = scrub(what.strip() or summary.strip()) + "\n\n"
    foot = ("\n\nPlease drag timebooks-log.txt from the report folder (it opened beside this page) onto this box, "
            "after looking it over.")

    def build(body_report: str) -> str:
        body = head + body_report + foot
        q = urllib.parse.urlencode({"title": title, "body": body, "labels": LABEL}, quote_via=urllib.parse.quote)
        return f"https://github.com/{REPO}/issues/new?{q}"

    rep = scrub(report)
    link = build(rep)
    while len(link) > GITHUB_MAX and rep:
        rep = rep[: max(0, len(rep) - max(200, (len(link) - GITHUB_MAX) // 2))].rstrip() + "\n\n(cut to fit)"
        if len(rep) <= len("\n\n(cut to fit)") + 1:
            rep = ""
        link = build(rep)
    return link


def old_reports(root: Path, keep: int = KEEP) -> list[Path]:
    """Report folders beyond the newest `keep`, oldest first."""
    try:
        found = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    except OSError:
        return []
    return list(reversed(found[keep:]))


def claude_registered() -> bool:
    """Whether the Claude desktop app's claude:// links work on this PC (the app registers them)."""
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"claude\shell\open\command"):
            return True
    except OSError:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\claude\shell\open\command"):
                return True
        except OSError:
            return False


def base_facts(book: "TimecardBook | None", workbook: str | Path | None, text_size: int | str = "",
               free_space: str = "") -> dict[str, str]:
    """The facts every report has (the window adds the printer and pop-up state)."""
    facts = {"TimeBooks": __version__, "Windows": windows_version(),
             "Copy": "portable" if paths.is_portable() else "installed"}
    if text_size:
        facts["Text size"] = f"{text_size}%"
    if book is not None:
        c = book.company
        on = [n for n, f in (("Time Card", c.use_timecards), ("Pay & Checks", c.use_payroll),
                             ("Expenses", c.use_expenses), ("Vendors", c.use_vendors), ("Repair Orders", c.use_jobs),
                             ("Sales", c.use_sales), ("Assets", c.use_assets)) if f]
        facts["Features on"] = ", ".join(on) or "none"
        facts["Workbook year"] = str(c.year)
        facts["Workbook schema"] = str(getattr(book, "schema_version", "") or "")
    if workbook:
        try:
            facts["Workbook size"] = f"{Path(workbook).stat().st_size // 1024} KB"
        except OSError:
            facts["Workbook size"] = "not saved yet"
    if free_space:
        facts["Free space"] = free_space
    return facts
