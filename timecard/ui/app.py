"""The main window: menus, header, tabs, opening and saving workbooks, autosave, backups and updates."""
from __future__ import annotations

import dataclasses
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import time as _time
import traceback
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from tkinter import filedialog, messagebox, simpledialog, ttk

from ..calc import ZERO
from ..models import Company
from .. import (
    APP_NAME, __version__, advances, assets, backup, branding, calc, copies, diskspace, home, invoice_import, money,
    paths, phone_upload, previous_version, problem_report, receipt_inbox, receipt_printer, receipt_watch, security,
    setup_check, setup_menu, timeclock, updates,
)
from ..storage import TimecardBook, WorkbookError
from .common import (
    AUTOSAVE_DELAY_MS, AUTOSAVE_RETRY_MS, F, GRIDCRAFT_EXE, LOG_PATH, OLD_OUTPUT_DIR_NAME, OUTPUT_DIR_NAME, P,
    SETTINGS_DIR, Settings, TEXT_SCALES, THEMES, THEME_NAMES, _appearance, _apply_brand_palette, _brand,
    app_busy, apply_appearance, apply_tk_colors, grab_open,
    fit_tabs, is_salaried, log, logo_photo, open_file, recent_labels, relayout_flows, safe_filename, scaled,
    setup_logging, tag_role,
)
from .clock_dialog import set_starts_with_windows, starts_with_windows, startup_supported
from .company_tab import CompanyTab
from .expenses_tab import ExpensesTab
from .vendors_tab import VendorsTab
from .accounts_tab import AccountsTab
from .home_tab import HomeTab
from .jobs_tab import JobsTab
from .assets_tab import AssetsTab
from .sales_tab import SalesTab
from .dashboard_tab import DashboardTab
from .year_end_dialog import YearEndDialog
from .dialogs import BackupDialog, NewYearDialog, OtherCopyDialog, RestoreDialog, StartPositionDialog
from .employees_tab import EmployeesTab
from .payroll_tab import PayrollTab
from .pin import ChangePinDialog, PIN_UNLOCK_SECONDS, SecurityQuestionDialog
from .report_dialog import ReportDialog, copy_to_clipboard
from .setup_checklist import SetupChecklistDialog
from .timecard_tab import TimeCardTab
from .update_dialogs import DownloadDialog, UpdateDialog
from .yearlog_tab import YearLogTab


SETTINGS_TEXT = "\u2699 Settings \u25be"   # the top bar's Settings button (1.10)
SETTINGS_SHORT = "\u2699"
RECEIPT_POLL_MS = 300       # how often the receipt pop-up looks for a printed receipt
RECEIPT_RETRY_MS = 5_000    # and how long it waits after something went wrong


class App(tk.Tk):
    def __init__(self, load_last: bool = True):
        super().__init__(className="TimeBooks")
        setup_logging()
        self.settings = Settings()
        self.book: TimecardBook | None = None
        self.tin_key = None   # the unlocked tax ID key (taxid.py), in memory only while the Employees tab is open
        self.title(APP_NAME)
        self.minsize(980, 640)
        self._set_icon()
        self.v_theme = tk.StringVar(value=self.settings.data.get("theme") or "Light")
        self.v_scale = tk.IntVar(value=int(self.settings.data.get("text_scale") or 100))
        self._setup_style()
        self._restore_geometry()
        self._error_offered = False   # "Something went wrong. Report…" is offered once a session (1.10)
        self._error_details = ""
        self.report_callback_exception = self._report_exception
        sys.excepthook = self._report_exception

        self._build_menu()
        self._build_header()
        self.v_status = tk.StringVar(value="Ready")
        self.v_dirty = tk.StringVar(value="")
        status = ttk.Frame(self, style="Status.TFrame", padding=(10, 3))
        status.pack(side="bottom", fill="x")
        self.lbl_status = ttk.Label(status, textvariable=self.v_status, style="Status.TLabel")
        self.lbl_status.pack(side="left")
        ttk.Label(status, textvariable=self.v_dirty, style="Status.TLabel").pack(side="right")
        # backup health: stays until it's fixed; click it to open File > Backup
        self.v_backup_warn = tk.StringVar(value="")
        self.lbl_backup_warn = ttk.Label(status, textvariable=self.v_backup_warn, style="StatusErr.TLabel",
                                         cursor="hand2")
        self.lbl_backup_warn.pack(side="right", padx=(0, 16))
        self.lbl_backup_warn.bind("<Button-1>", lambda e: self.open_backup())
        # the drive almost full (1.10, diskspace.py): stays until there's room; click it to clear old copies
        self.v_disk_warn = tk.StringVar(value="")
        self.lbl_disk_warn = ttk.Label(status, textvariable=self.v_disk_warn, style="StatusErr.TLabel", cursor="hand2")
        self.lbl_disk_warn.pack(side="right", padx=(0, 16))
        self.lbl_disk_warn.bind("<Button-1>", lambda e: self.offer_clear_old_copies())
        self._space = diskspace.Space(diskspace.UNKNOWN, 0, 0, "")

        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True)
        self.nb = ttk.Notebook(self.body, padding=(8, 8, 8, 4))
        self.home_tab = HomeTab(self.nb, self)
        self.dashboard_tab = DashboardTab(self.nb, self)
        self.timecard_tab = TimeCardTab(self.nb, self)
        self.employees_tab = EmployeesTab(self.nb, self)
        self.yearlog_tab = YearLogTab(self.nb, self)
        self.payroll_tab = PayrollTab(self.nb, self)
        self.expenses_tab = ExpensesTab(self.nb, self)
        self.vendors_tab = VendorsTab(self.nb, self)
        self.accounts_tab = AccountsTab(self.nb, self)
        self.jobs_tab = JobsTab(self.nb, self)
        self.sales_tab = SalesTab(self.nb, self)
        self.assets_tab = AssetsTab(self.nb, self)
        self.company_tab = CompanyTab(self.nb, self)
        # The tab registry: (tab, label, the Company feature switch that shows it, or None for always shown).
        self.tab_specs = ((self.home_tab, "Home", None), (self.dashboard_tab, "Dashboard", None), (self.timecard_tab, "Time Card", "use_timecards"), (self.employees_tab, "Employees", None),
                          (self.yearlog_tab, "Year Log", "use_timecards"), (self.payroll_tab, "Pay & Checks",
                                                                            "use_payroll"),
                          (self.expenses_tab, "Expenses", "use_expenses"), (self.vendors_tab, "Vendors", "use_vendors"),
                          (self.accounts_tab, "Accounts", "use_expenses"), (self.jobs_tab, "Repair Orders", "use_jobs"),
                          (self.sales_tab, "Sales", "use_sales"), (self.assets_tab, "Assets", "use_assets"),
                          (self.company_tab, "Company Settings", None))
        for tab, text, _feature in self.tab_specs:
            self.nb.add(tab, text=f"  {text}  ")
        self.nb.select(self.timecard_tab)   # staff start on the Time Card; the Dashboard (first) is the owner's
        for tab in self.lockable_tabs:
            tab.init_pin_lock()
        self.nb.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.nb.bind("<Configure>", lambda e: fit_tabs(self.nb))
        self.welcome = self._build_welcome(self.body)
        self._show_book_ui(False)

        self.protocol("WM_DELETE_WINDOW", self.exit)
        self._pin_until = 0.0        # when the PIN's 20 minutes are up (time.monotonic(); 0 = not entered)
        self._pin_warned = False
        self._after_pin: tuple | None = None   # (tab, step) to run once the PIN is entered on that tab (run_unlocked)
        self._pin_job = self.after(10_000, self._pin_check)
        self.bind_all("<Control-s>", lambda e: (self.save(), "break")[1])
        self.bind_all("<Control-o>", lambda e: (self.open_dialog(), "break")[1])
        self.bind_all("<Control-n>", lambda e: (self.new_year_workbook(), "break")[1])
        for seq in ("<Control-equal>", "<Control-plus>", "<Control-KP_Add>"):
            self.bind_all(seq, lambda e: (self.change_text_size(1), "break")[1])
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            self.bind_all(seq, lambda e: (self.change_text_size(-1), "break")[1])
        for seq in ("<Control-0>", "<Control-KP_0>"):
            self.bind_all(seq, lambda e: (self.set_appearance(scale=100), "break")[1])
        apply_tk_colors(self)
        self._update_view_buttons()
        self.refresh_branding()

        self.after(2000, self._check_backup_health)
        self.after(3000, self._check_disk_space)
        self.after(8000, self._clear_old_invoices)
        self._update_thread: threading.Thread | None = None
        self._autosave_job: str | None = None
        self.clock: timeclock.ClockServer | None = None   # the phone clock-in page, while turned on
        self._clock_job: str | None = None
        self._unbacked_autosave = False   # auto-saves since the last backup (backed up when closing)
        self._autosave_failed = False     # last attempt failed (status bar shows an error)
        self._autosave_paused = False     # file changed outside the app: wait for the user
        self._snapshot_taken = False      # copy of the file as opened, made before the first autosave
        if getattr(sys, "frozen", False):   # only the installed/portable app checks; not tests or source runs
            self.after(4000, self._startup_update_check)
            self.after(6000, self._tidy_update_files)
        # the receipt pop-up: a background watcher on the receipt printer hands printed jobs to Tk through a queue
        self._receipt_watch: receipt_watch.PrinterWatch | None = None
        self._receipt_watch_error = ""   # why watching the receipt printer stopped (Home warns, 1.10)
        self._receipt_jobs: queue.Queue = queue.Queue()
        self._receipt_job: str | None = None
        self._receipt_pending = 0
        # the TimeBooks printer (1.8): receipts printed to it land in the inbox, are printed on the receipt printer
        # by a background thread and then asked about
        self._inbox: receipt_inbox.Inbox | None = None
        self._inbox_results: queue.Queue = queue.Queue()   # (receipt, error or None) from the printing thread
        self._inbox_busy: set[Path] = set()      # being printed now
        self._inbox_failed: set[Path] = set()    # couldn't be printed: tried again when the settings change
        self._inbox_ask: list[Path] = []         # on paper, waiting for "Save this sale?"
        self._forward_until = 0.0                # until then, an unnamed job on the receipt printer may be ours
        self._printer_setup: queue.Queue | None = None   # the administrator setup's result, while it runs
        self.closing = False                     # _close() has begun
        self._asking = False                     # a receipt pop-up is open (the loop keeps running under it)
        self._inbox_current: Path | None = None  # the inbox receipt that pop-up is about
        self.start_receipt_watch()

        if load_last:
            self.after(50, self._open_last)

    # ----- setup
    def _set_icon(self) -> None:
        candidates = []
        if getattr(sys, "frozen", False):
            candidates.append(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "timecard.ico")
            candidates.append(Path(sys.executable).parent / "timecard.ico")
        candidates.append(Path(__file__).resolve().parent.parent / "packaging" / "timecard.ico")
        for p in candidates:
            if p.is_file():
                try:
                    self.iconbitmap(default=str(p))
                    return
                except tk.TclError:
                    pass

    def _setup_style(self) -> None:
        apply_appearance(self, self.v_theme.get(), self.v_scale.get())
        self.v_theme.set(_appearance["theme"])
        self.v_scale.set(_appearance["scale"])

    # ----- View: theme + text size (live, no restart)
    def set_appearance(self, theme: str | None = None, scale: int | None = None) -> None:
        theme = theme or self.v_theme.get()
        scale = scale or self.v_scale.get()
        apply_appearance(self, theme, scale)
        self.v_theme.set(_appearance["theme"])
        self.v_scale.set(_appearance["scale"])
        self.settings.data["theme"] = _appearance["theme"]
        self.settings.data["text_scale"] = _appearance["scale"]
        self.settings.save()
        self._update_view_buttons()
        self.refresh_branding()
        if hasattr(self, "company_tab"):
            self.company_tab.relayout_sections()
            self.company_tab.refresh_logo_preview()
        self.update_idletasks()
        fit_tabs(self.nb)
        relayout_flows()
        self._fit_settings_button()
        if hasattr(self, "timecard_tab") and self.book is not None:
            self.timecard_tab.update_totals()
            self.dashboard_tab.refresh()   # the charts take the theme's colours
        self.status(f"{_appearance['theme']} theme, text size {_appearance['scale']}%.")

    def refresh_branding(self) -> None:
        """Header logo, brand-coloured header (Light) or brand stripe (Dark/High Contrast); live."""
        _brand["color"] = self.book.company.brand_color if self.book is not None else ""
        P.update(THEMES[_appearance["theme"]])
        _apply_brand_palette()
        apply_tk_colors(self._hdr)
        apply_tk_colors(self.hdr_stripe)
        png = self.book.logo_png if self.book is not None else b""
        self._hdr_logo_img = logo_photo(self, png, scaled(160), scaled(40))
        if self._hdr_logo_img is not None:
            self.hdr_logo.configure(image=self._hdr_logo_img)
            self.hdr_logo.pack(side="left", padx=(0, 12), before=self.lbl_company.master)
        else:
            self.hdr_logo.configure(image="")
            self.hdr_logo.pack_forget()
        color = self.book.company.brand_color if self.book is not None else ""
        show_stripe = (_appearance["theme"] != "Light" and branding.is_valid_color(color or "")
                       and branding.brand_color(color) != branding.DEFAULT_BRAND_COLOR)
        if show_stripe:
            self.hdr_stripe.pack(side="top", fill="x", after=self._hdr)
        else:
            self.hdr_stripe.pack_forget()

    def change_text_size(self, step: int) -> None:
        cur = TEXT_SCALES.index(_appearance["scale"]) if _appearance["scale"] in TEXT_SCALES else 0
        nxt = min(max(cur + step, 0), len(TEXT_SCALES) - 1)
        self.set_appearance(scale=TEXT_SCALES[nxt])

    def next_theme_name(self) -> str:
        i = THEME_NAMES.index(_appearance["theme"]) if _appearance["theme"] in THEME_NAMES else 0
        return THEME_NAMES[(i + 1) % len(THEME_NAMES)]

    def cycle_theme(self) -> None:
        self.set_appearance(theme=self.next_theme_name())

    def _update_view_buttons(self) -> None:
        if hasattr(self, "btn_theme"):
            self.btn_theme.configure(text=f"\u25D0 {self.next_theme_name()}")
            self.btn_smaller.configure(state="disabled" if _appearance["scale"] <= TEXT_SCALES[0] else "normal")
            self.btn_larger.configure(state="disabled" if _appearance["scale"] >= TEXT_SCALES[-1] else "normal")

    def _restore_geometry(self) -> None:
        geo = self.settings.data.get("geometry") or ""
        m = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", geo)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        if m:
            w, h, x, y = map(int, m.groups())
            if w <= sw + 50 and h <= sh + 50 and -50 <= x < sw - 100 and -10 <= y < sh - 100:
                self.geometry(geo)
            else:
                self.geometry(f"{min(w, sw)}x{min(h, sh - 60)}+40+40")
        else:
            w, h = min(1200, sw - 80), min(800, sh - 100)
            self.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 3)}")
        if self.settings.data.get("zoomed"):
            try:
                self.state("zoomed")
            except tk.TclError:
                pass

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)
        fm = tk.Menu(menubar, tearoff=0)
        fm.add_command(label="New Year Workbook\u2026", accelerator="Ctrl+N", command=self.new_year_workbook)
        fm.add_command(label="Open\u2026", accelerator="Ctrl+O", command=self.open_dialog)
        fm.add_command(label="Year-End Checklist\u2026", command=self.year_end)
        self.recent_menu = tk.Menu(fm, tearoff=0)
        fm.add_cascade(label="Recent Files", menu=self.recent_menu)
        fm.add_separator()
        fm.add_command(label="Save", accelerator="Ctrl+S", command=self.save)
        fm.add_command(label="Save As\u2026", command=self.save_as)
        self.v_autosave = tk.BooleanVar(value=bool(self.settings.data.get("autosave", True)))
        fm.add_checkbutton(label="Save automatically", variable=self.v_autosave, command=self._toggle_autosave)
        fm.add_separator()
        fm.add_command(label="Backup\u2026", command=self.open_backup)
        fm.add_command(label="Restore from Backup\u2026", command=self.restore_backup)
        fm.add_separator()
        fm.add_command(label="Open in GridCraft", command=self.open_in_gridcraft)
        fm.add_command(label="Open Output Folder", command=self.open_output_folder)
        fm.add_separator()
        fm.add_command(label="Change PIN\u2026", command=self.change_pin)
        fm.add_command(label="Change Security Question\u2026", command=self.change_security_question)
        fm.add_command(label="Lock PIN-Protected Tabs Now", command=self.lock_pin_tabs)
        fm.add_separator()
        fm.add_command(label="Exit", command=self.exit)
        menubar.add_cascade(label="File", menu=fm)
        vm = tk.Menu(menubar, tearoff=0)
        for name in THEME_NAMES:
            vm.add_radiobutton(label=f"{name} theme", value=name, variable=self.v_theme,
                               command=lambda n=name: self.set_appearance(theme=n))
        vm.add_separator()
        for sc in TEXT_SCALES:
            vm.add_radiobutton(label=f"Text size {sc}%", value=sc, variable=self.v_scale,
                               command=lambda v=sc: self.set_appearance(scale=v))
        vm.add_separator()
        vm.add_command(label="Larger text", accelerator="Ctrl+=", command=lambda: self.change_text_size(1))
        vm.add_command(label="Smaller text", accelerator="Ctrl+-", command=lambda: self.change_text_size(-1))
        vm.add_command(label="Reset text size", accelerator="Ctrl+0", command=lambda: self.set_appearance(scale=100))
        menubar.add_cascade(label="View", menu=vm)
        hm = tk.Menu(menubar, tearoff=0)
        hm.add_command(label="Check for Updates\u2026", command=self.check_for_updates)
        hm.add_command(label="Go Back to the Previous Version\u2026", command=self.go_back)
        self.v_update_on_start = tk.BooleanVar(value=bool(self.settings.data.get("update_check_on_start", True)))
        hm.add_checkbutton(label="Check for updates at startup", variable=self.v_update_on_start,
                           command=self._toggle_update_on_start)
        hm.add_separator()
        hm.add_command(label="Report a Problem\u2026", command=self.report_problem)
        hm.add_separator()
        hm.add_command(label=f"About {APP_NAME}", command=self.about)
        menubar.add_cascade(label="Help", menu=hm)
        self.configure(menu=menubar)
        self._rebuild_recent()

    def _rebuild_recent(self) -> None:
        self.recent_menu.delete(0, "end")
        recent = self.settings.recent
        if not recent:
            self.recent_menu.add_command(label="(none)", state="disabled")
            return
        for i, (p, label) in enumerate(zip(recent, recent_labels(recent)), 1):
            self.recent_menu.add_command(label=f"{i}  {label}", command=lambda p=p: self.open_path(p))
        self.recent_menu.add_separator()
        self.recent_menu.add_command(label="Clear list", command=self._clear_recent)

    def _clear_recent(self) -> None:
        self.settings.data["recent"] = []
        self.settings.save()
        self._rebuild_recent()

    def _build_header(self) -> None:
        hdr = tag_role(tk.Frame(self, padx=16, pady=10), "header")
        hdr.pack(side="top", fill="x")
        self.hdr_logo = tag_role(tk.Label(hdr, bd=0), "header")
        self._hdr_logo_img = None
        self.hdr_stripe = tag_role(tk.Frame(self, height=4), "stripe")
        left = tag_role(tk.Frame(hdr), "header")
        self.lbl_company = tag_role(tk.Label(left, text=APP_NAME, font=F("title"), anchor="w"), "header_title")
        self.lbl_company.pack(anchor="w")
        self.lbl_path = tag_role(tk.Label(left, text="No workbook open", font=F("small"), anchor="w"),
                                 "header_sub")
        self.lbl_path.pack(anchor="w")
        # compact, keyboard-accessible view controls (Tab to them, Space/Enter to press)
        view = tag_role(tk.Frame(hdr), "header")
        view.pack(side="right", padx=(12, 0))

        def hbtn(text, cmd, tip):
            b = tag_role(tk.Button(view, text=text, command=cmd, font=F("bold"), padx=8, pady=2,
                                   cursor="hand2", takefocus=1), "header_btn")
            b.bind("<Return>", lambda e: (cmd(), "break")[1])
            b.bind("<FocusIn>", lambda e: self.status(tip))
            return b

        self.btn_settings = hbtn(SETTINGS_TEXT, self.show_settings_menu,
                                 "Settings: printers, backups, the year, the PIN, phones and this computer")
        self.btn_settings.bind("<Enter>", lambda e: self.status(
            "Settings: printers, backups, the year, the PIN, phones and this computer"))
        self.btn_settings.pack(side="left", padx=(0, 10))
        self._settings_menu = tk.Menu(self, tearoff=0)
        self.v_start_with_windows = tk.BooleanVar(value=False)
        self.btn_smaller = hbtn("A\u2212", lambda: self.change_text_size(-1), "Smaller text (Ctrl+-)")
        self.btn_larger = hbtn("A+", lambda: self.change_text_size(1), "Larger text (Ctrl+=)")
        self.btn_theme = hbtn("\u25D0 Dark", self.cycle_theme, "Switch colour theme (View menu)")
        self.btn_smaller.pack(side="left", padx=(0, 4))
        self.btn_larger.pack(side="left", padx=(0, 4))
        self.btn_theme.pack(side="left")
        # today's date beside the year, then the year, then a Save button (it saves automatically too, but a
        # button you can see is reassuring)
        self.lbl_today = tag_role(tk.Label(hdr, text="", font=F("bold"), padx=10, pady=4), "year")
        self.lbl_today.pack(side="right", padx=(2, 0))
        self.lbl_year = tag_role(tk.Label(hdr, text="", font=F("year"), padx=14, pady=4), "year")
        self.lbl_year.pack(side="right")
        save_box = tag_role(tk.Frame(hdr), "header")
        save_box.pack(side="right", padx=(0, 10))
        self.btn_save = tag_role(tk.Button(save_box, text="Save", command=self._header_save, font=F("bold"), padx=12,
                                           pady=2, cursor="hand2", takefocus=1), "header_btn")
        self.btn_save.bind("<Return>", lambda e: (self._header_save(), "break")[1])
        self.btn_save.bind("<FocusIn>", lambda e: self.status("Save the workbook now (Ctrl+S)"))
        self.btn_save.pack()
        self._save_flash_job: str | None = None
        self._tick_today()
        if paths.is_portable():
            drive = os.path.splitdrive(str(paths.app_dir()))[0] or str(paths.app_dir())
            tag_role(tk.Label(hdr, text=f"PORTABLE \u2014 data on {drive}", font=F("small_bold"), padx=10, pady=4),
                     "portable").pack(side="right", padx=(0, 10))
        self.hdr_logo.pack(side="left", padx=(0, 12))
        self.hdr_logo.pack_forget()
        left.pack(side="left", fill="x", expand=True)   # packed last so the right side never clips
        self._hdr = hdr
        self._hdr_left = left
        hdr.bind("<Configure>", self._fit_settings_button, add="+")
        # the year and date fill in when a workbook opens, which resizes neither the bar nor the text: refit then too
        for w in (self.lbl_year, self.lbl_today, save_box):
            w.bind("<Configure>", self._fit_settings_button, add="+")

    def _tick_today(self) -> None:
        """Today's date in the header, checked every minute so it turns over at midnight."""
        self.lbl_today.configure(text=f"{date.today():%a %m/%d/%Y}")
        self.after(60_000, self._tick_today)

    def _header_save(self) -> None:
        if self.book is None:
            self.status("Open or create a workbook first.")
            return
        if self.save():
            if self._save_flash_job is not None:
                self.after_cancel(self._save_flash_job)
            self.btn_save.configure(text="Saved \u2713")
            self._save_flash_job = self.after(2000, self._end_save_flash)

    def _end_save_flash(self) -> None:
        self._save_flash_job = None
        self.update_title()

    def _build_welcome(self, master) -> ttk.Frame:
        f = ttk.Frame(master, padding=40)
        inner = ttk.Frame(f)
        inner.place(relx=0.5, rely=0.4, anchor="center")
        ttk.Label(inner, text=f"Welcome to {APP_NAME}", style="Welcome.TLabel").pack(pady=(0, 6))
        ttk.Label(inner, text="Each business keeps one workbook per year. Create a new one or open an existing "
                  "workbook.", style="Muted.TLabel").pack(pady=(0, 18))
        b = ttk.Frame(inner)
        b.pack()
        ttk.Button(b, text="New Year Workbook\u2026", style="Accent.TButton",
                   command=self.new_year_workbook).pack(side="left", padx=6, ipadx=10, ipady=4)
        ttk.Button(b, text="Open Workbook\u2026", command=self.open_dialog).pack(side="left", padx=6, ipadx=10,
                                                                               ipady=4)
        return f

    def _show_book_ui(self, has_book: bool) -> None:
        if has_book:
            self.welcome.pack_forget()
            self.nb.pack(fill="both", expand=True)
        else:
            self.nb.pack_forget()
            self.welcome.pack(fill="both", expand=True)

    # ----- error handling
    def _report_exception(self, exc_type=None, exc=None, tb=None) -> None:
        """Tk's report_callback_exception and sys.excepthook (exc_type, exc, tb). A workbook problem the owner can
        act on is said in a message; any other error is logged and offered as a report (1.10), in the status bar,
        never as a pop-up over the owner's work. Nothing in here may fail: on 11/12, 11/20 and 12/7 the crash report
        failed too, while a list was dropped down."""
        if exc_type is None:
            exc_type, exc, tb = sys.exc_info()
        try:
            log.error("Unhandled exception:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
        except Exception:  # noqa: BLE001 - the error report must never raise
            pass
        if isinstance(exc, WorkbookError):
            try:
                messagebox.showerror(f"{APP_NAME} - Error", str(exc), parent=self)
            except Exception:  # noqa: BLE001 - e.g. a list dropped down holds the grab
                self.status(str(exc), error=True)
            return
        self.offer_report(exc_type, tb)

    def offer_report(self, exc_type=None, tb=None) -> None:
        """"Something went wrong. Report to Claude…" in the status bar, once a session; clicking it opens Report a
        Problem with the error's details (its type and the TimeBooks file and line, never the values)."""
        details = problem_report.error_details(exc_type, tb) if exc_type is not None else ""
        if self._error_offered:
            return
        self._error_offered = True
        self._error_details = details
        try:
            self.status("Something went wrong. Report to Claude\u2026 (click here)", error=True)
            self.lbl_status.configure(cursor="hand2")
            self.lbl_status.bind("<Button-1>", lambda e: self._clicked_error_offer())
        except Exception:  # noqa: BLE001 - never raise from the error path
            pass

    def _clicked_error_offer(self) -> None:
        self.lbl_status.unbind("<Button-1>")
        self.lbl_status.configure(cursor="")
        self.report_problem(error=self._error_details)

    # ----- status / title
    def status(self, msg: str, error: bool = False) -> None:
        self.v_status.set(msg)
        self.lbl_status.configure(style="StatusErr.TLabel" if error else "Status.TLabel")

    def mark_dirty(self) -> None:
        if self.book is not None:
            self.book.dirty = True
        self.update_title()
        self._schedule_autosave()

    # ----- autosave
    def save_hint(self) -> str:
        """Tail for status messages after a change: nothing when it will be saved automatically."""
        return "" if self.settings.data.get("autosave", True) else " Remember to save the workbook."

    def _toggle_autosave(self) -> None:
        self.settings.data["autosave"] = bool(self.v_autosave.get())
        self.settings.save()
        if self.v_autosave.get():
            self._schedule_autosave()
        elif self._autosave_job is not None:   # turned off: drop a save that was already on its way
            self.after_cancel(self._autosave_job)
            self._autosave_job = None

    def _schedule_autosave(self, delay_ms: int = AUTOSAVE_DELAY_MS) -> None:
        if self._autosave_job is not None:
            self.after_cancel(self._autosave_job)
            self._autosave_job = None
        if self.settings.data.get("autosave", True) and self.book is not None and self.book.path is not None:
            self._autosave_job = self.after(delay_ms, self._autosave)

    def _autosave(self) -> None:
        """Quietly save the open workbook; a locked file only warns in the status bar and retries."""
        self._autosave_job = None
        if (self.book is None or self.book.path is None or not self.book.dirty
                or not self.settings.data.get("autosave", True) or self._autosave_paused
                or self.book.from_newer_app):
            return
        if self.book.changed_on_disk():
            # GridCraft / Excel / another PC changed the file: never overwrite that without asking
            self._autosave_paused = True
            log.warning("Autosave paused: %s changed outside the app", self.book.path)
            self.status(f"{self.book.path.name} was changed outside TimeBooks, so automatic saving is paused. "
                        "Open it again to see those changes, or use File > Save to replace them.", error=True)
            return
        self._snapshot_before_first_autosave()
        space = self._check_disk_space(again=False)
        try:
            self.book.save()
        except WorkbookError as exc:
            log.warning("Autosave failed: %s", exc)
            if space.level == diskspace.CRITICAL:
                self._autosave_failed = True
                self.status(f"Could not save automatically: {diskspace.warning(space, paths.is_portable())} "
                            "The workbook as last saved is safe.", error=True)
                self._schedule_autosave(AUTOSAVE_RETRY_MS)
                return
            self._autosave_failed = True
            self.status(f"Could not save automatically ({exc}). Close the workbook in other programs; "
                        "TimeBooks will try again.", error=True)
            self._schedule_autosave(AUTOSAVE_RETRY_MS)
            return
        self._unbacked_autosave = True
        if self._autosave_failed:
            self._autosave_failed = False
            self.status("Saved automatically.")
        self.update_title()

    def _snapshot_before_first_autosave(self) -> None:
        """Keep a copy of the workbook as it was opened, so automatic saving can always be undone. Goes to the
        backup folder when one is set, else a "TimeBooks Backups" folder next to the workbook."""
        if self._snapshot_taken or self.book is None or self.book.path is None:
            return
        self._snapshot_taken = True
        dest, key = self.safety_copy_target(Path(self.book.path))
        try:
            backup.backup_workbook(self.book.path, dest, keep=self.backup_keep(), key=key)
        except OSError as exc:   # includes FileNotFoundError for a workbook not on disk yet
            log.warning("Could not copy the workbook before autosaving: %s", exc)

    # ----- backups: where safety copies go, and the backup password (encrypted backups, 1.5)
    def backup_keep(self) -> int:
        return int(self.settings.data.get("backup_keep") or backup.DEFAULT_KEEP)

    def backup_key(self) -> backup.BackupKey | None:
        """The backup key when backups are encrypted (None if they aren't, or it isn't saved on this computer)."""
        return self.saved_backup_key() if self.settings.data.get("backup_encrypt") else None

    def saved_backup_key(self) -> backup.BackupKey | None:
        """The backup key saved on this computer, if any (Windows only lets the user who saved it read it back)."""
        saved = self.settings.data.get("backup_key") or {}
        if not saved:
            return None
        try:
            return backup.BackupKey(bytes.fromhex(saved["salt"]), security.unprotect(bytes.fromhex(saved["blob"])))
        except (OSError, KeyError, ValueError, TypeError):
            return None

    def set_backup_password(self, password: str) -> None:
        k = backup.make_key(password)
        self.settings.data["backup_key"] = {"salt": k.salt.hex(), "blob": security.protect(k.key).hex()}
        self.settings.data["backup_encrypt"] = True
        self.settings.save()

    def safety_copy_target(self, workbook: Path) -> tuple[str, backup.BackupKey | None]:
        """Where to keep a copy before something replaces the workbook: the backup folder (encrypted when backups
        are), else a backup folder next to the workbook. Never an unencrypted copy in an encrypted backup folder."""
        d = self.settings.backup_dir
        if d and Path(d).is_dir():
            if not self.settings.data.get("backup_encrypt"):
                return d, None
            key = self.backup_key()
            if key is not None:
                return d, key
        return str(workbook.parent), None

    def _backup_after_autosaves(self) -> None:
        """Auto-saves skip the backup copy (it would fill the backup folder); make one when leaving the book."""
        if self._unbacked_autosave and self.book is not None and self.book.path is not None:
            self._unbacked_autosave = False
            self.auto_backup()

    def update_title(self) -> None:
        if self.book is None:
            self.title(APP_NAME)
            self.lbl_company.configure(text=APP_NAME)
            self.lbl_path.configure(text="No workbook open")
            self.lbl_year.configure(text="")
            self.v_dirty.set("")
            return
        name = self.book.path.name if self.book.path else "Untitled workbook"
        star = "*" if self.book.dirty else ""
        self.title(f"{star}{name} - {APP_NAME}")
        self.lbl_company.configure(text=self.book.company.company_name or APP_NAME)
        # File name only: the full path would show visitors at the desk where the (unlocked) workbook lives.
        self.lbl_path.configure(text=self.book.path.name if self.book.path else "Not saved yet")
        self.lbl_year.configure(text=str(self.book.company.year))
        self.v_dirty.set("Unsaved changes" if self.book.dirty else "All changes saved")
        if getattr(self, "_save_flash_job", None) is None:
            self.btn_save.configure(text="Save \u2022" if self.book.dirty else "Save")

    # ----- book lifecycle
    def set_book(self, book: TimecardBook) -> None:
        self._backup_after_autosaves()
        if self._autosave_job is not None:
            self.after_cancel(self._autosave_job)
            self._autosave_job = None
        self.book = book
        self.tin_key = None   # another workbook has its own tax ID password
        self._autosave_paused = self._autosave_failed = self._snapshot_taken = False
        self.payroll_tab.period_chosen = False
        self._show_book_ui(True)
        self.employees_tab.selected = None
        self.refresh_all(keep_selection=False)
        self.refresh_branding()
        self.apply_features()
        self.apply_clock()
        self.expenses_tab.add_due_recurring()
        self.apply_pin_locks(lock_current=True)
        if book.path:
            self.settings.add_recent(book.path)
            self._rebuild_recent()
        self._check_backup_health(again=False)
        self._check_disk_space(again=False)
        self.after(1500, self._offer_timebooks_printer)
        self.after(2500, self._offer_setup_checklist)

    def refresh_all(self, keep_selection: bool = True) -> None:
        if self.book is None:
            return
        self.update_title()
        self.timecard_tab.refresh(keep_selection=keep_selection)
        self.employees_tab.refresh()
        self.yearlog_tab.refresh()
        self.payroll_tab.refresh()
        self.expenses_tab.refresh()
        self.vendors_tab.refresh()
        self.accounts_tab.refresh()
        self.jobs_tab.refresh()
        self.sales_tab.refresh()
        self.assets_tab.refresh()
        self.dashboard_tab.refresh()
        self.home_tab.refresh()
        self.company_tab.refresh()

    def refresh_employees(self) -> None:
        self.employees_tab.refresh()
        self.timecard_tab.refresh()
        self.yearlog_tab.refresh()
        self.payroll_tab.on_period_change()   # drop any preview that may include a changed person

    def _on_tab_changed(self, _e=None) -> None:
        if self.book is None:
            return
        self.commit_pending()
        current = self.nb.nametowidget(self.nb.select())
        if self._after_pin is not None and current is not self._after_pin[0]:
            self._after_pin = None   # the owner went elsewhere instead of entering the PIN: don't run it later
        if current is not self.employees_tab:
            self.tin_key = None   # forgotten on leaving Employees, also when that tab isn't locked by the PIN
        if current in self.pin_tabs and current.locked:
            current.overlay.show()   # refreshes create/unlock mode if a PIN was set on the other tab
            current.overlay.focus_pin()
        if current is self.yearlog_tab:
            self.yearlog_tab.reload()
        elif current is self.payroll_tab:
            self.payroll_tab.on_shown()
        elif current is self.expenses_tab:
            self.expenses_tab.on_shown()
        elif current is self.timecard_tab:
            self.timecard_tab.update_totals()
        elif current is self.accounts_tab:
            self.accounts_tab.refresh()   # expenses and checks may have changed elsewhere
        elif current is self.jobs_tab:
            self.jobs_tab.refresh()       # parts expenses tagged on the Expenses tab change job profit
        elif current is self.dashboard_tab:
            self.dashboard_tab.refresh()  # sales, expenses, checks and hours change on the other tabs
        elif current is self.home_tab:
            self.home_tab.refresh()       # everything it lists changes on the other tabs

    def commit_pending(self) -> None:
        if self.book is not None:
            self.timecard_tab.commit_pending()

    # ----- phone clock-in
    def apply_clock(self) -> None:
        """Run the phone clock-in page while a workbook that has it turned on is open (and stop it otherwise). A page
        that is already running with the same port and code keeps running, with its wrong-PIN counts."""
        c = self.book.company if self.book is not None else None
        wanted = c is not None and c.clock_enabled and c.use_timecards
        if wanted and not c.clock_code:
            c.clock_code = timeclock.new_code()
            self.mark_dirty()
        if (wanted and self.clock is not None and not self.clock.stopped and self.clock.code == c.clock_code
                and (not c.clock_port or self.clock.port == int(c.clock_port))):
            self.clock.company = c.company_name
            return
        if self.clock is not None:
            self.clock.stop()
            self.clock = None
        if not wanted:
            return
        try:
            # listens on every address of this PC, so it still answers after the router hands out a new one
            self.clock = timeclock.ClockServer(phone_upload.local_ip(), int(c.clock_port or 8770), c.clock_code,
                                               c.company_name, bind="0.0.0.0").start()
        except OSError as exc:
            log.warning("Phone clock-in could not start: %s", exc)
            self.status(f"Phone clock-in couldn't start (port {c.clock_port} may be in use; change it in Company "
                        "Settings).", error=True)
            return
        log.info("Phone clock-in at %s:%s", self.clock.host, self.clock.port)
        self._clock_warned = ""
        self.after(2000, self.clock_address_check)
        if self._clock_job is None:
            self._clock_job = self.after(300, self._clock_poll)

    def clock_sign_outdated(self) -> str:
        """The address on the printed clock-in sign, when this PC's address no longer matches it (else "")."""
        c = self.book.company if self.book is not None else None
        if self.clock is None or c is None or not c.clock_sign_host:
            return ""
        return c.clock_sign_host if c.clock_sign_host != f"{self.clock.host}:{self.clock.port}" else ""

    def clock_address_check(self) -> None:
        """Follow this PC's network address (it can change after a restart or when the Wi-Fi reconnects) and warn
        once per change when the printed sign no longer points here."""
        if self.clock is None or self.clock.stopped:
            return
        ip = phone_upload.local_ip()
        if ip != self.clock.host:
            log.info("Phone clock-in: this PC's address changed from %s to %s", self.clock.host, ip)
            self.clock.host = ip
        old = self.clock_sign_outdated()
        if old and old != getattr(self, "_clock_warned", ""):
            self._clock_warned = old
            self.status(f"Phone clock-in: this PC's network address changed (sign says {old}, now "
                        f"{self.clock.host}:{self.clock.port}). Print a new sign from Time Card > Clock-in QR.",
                        error=True)

    def _clock_poll(self) -> None:
        self._clock_job = None
        if self.clock is None:
            return
        if self.clock.stopped:
            if self.clock.stopped_reason:
                self.status(self.clock.stopped_reason, error=True)
            self.clock = None
            return
        self.clock.serve_pending(self._clock_punch)
        self._clock_ticks = getattr(self, "_clock_ticks", 0) + 1
        if self._clock_ticks % 100 == 0:   # about every 30 seconds
            self.clock_address_check()
        self._clock_job = self.after(300, self._clock_poll)

    def _clock_punch(self, pin: str) -> tuple[bool, str]:
        """A PIN from the clock-in page: record the person's next In / Out for today."""
        if self.book is None:
            return False, "TimeBooks has no workbook open."
        person = next((e for e in self.book.active_employees()
                       if e.clock_pin and timeclock.check_clock_pin(pin, e.clock_pin)), None)
        if person is None:
            return False, "That PIN wasn't recognised."
        now = datetime.now()
        yesterday = self.book.get_entry(person.employee_id, now.date() - timedelta(days=1))
        if timeclock.open_overnight(yesterday, now) and not any(
                getattr(self.book.get_entry(person.employee_id, now.date()), f) for f in timeclock.PUNCH_FIELDS):
            new, what = timeclock.punch(yesterday, now, overnight=True)   # the Out of a shift past midnight
        else:
            new, what = timeclock.punch(self.book.get_entry(person.employee_id, now.date()), now)
        if new is None:
            return True, f"{person.full_name}: {what}"
        self.book.set_entry(new)
        self.mark_dirty()
        self.timecard_tab.refresh()
        msg = f"{person.full_name}: clocked {what} at {now:%I:%M %p}".replace(" 0", " ")
        self.status(f"{msg} (phone).")
        log.info("Phone clock-in: %s %s", person.employee_id, what)
        return True, msg

    def apply_features(self) -> None:
        """Show the tabs of the features the business uses (Company Settings > Features) and hide the rest; a hidden
        tab keeps its data and comes back in the same place."""
        if self.book is None:
            return
        for tab, _text, feature in self.tab_specs:
            if feature is None or getattr(self.book.company, feature, True):
                self.nb.add(tab)   # re-adding a hidden tab shows it again where it was
            else:
                self.nb.hide(tab)
        sel = self.nb.select()
        if not sel or str(self.nb.tab(sel, "state")) == "hidden":
            self.nb.select(self.home_tab)
        fit_tabs(self.nb)

    def tab_shown(self, tab) -> bool:
        """Whether the tab's feature is turned on (Company Settings > Features)."""
        feature = next((f for t, _text, f in self.tab_specs if t is tab), None)
        return self.book is not None and (feature is None or bool(getattr(self.book.company, feature, True)))

    def tab_label(self, tab) -> str:
        return next((text for t, text, _f in self.tab_specs if t is tab), "")

    @property
    def lockable_tabs(self) -> tuple:
        return (self.dashboard_tab, self.timecard_tab, self.employees_tab, self.yearlog_tab, self.payroll_tab,
                self.expenses_tab, self.vendors_tab, self.accounts_tab, self.jobs_tab, self.sales_tab, self.assets_tab,
                self.company_tab)

    @property
    def pin_tabs(self) -> list:
        """Tabs behind the PIN: the ones locked in Company Settings > Locked by PIN, and Company Settings."""
        company = self.book.company if self.book is not None else Company()
        return [t for t in self.lockable_tabs if t.pin_required(company)]

    def apply_pin_locks(self, lock_current: bool = False) -> None:
        """Match the tabs to the Locked by PIN settings: open tabs that are no longer locked, and lock the ones that
        are. A workbook being opened locks them all and ends the PIN's 20 minutes (`lock_current`); while those are
        running (the owner changing the settings), a newly locked tab stays open until they are up."""
        current = self.nb.nametowidget(self.nb.select()) if self.nb.select() else None
        if lock_current:
            self._pin_until = 0.0
            self._after_pin = None
        required = self.pin_tabs
        for tab in self.lockable_tabs:
            if tab in required and not tab.locked and not self.pin_session_open:
                tab.lock()
            elif tab not in required and tab.locked:
                tab.unlock(quiet=True)
        if current in required and current.locked:
            current.overlay.focus_pin()
        self._locks_changed()

    def _locks_changed(self) -> None:
        """Home shows what the unlocked tabs would, so it's built again whenever a tab locks or unlocks."""
        if self.book is not None:
            self.home_tab.refresh()

    # ----- the Settings menu in the top bar (1.10; setup_menu.py)
    def show_settings_menu(self) -> None:
        """Every setup step in one place, built afresh each time so it follows the features, the open workbook and
        the TimeBooks printer. One submenu per group keeps it short enough for a small screen at large text."""
        m = self._settings_menu
        for i in range(m.index("end") + 1 if m.index("end") is not None else 0):
            if m.type(i) == "cascade":
                self.nametowidget(m.entrycget(i, "menu")).destroy()
        m.delete(0, "end")
        company = self.book.company if self.book is not None else None
        self.v_start_with_windows.set(starts_with_windows())
        checks = {"autosave": self.v_autosave, "update_on_start": self.v_update_on_start,
                  "start_with_windows": self.v_start_with_windows}
        for title, rows in setup_menu.menu(company, windows=receipt_printer.available(),
                                           installed=startup_supported()):
            if title in setup_menu.FLAT:   # a group that's one step by nature is a plain item
                target = m
            else:
                target = tk.Menu(m, tearoff=0)
                m.add_cascade(label=title, menu=target)
            for step, enabled in rows:
                label = step.label
                if step.key == "timebooks_printer":
                    label = setup_menu.printer_label(self.timebooks_printer_state(),
                                                     self.settings.data.get("timebooks_printer", ""))
                kw = dict(label=label, command=lambda s=step: self.run_setup_step(s),
                          state="normal" if enabled else "disabled")
                if step.check:
                    target.add_checkbutton(variable=checks[step.key], **kw)
                else:
                    target.add_command(**kw)
        b = self.btn_settings
        try:
            m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            m.grab_release()

    def run_setup_step(self, step: setup_menu.Step) -> None:
        """Run a Settings menu step with the method its tab or the File menu already uses. A step that belongs to a
        tab behind the PIN goes through run_unlocked."""
        actions: dict[str, Callable[[], object]] = {
            "timebooks_printer": self._settings_printer,
            "receipt_popup": self.sales_tab.receipt_settings,
            "alignment_test": self.payroll_tab.alignment_test,
            "backup_now": self._settings_backup_now,
            "backup_settings": self.open_backup,
            "restore": self.restore_backup,
            "new_year": self.new_year_workbook,
            "year_end": self.year_end,
            "change_pin": self.change_pin,
            "security_question": self.change_security_question,
            "lock_now": self.lock_pin_tabs,
            "clock_qr": self.timecard_tab.show_clock_qr,
            "phone_photos": self.expenses_tab.scan_from_phone,
            "repeating": self.expenses_tab.manage_recurring,
            "autosave": self._toggle_autosave,
            "update_on_start": self._toggle_update_on_start,
            "start_with_windows": self._toggle_start_with_windows,
            "output_folder": self.open_output_folder,
            "company": lambda: self.nb.select(self.company_tab),
            "clear_old_copies": self.offer_clear_old_copies,
            "go_back": self.go_back,
            "report": self.report_problem,
            "setup_checklist": self.show_setup_checklist,
        }
        action = actions[step.key]
        tab = self._tab_for_lock(step.tab) if step.tab else None
        if tab is None:
            action()
        else:
            self.run_unlocked(tab, action, step.label.rstrip("\u2026"))

    def _tab_for_lock(self, key: str):
        """The tab with that lock key ("company" = Company Settings, whose lock is always on)."""
        if key == "company":
            return self.company_tab
        return next((t for t in self.lockable_tabs if t.pin_key == key), None)

    def run_unlocked(self, tab, action: Callable[[], object], what: str = "") -> None:
        """Run `action`, which belongs to `tab`, now if the tab is open. If it's behind the PIN, go to the tab: its
        own lock screen asks for the PIN (with its tries and lockout), and the action runs once the PIN is entered
        there. Going to another tab instead drops it. Nothing here gets round PinLockable."""
        if not tab.locked:
            action()
            return
        self._after_pin = (tab, action)
        self.nb.select(tab)
        tab.overlay.focus_pin()
        then = f" {what} opens after that." if what else ""
        self.status(f"Enter the PIN to {tab.pin_purpose}.{then}")

    def _settings_printer(self) -> None:
        """Set Up TimeBooks Printer (Again) from the Settings menu. It's also the way back after the owner said no
        to the offer: asking for it means that "no" no longer stands."""
        if self.settings.data.get("timebooks_printer") == "declined":
            self.settings.data["timebooks_printer"] = ""
            self.settings.save()
        self.setup_timebooks_printer(on_done=self._printer_ready)

    def _settings_backup_now(self) -> None:
        """Back Up Now: save first, so the backup has what's on the screen (as the Year-End Checklist does)."""
        self.commit_pending()
        if self.save():
            self.backup_now()

    def _toggle_start_with_windows(self) -> None:
        on = bool(self.v_start_with_windows.get())
        try:
            set_starts_with_windows(on)
        except OSError as exc:
            log.warning("Start with Windows: %s", exc)
            messagebox.showwarning(APP_NAME, f"Windows didn't allow that:\n{exc}", parent=self)
        now = starts_with_windows()
        self.v_start_with_windows.set(now)
        self.company_tab.v_startup.set(now)   # the same tick box in Company Settings > Features
        if now == on:
            self.status("TimeBooks will open when Windows starts on this computer." if on else
                        "TimeBooks won't open when Windows starts.")

    def _fit_settings_button(self, _e=None) -> None:
        """At large text on a small screen the top bar runs short of room: the Settings button then shows just its
        gear (pointing at it or tabbing to it still says what it is in the status bar). Decided from the full
        words' width every time, so it never flips back and forth."""
        b, hdr = self.btn_settings, self._hdr
        font = F("bold")
        current = font.measure(b.cget("text"))
        right = sum(w.winfo_reqwidth() for w in hdr.pack_slaves() if w is not self._hdr_left and w.winfo_ismapped())
        right += font.measure(SETTINGS_TEXT) - current + scaled(80)   # as if the full words were shown; padding
        room = hdr.winfo_width() - scaled(220)                         # keep some of the company name in view
        want = SETTINGS_TEXT if right <= room else SETTINGS_SHORT
        if b.cget("text") != want:
            b.configure(text=want)

    # ----- Report a Problem (1.10; problem_report.py)
    def report_problem(self, error: str = "") -> None:
        """Help > Report a Problem…: make the report folder (nothing private in it), then hand it to the owner's
        Claude or to a GitHub issue they file themselves."""
        book = self.book
        wb = book.path if book is not None else None
        rid = problem_report.report_id()
        scrub = problem_report.scrub_for(book, wb)
        space = self._check_disk_space(again=False) if wb else None
        facts = problem_report.base_facts(book, wb, self.v_scale.get(),
                                          diskspace.fmt_size(space.free) if space and space.free else "")
        facts["Report"] = rid
        f = self.setup_facts()
        if f.sales_on:
            facts["TimeBooks printer"] = f"{f.printer_state} (setting: {f.printer_asked or 'not asked'})"
            facts["Receipt pop-up"] = ("on" if f.popup_on else "off") + (
                f", watching a printer ({'there' if f.receipt_printer_port else 'not found'})"
                if f.receipt_printer else "") + (f"; watching stopped: {f.watch_error}" if f.watch_error else "")
        marks = {setup_check.OK: "\u2713", setup_check.BAD: "\u2717", setup_check.UNKNOWN: "?"}
        checklist = [(marks[r.state], r.title, r.detail) for r in setup_check.rows(f)]
        root = problem_report.reports_root()
        folder = problem_report.new_folder(root)
        log_lines = problem_report.tail(LOG_PATH, problem_report.LOG_LINES)
        update_lines = problem_report.tail(paths.settings_dir() / "update.log", problem_report.UPDATE_LINES)
        report = problem_report.report_md(rid, facts, checklist, error=error)
        try:
            problem_report.write(folder, report, log_lines, update_lines, scrub)
        except OSError as exc:
            messagebox.showerror("Report a Problem", f"Couldn't make the report folder:\n{exc}", parent=self)
            return
        claude_ok = problem_report.claude_registered()
        r = ReportDialog(self, folder, rid, claude_ok, error).show()
        if r is None:
            shutil.rmtree(folder, ignore_errors=True)
            return
        how, what = r
        report = problem_report.report_md(rid, facts, checklist, what=what, error=error)
        (folder / problem_report.REPORT_MD).write_text(scrub(report), encoding="utf-8")
        log.info("Problem report %s made (%s)", rid, how)
        if how == "github":
            link = problem_report.github_link(what, what, report, scrub)
            open_file(folder)
            webbrowser.open(link)
            self.status(f"Report {rid}: the GitHub page is open. Sign in, drag {problem_report.LOG_TXT} onto it, "
                        "and press Submit.")
        else:
            text = problem_report.prompt()
            try:
                link = problem_report.claude_link(folder, text)
                if not claude_ok:
                    raise OSError("the Claude app isn't set up for links on this PC")
                os.startfile(link)  # type: ignore[attr-defined]  # Windows only, like the rest of claude_ok
                self.status(f"Report {rid}: Claude is open with the report attached. Allow the folder, read the "
                            "prompt, and press Enter.")
            except (OSError, ValueError, AttributeError) as exc:
                log.info("Claude link didn't open: %s", exc)
                copy_to_clipboard(self, text)
                open_file(folder)
                messagebox.showinfo("Report to Claude", "The Claude app couldn't be opened from here. The prompt is "
                                    "copied: open Claude, attach this folder, and paste.\n\n" + str(folder),
                                    parent=self)
        self._offer_clear_old_reports(root)

    def _offer_clear_old_reports(self, root: Path) -> None:
        old = problem_report.old_reports(root)
        if old and messagebox.askyesno("Report a Problem", f"There are {len(old)} older report folders. Keep the "
                                       f"newest {problem_report.KEEP} and remove the rest?", parent=self):
            for d in old:
                shutil.rmtree(d, ignore_errors=True)

    # ----- this PC: free space, the setup checklist and Home's notices (1.10)
    def _check_disk_space(self, again: bool = True) -> diskspace.Space:
        """The status bar's "drive almost full" line, checked when a workbook opens, before saves, and every 10
        minutes. The backup folder's drive is checked too, when it's a different one."""
        space = diskspace.Space(diskspace.UNKNOWN, 0, 0, "")
        try:
            if self.book is not None and self.book.path is not None:
                portable = paths.is_portable()
                space = diskspace.check(self.book.path, portable)
                warn = diskspace.warning(space, portable)
                bdir = self.settings.backup_dir
                if not warn and bdir and Path(bdir).is_dir():
                    bspace = diskspace.check(Path(bdir) / Path(self.book.path).name, False)
                    if bspace.level in (diskspace.LOW, diskspace.CRITICAL):
                        warn = diskspace.warning(bspace, False, "backups")
                if warn and warn != self.v_disk_warn.get().lstrip("\u26a0 "):
                    log.warning("Low disk space: %s", warn)
                self.v_disk_warn.set(f"\u26a0 {warn}" if warn else "")
            else:
                self.v_disk_warn.set("")
            if (space.level != self._space.level) and self.book is not None:
                self._space = space
                self.home_tab.refresh()
            self._space = space
        finally:
            if again:
                self.after(10 * 60 * 1000, self._check_disk_space)
        return space

    def offer_clear_old_copies(self) -> None:
        """Clear the old copies TimeBooks kept next to the workbook, keeping the newest few: only when asked."""
        if self.book is None or self.book.path is None:
            return
        old = diskspace.old_copies(self.book.path, backup_dir=self.settings.backup_dir)
        filed = self._filed_invoices(days=0)   # receipts already answered (Done / Skipped), when room is short
        space = self._check_disk_space(again=False)
        if not old and not filed:
            messagebox.showinfo("Clear Old Copies", "There are no old copies next to the workbook to clear."
                                + (f"\n\n{diskspace.warning(space, paths.is_portable())}"
                                   if space.level in (diskspace.LOW, diskspace.CRITICAL) else ""), parent=self)
            return
        said = []
        if old:
            said.append(f"{len(old)} older cop{'ies' if len(old) != 1 else 'y'} of the workbook kept beside it "
                        f"({diskspace.fmt_size(diskspace.size_of(old))}; the newest {diskspace.KEEP_NEWEST} stay)")
        if filed:
            said.append(f"{len(filed)} receipt PDF{'s' if len(filed) != 1 else ''} already answered "
                        f"({diskspace.fmt_size(diskspace.size_of(filed))}; the sales are in the workbook)")
        if not messagebox.askyesno("Clear Old Copies", "These can be removed:\n\n- " + "\n- ".join(said)
                                   + "\n\nYour backups in the backup folder aren't touched. Remove them?",
                                   parent=self):
            return
        gone = diskspace.remove(old + filed)
        log.info("Cleared %s old copies next to %s", gone, self.book.path)
        self._check_disk_space(again=False)
        self.status(f"Removed {gone} old cop{'ies' if gone != 1 else 'y'}.")

    def _filed_invoices(self, days: int = invoice_import.KEEP_DAYS) -> list[Path]:
        """Receipt and invoice PDFs moved to Done / Skipped more than `days` ago (1.10)."""
        folders = {str(paths.receipt_inbox_dir()), self.settings.invoice_dir}
        return sorted({p for f in folders if f for p in invoice_import.old_filed(f, days)})

    def _clear_old_invoices(self) -> None:
        """At startup: Done / Skipped receipt PDFs older than 90 days go (the sales are in the workbook)."""
        old = self._filed_invoices()
        if old:
            log.info("Removed %s answered receipt PDFs older than %s days", diskspace.remove(old),
                     invoice_import.KEEP_DAYS)

    def setup_facts(self) -> setup_check.Facts:
        st = self.settings.data
        c = self.book.company if self.book is not None else Company()
        printer = st.get("receipt_printer") or ""
        sales_on = self.book is not None and c.use_sales
        windows = receipt_printer.available()
        clock = self.clock
        return setup_check.Facts(
            backup_warning=self.backup_warning() if self.book is not None else "",
            last_backup=st.get("last_backup", ""), sales_on=sales_on, windows=windows,
            printer_asked=st.get("timebooks_printer", ""),
            printer_state=self.timebooks_printer_state() if sales_on and windows else "unknown",
            popup_on=bool(st.get("receipt_popup")), receipt_printer=printer,
            receipt_printer_port=receipt_watch.printer_port(printer) if sales_on and printer else None,
            watch_error=self._receipt_watch_error, has_pin=security.has_pin(), has_question=security.has_recovery(),
            timeclock_on=self.book is not None and c.use_timecards, clock_on=c.clock_enabled,
            clock_address=f"{clock.host}:{clock.port}" if clock is not None and not clock.stopped else "",
            starts_with_windows=starts_with_windows() if startup_supported() else None,
            update_check=bool(st.get("update_check_on_start", True)),
            company_name=c.company_name if self.book is not None else "",
            company_address=(c.address1 or c.address2) if self.book is not None else "",
            payroll_on=self.book is not None and c.use_payroll,
            bank_filled=bool(c.bank_name and c.routing_number and c.account_number))

    def pc_notices(self) -> list[home.Item]:
        """Home's Reminders about this PC: the drive almost full, and the receipt pop-up not working (only while
        Sales is on and unlocked)."""
        out = []
        if self.book is not None and self.book.path is not None:
            warn = diskspace.warning(self._space, paths.is_portable())
            if warn:
                out.append(home.pc_notice(warn + " Open to clear old copies.", "disk",
                                          late=self._space.level == diskspace.CRITICAL, state=self._space.level))
        if self.book is not None and self.book.company.use_sales and not self.sales_tab.locked:
            st = self.settings.data
            printer = st.get("receipt_printer") or ""
            windows = receipt_printer.available()
            problem = setup_check.popup_problem(setup_check.Facts(
                sales_on=True, windows=windows, printer_asked=st.get("timebooks_printer", ""),
                printer_state=self.timebooks_printer_state() if windows else "unknown",
                popup_on=bool(st.get("receipt_popup")), receipt_printer=printer,
                receipt_printer_port=receipt_watch.printer_port(printer) if printer else None,
                watch_error=self._receipt_watch_error))
            if problem:
                out.append(home.pc_notice(problem, "popup", state=problem))
        return out

    def show_setup_checklist(self) -> None:
        """Settings > This computer > Setup Checklist…; a Fix… runs the Settings menu's step once it has closed."""
        step = SetupChecklistDialog(self, self).show()
        if step is None:
            return
        checks = {"autosave": self.v_autosave, "update_on_start": self.v_update_on_start,
                  "start_with_windows": self.v_start_with_windows}
        if step.check:   # a tick box that's off: Fix turns it on
            checks[step.key].set(True)
        self.run_setup_step(step)

    def _offer_setup_checklist(self) -> None:
        """Once on a new PC, after its first workbook is open: show the checklist so nothing is left unset."""
        st = self.settings.data
        if st.get("setup_checklist_shown") or self.book is None:
            return
        if app_busy(self):
            self.after(5000, self._offer_setup_checklist)
            return
        st["setup_checklist_shown"] = True
        self.settings.save()
        self.show_setup_checklist()

    # ----- the PIN's 20 minutes
    @property
    def pin_session_open(self) -> bool:
        return _time.monotonic() < self._pin_until

    def start_pin_session(self, entered_on) -> None:
        """The PIN was typed on a tab's lock screen: it's the same PIN for every tab, so they all open, and stay
        open on whichever tab for PIN_UNLOCK_SECONDS."""
        self._pin_until = _time.monotonic() + PIN_UNLOCK_SECONDS
        self._pin_warned = False
        for tab in sorted(self.lockable_tabs, key=lambda t: t is entered_on):   # its status message comes last
            if tab.locked:
                tab.unlock(quiet=tab is not entered_on)
        self._locks_changed()
        pending, self._after_pin = self._after_pin, None
        if pending is not None and not pending[0].locked:
            self.after_idle(pending[1])   # the Settings step that asked for the PIN

    def _pin_check(self) -> None:
        self._pin_job = self.after(10_000, self._pin_check)   # first: a failed lock is tried again
        open_tabs = [t for t in self.pin_tabs if not t.locked]
        left = self._pin_until - _time.monotonic()
        if open_tabs and left <= 0:
            if grab_open(self):
                return   # a window of ours is open over the tabs (they can't be used behind it): lock when it closes
            self.lock_pin_tabs()
            self.status(f"Locked tabs locked again: {PIN_UNLOCK_SECONDS // 60} minutes since the PIN was entered.")
        elif open_tabs and left <= 60 and not self._pin_warned:
            self._pin_warned = True
            self.status("Locked tabs lock again in 1 minute. Save what you're typing.")

    def lock_pin_tabs(self) -> None:
        self._pin_until = 0.0
        self._after_pin = None
        for tab in self.pin_tabs:
            tab.lock()
        current = self.nb.nametowidget(self.nb.select()) if self.nb.select() else None
        if current in self.pin_tabs:
            current.overlay.focus_pin()
        self._locks_changed()
        self.status("Locked tabs locked.")

    def change_pin(self) -> None:
        if not security.has_pin():
            messagebox.showinfo("Change PIN", "No PIN is set yet. Open the Employees tab to create one.",
                                parent=self)
            return
        if ChangePinDialog(self).show():
            self.status("PIN changed.")

    def change_security_question(self) -> None:
        if not security.has_pin():
            messagebox.showinfo("Change Security Question", "No PIN is set yet. Open the Employees tab to "
                                "create one.", parent=self)
            return
        if SecurityQuestionDialog(self).show():
            self.status("Security question saved.")

    def confirm_discard(self) -> bool:
        """True if it's OK to drop the current book (saved, discarded, or nothing to lose)."""
        self.commit_pending()
        if self.book is None or not self.book.dirty:
            return True
        if self.settings.data.get("autosave", True) and self.book.path is not None:
            self._autosave()   # saving automatically: save now instead of asking
            if not self.book.dirty:
                return True
        ans = messagebox.askyesnocancel(APP_NAME, "Save changes to the current workbook?", parent=self)
        if ans is None:
            return False
        if ans:
            return self.save()
        return True

    def _open_last(self) -> None:
        last = self.settings.last_workbook
        if last and Path(last).is_file():
            self.open_path(last, quiet_missing=True)

    def open_dialog(self) -> None:
        if not self.confirm_discard():
            return
        initial = Path(self.settings.last_workbook or paths.documents_dir())
        path = filedialog.askopenfilename(parent=self, title="Open time card workbook",
                                          initialdir=str(initial.parent if initial.suffix else initial),
                                          filetypes=[("Excel workbooks", "*.xlsx"), ("All files", "*.*")])
        if path:
            self.open_path(path, confirmed=True)

    def open_path(self, path: str | Path, quiet_missing: bool = False, confirmed: bool = False) -> bool:
        if not confirmed and not self.confirm_discard():
            return False
        path = Path(path)
        if not path.is_file():
            if not quiet_missing:
                messagebox.showerror(APP_NAME, f"File not found:\n{path}", parent=self)
            return False
        try:
            book = TimecardBook.load(path)
        except WorkbookError as exc:
            messagebox.showerror(APP_NAME, f"Could not open the workbook:\n{path}\n\n{exc}", parent=self)
            return False
        self.set_book(book)
        self.status(f"Opened {Path(path).name}")
        log.info("Opened %s", path)
        if self._check_other_copies(book):
            return True
        if book.from_newer_app:
            log.warning("Opened a workbook from a newer version (schema %s, saved by %s)",
                        book.schema_version, book.saved_by or "?")
            self.status("Saved by a newer version of TimeBooks: changes here can't be saved over it.", error=True)
            messagebox.showwarning(APP_NAME, book.newer_message() + "\n\nUntil then, anything you change here can "
                                   "only be kept with File > Save As (a separate copy).", parent=self)
        return True

    def _check_other_copies(self, book: TimecardBook) -> bool:
        """After opening: if the PC or USB copy of this workbook has work this one doesn't, say so and offer to open
        it or copy it over this one. True if another workbook was opened instead."""
        try:
            found = copies.other_copies(book.path, book.company)
        except OSError as exc:
            log.warning("Could not look for other copies of %s: %s", book.path, exc)
            return False
        ahead = [c for c in found if c.status in ("other_newer", "split")]
        if not ahead:
            if found:   # only older copies elsewhere: just mention it
                self.status(f"Opened {book.path.name}. The copy at {found[0].path.parent} is older than this one.")
            return False
        other = ahead[0]
        log.info("Other copy %s: %s", other.path, other.status)
        choice = OtherCopyDialog(self, book.path, other).show()
        if choice == "open":
            return self.open_path(other.path, confirmed=True)
        if choice == "copy":
            return self._copy_over(other.path, book.path)
        return False

    def _copy_over(self, newer: Path, target: Path) -> bool:
        """Replace `target` with the newer copy `newer` (target is backed up first) and open it."""
        dest, key = self.safety_copy_target(target)
        try:
            kept = backup.backup_workbook(target, dest, keep=self.backup_keep(), key=key)
            tmp = target.with_name(f".~{target.stem}-copy.xlsx")
            shutil.copy2(newer, tmp)
            os.replace(tmp, target)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"The newer copy couldn't be copied here:\n{exc}", parent=self)
            return False
        log.info("Copied %s over %s (kept %s)", newer, target, kept)
        self.book = None   # the open book was this file's old contents: nothing to save
        ok = self.open_path(target, confirmed=True)
        self.status(f"Copied the newer workbook here. The old one is kept in {kept.parent}.")
        return ok

    def year_end(self) -> None:
        if self.book is None:
            messagebox.showinfo("Year-End Checklist", "Open the year's workbook first.", parent=self)
            return
        self.commit_pending()
        step = YearEndDialog(self, self).show()
        if step == "reconcile":
            self.nb.select(self.accounts_tab)
        elif step == "close":
            self.nb.select(self.accounts_tab)
            if not self.accounts_tab.locked:
                self.accounts_tab.close_books()
        elif step == "statements":
            self.nb.select(self.employees_tab)
            self.status("Unlock the Employees tab, then click Export Annual Statements.")
        elif step == "next_year":
            self.new_year_workbook()
        elif step == "backup":
            if self.save():
                self.backup_now()

    def open_backup(self) -> None:
        BackupDialog(self, self).show()
        self._check_backup_health(again=False)

    def backup_warning(self) -> str:
        """A short warning about backups ("" when all is well, or no saved workbook is open)."""
        if self.book is None or self.book.path is None:
            return ""
        s = self.settings
        last = s.data.get("last_backup_iso", "")
        if not last and s.data.get("last_backup"):   # recorded before 1.6 as e.g. "2026-10-30 04:15 PM"
            try:
                last = datetime.strptime(s.data["last_backup"], "%Y-%m-%d %I:%M %p").isoformat()
            except (TypeError, ValueError):
                last = ""
        return backup.health(s.backup_dir, last, encrypted=bool(s.data.get("backup_encrypt")),
                             key_saved=self.saved_backup_key() is not None)

    def _check_backup_health(self, again: bool = True) -> None:
        """The status bar's backup notice (checked now, then every 30 minutes)."""
        warn = self.backup_warning()
        self.v_backup_warn.set(f"\u26a0 {warn} (click to fix)" if warn else "")
        if again:
            self.after(30 * 60 * 1000, self._check_backup_health)

    def restore_backup(self) -> None:
        self.commit_pending()
        src = RestoreDialog(self, self).show()
        if src is not None:
            self.restore_from(Path(src))

    def restore_from(self, src: Path) -> bool:
        """Bring back a backup: decrypt it if needed (asking for the backup password), check it opens, show what's in
        it, keep the workbook it replaces as a backup, then open it and bring back any missing receipts."""
        key, password = self.saved_backup_key(), ""
        while True:
            try:
                data = backup.restore_bytes(src, password, key)
                break
            except backup.BackupPasswordError as exc:
                password = simpledialog.askstring("Restore from Backup", f"{exc}\n\nBackup password:", show="\u2022",
                                                  parent=self)
                if not password:
                    return False
            except OSError as exc:
                messagebox.showerror("Restore from Backup", f"The backup couldn't be read:\n{exc}", parent=self)
                return False
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "backup.xlsx"
            probe.write_bytes(data)
            try:
                found = TimecardBook.load(probe)
            except WorkbookError as exc:
                messagebox.showerror("Restore from Backup", f"That backup isn't a workbook TimeBooks can open:\n{exc}",
                                     parent=self)
                return False
        stem = backup.backup_stem(src)
        target = self.book.path if self.book is not None and self.book.path and self.book.path.stem == stem else None
        if target is None:
            picked = filedialog.asksaveasfilename(parent=self, title="Restore the backup as", defaultextension=".xlsx",
                                                  initialdir=str(paths.documents_dir()), initialfile=f"{stem}.xlsx",
                                                  filetypes=[("Excel workbooks", "*.xlsx")])
            if not picked:
                return False
            target = Path(picked)
        c = found.company
        saved = f"Last saved {c.last_saved_at}" + (f" on {c.last_saved_on}" if c.last_saved_on else "") \
            if c.last_saved_at else ""
        summary = (f"{c.company_name or '(no company name)'}, {c.year}\n{saved}\n"
                   f"{len(found.employees)} people, {len(found.payroll)} checks, {len(found.expenses)} expenses")
        replace = (f"It replaces {target.name}; the current file is kept as a backup first." if target.exists()
                   else f"It will be saved as {target}.")
        if not messagebox.askyesno("Restore from Backup", f"Restore this backup?\n\n{summary}\n\n{replace}",
                                   parent=self):
            return False
        if target == (self.book.path if self.book is not None else None):
            if self.book.dirty and not self.save():   # unsaved edits go into the file kept as a backup below
                return False
            self._autosave_paused = True   # don't let a pending automatic save write the old book back
        elif not self.confirm_discard():
            return False
        kept = None
        try:
            if target.exists():
                dest, k = self.safety_copy_target(target)
                kept = backup.backup_workbook(target, dest, keep=self.backup_keep(), key=k)
            tmp = target.with_name(f".~{target.stem}-restore.xlsx")
            tmp.write_bytes(data)
            os.replace(tmp, target)
        except OSError as exc:
            self._autosave_paused = False
            messagebox.showerror("Restore from Backup", f"The backup couldn't be put in place:\n{exc}", parent=self)
            return False
        log.info("Restored %s to %s (kept %s)", src, target, kept)
        self.book = None   # what was open is now the kept copy
        if not self.open_path(target, confirmed=True):
            return False
        copied, failed = backup.restore_receipts(src.parent.parent, stem, target, password, key)
        note = f" {copied} receipt file(s) brought back." if copied else ""
        note += f" {failed} receipt(s) couldn't be opened." if failed else ""
        self.status(f"Restored {src.name}." + note
                    + (f" The replaced workbook is kept in {kept.parent}." if kept else ""))
        return True

    def new_year_workbook(self) -> None:
        self.commit_pending()
        res = NewYearDialog(self, self.book).show()
        if not res:
            return
        if not self.confirm_discard():
            return
        initial_dir = self.book.path.parent if (self.book and self.book.path) else paths.documents_dir()
        path = filedialog.asksaveasfilename(
            parent=self, title="Save new workbook as", defaultextension=".xlsx", initialdir=str(initial_dir),
            initialfile=paths.workbook_filename(res['name'], res['year']),
            filetypes=[("Excel workbooks", "*.xlsx")])
        if not path:
            return
        book = self.build_new_book(res, carry_from=self.book if res["carry"] else None)
        cleared = []
        if res["carry"] and self.book is not None and self.book.company.pay_period != book.company.pay_period:
            # a salary per pay period was set for the old schedule; it has to be re-entered for the new one
            for e in book.employees.values():
                if is_salaried(e) and calc.salary_is_per_period(e) and book.has_pay_rate(e.employee_id):
                    book.set_pay_rate(e.employee_id, ZERO)
                    cleared.append(e.full_name)
        try:
            book.save(path)
        except WorkbookError as exc:
            messagebox.showerror(APP_NAME, f"Could not save the new workbook:\n{exc}", parent=self)
            return
        self.set_book(book)
        self.status(f"Created {Path(path).name}")
        if cleared:
            messagebox.showinfo("New Year Workbook", f"The pay period changed to {book.company.pay_period}, so "
                                "these salaries per pay period were cleared and need to be set again on the "
                                "Employees tab:\n\n" + "\n".join(cleared), parent=self)

    @staticmethod
    def build_new_book(res: dict, carry_from: TimecardBook | None = None) -> TimecardBook:
        if carry_from is not None:
            company = dataclasses.replace(carry_from.company, company_name=res["name"], year=res["year"],
                                          pay_period=res["pay_period"], week_start=res["week_start"],
                                          workbook_id="", save_ids="", last_saved_on="", last_saved_at="")
        else:
            company = Company(company_name=res["name"], year=res["year"], pay_period=res["pay_period"],
                              week_start=res["week_start"])
        book = TimecardBook.new(company)
        if carry_from is not None:
            for emp in carry_from.employees.values():
                book.upsert_employee(dataclasses.replace(emp))
                if carry_from.has_pay_rate(emp.employee_id):
                    book.set_pay_rate(emp.employee_id, emp.pay_rate)
            # rent and subscriptions keep repeating in the new year; the owner's categories carry over too
            book.recurring = [dataclasses.replace(r) for r in carry_from.recurring]
            book.categories = list(carry_from.categories)
            book.logo_png, book.check_background = carry_from.logo_png, carry_from.check_background
            advances.carry_over(carry_from, book)   # what people still owe on cash advances
            book.vendors = {vid: dataclasses.replace(v) for vid, v in carry_from.vendors.items()}
            book.company.checks_account_id = carry_from.company.checks_account_id
            money.carry_over(carry_from, book)      # accounts at last year's closing balance, uncleared items
            assets.carry_over(carry_from, book)     # equipment still owned
        return book

    def save(self) -> bool:
        if self.book is None:
            return False
        self.commit_pending()
        if self.book.path is None:
            return self.save_as()
        if self.book.from_newer_app:
            messagebox.showwarning(APP_NAME, self.book.newer_message() + "\n\nTo keep your changes, use File > "
                                   "Save As to save a separate copy.", parent=self)
            return False
        ask = diskspace.before_save(self._check_disk_space(again=False))
        if ask and not messagebox.askyesno(APP_NAME, ask, parent=self):
            return False
        if self.book.changed_on_disk() and not messagebox.askyesno(
                APP_NAME, f"{self.book.path.name} was changed outside TimeBooks (for example in GridCraft) "
                "since it was opened here.\n\nSaving replaces those changes with what is shown in TimeBooks. "
                "To keep them instead, choose No and open the workbook again.\n\nReplace the file?", parent=self):
            return False
        try:
            p = self.book.save()
        except WorkbookError as exc:
            messagebox.showerror(APP_NAME, f"Could not save the workbook.\n\n{exc}\n\nIf it is open in GridCraft, "
                                 "close it there and try again.", parent=self)
            return False
        self._autosave_paused = self._autosave_failed = False
        self.update_title()
        self.status(f"Saved {p.name}")
        self.auto_backup()
        return True

    def auto_backup(self) -> None:
        """Back up after a save when the user turned that on; never blocks saving."""
        self._unbacked_autosave = False
        if self.settings.data.get("backup_on_save") and self.settings.backup_dir:
            self.backup_now(quiet=True)

    def backup_now(self, quiet: bool = False) -> Path | None:
        if self.book is None or self.book.path is None:
            if not quiet:
                messagebox.showinfo("Backup", "Save the workbook first.", parent=self)
            return None
        dest = self.settings.backup_dir
        if not dest:
            if not quiet:
                messagebox.showinfo("Backup", "Choose a backup folder first.", parent=self)
            return None
        key = self.backup_key()
        if self.settings.data.get("backup_encrypt") and key is None:
            msg = ("Backup skipped: backups are encrypted, but the backup password isn't saved on this computer. "
                   "Enter it in File > Backup.")
            self.status(msg, error=True)
            if not quiet:
                messagebox.showwarning("Backup", msg, parent=self)
            return None
        try:
            copy = backup.backup_workbook(self.book.path, dest, self.backup_keep(), key=key)
        except OSError as exc:
            log.warning("Backup failed: %s", exc)
            msg = (f"Backup skipped: {dest} is not available. Is Google Drive (or the backup drive) connected?"
                   if not Path(dest).is_dir() else f"Backup failed: {exc}")
            self.status(msg, error=True)
            if not quiet:
                messagebox.showwarning("Backup", msg, parent=self)
            return None
        try:
            backup.backup_receipts(self.book.path, dest, key)   # receipt files live next to the workbook, not in it
        except OSError as exc:
            log.warning("Receipt backup incomplete: %s", exc)
        self.settings.data["last_backup"] = datetime.now().strftime("%Y-%m-%d %I:%M %p")
        self.settings.data["last_backup_iso"] = datetime.now().isoformat(timespec="seconds")
        self.settings.save()
        self.status("Saved and backed up.")
        self._check_backup_health(again=False)
        return copy

    def save_as(self) -> bool:
        if self.book is None:
            return False
        self.commit_pending()
        c = self.book.company
        initial_dir = self.book.path.parent if self.book.path else paths.documents_dir()
        path = filedialog.asksaveasfilename(
            parent=self, title="Save workbook as", defaultextension=".xlsx", initialdir=str(initial_dir),
            initialfile=self.book.path.name if self.book.path else
            paths.workbook_filename(c.company_name, c.year),
            filetypes=[("Excel workbooks", "*.xlsx")])
        if not path:
            return False
        try:
            p = self.book.save(path)
        except WorkbookError as exc:
            messagebox.showerror(APP_NAME, f"Could not save the workbook.\n\n{exc}", parent=self)
            return False
        self.settings.add_recent(Path(p))
        self._rebuild_recent()
        self.update_title()
        self.status(f"Saved {p.name}")
        self.auto_backup()
        return True

    def open_in_gridcraft(self) -> None:
        if self.book is None:
            return
        if not self.save():
            return
        path = str(self.book.path)
        try:
            if GRIDCRAFT_EXE.is_file():
                subprocess.Popen([str(GRIDCRAFT_EXE), path], close_fds=True)
            else:
                os.startfile(path)  # type: ignore[attr-defined]
            self.status("Opened in GridCraft. Close it there before saving again from TimeBooks.")
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not launch GridCraft:\n{exc}", parent=self)

    def output_dir(self) -> Path | None:
        if self.book is None:
            return None
        if self.book.path is None:
            if not messagebox.askyesno(APP_NAME, "Save the workbook first? PDFs are saved next to it.", parent=self):
                return None
            if not self.save_as():
                return None
        d = paths.kept_folder(Path(self.book.path).parent, OUTPUT_DIR_NAME, OLD_OUTPUT_DIR_NAME)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def output_path(self, filename: str) -> Path | None:
        d = self.output_dir()
        if d is None:
            return None
        p = d / safe_filename(filename)
        if p.exists():
            try:
                with open(p, "ab"):
                    pass
            except OSError:  # open in a PDF viewer -> pick a new name
                stem, n = p.stem, 2
                while (d / f"{stem} ({n}).pdf").exists():
                    n += 1
                p = d / f"{stem} ({n}){p.suffix}"
        return p

    def open_output_folder(self) -> None:
        d = self.output_dir()
        if d is not None:
            open_file(d)

    def ask_start_position(self, count: int | None) -> int | None:
        """Which slot (1 top, 2 middle, 3 bottom) on the first 3-per-page check sheet to start at."""
        return StartPositionDialog(self, count).show()

    def goto_timecard(self, eid: str, d: date) -> None:
        emp = self.book.employees.get(eid) if self.book else None
        if emp is None or not emp.active:
            self.timecard_tab.show(eid, d)   # only reports that former team members aren't shown
            return
        self.nb.select(self.timecard_tab)
        self.timecard_tab.show(eid, d)

    def about(self) -> None:
        messagebox.showinfo(f"About {APP_NAME}",
                            f"{APP_NAME} {__version__}\n\nEmployee time cards, yearly time log, payroll and check "
                            f"printing.\nData is stored in an .xlsx workbook you can open in GridCraft.\n\n"
                            f"The PIN locks pay rates, bank numbers and settings inside this app. It doesn't lock "
                            f"the workbook file itself: keep the computer behind its Windows sign-in (and "
                            f"BitLocker on a laptop) and keep backups somewhere private.\n\n"
                            f"Settings and log: {SETTINGS_DIR}", parent=self)

    # ----- updates
    def _toggle_update_on_start(self) -> None:
        self.settings.data["update_check_on_start"] = bool(self.v_update_on_start.get())
        self.settings.save()

    def _startup_update_check(self) -> None:
        d = self.settings.data
        if not d.get("update_check_on_start", True) or d.get("last_update_check") == date.today().isoformat():
            return
        if grab_open(self):   # a dialog (e.g. PIN) or a dropped-down list is open: try again shortly
            self.after(30_000, self._startup_update_check)
            return
        self.check_for_updates(quiet=True)

    def check_for_updates(self, quiet: bool = False) -> None:
        """Ask GitHub for a newer release in the background. quiet=True (startup) only speaks up when there
        is a new version the user hasn't skipped; failures are just logged."""
        if self._update_thread is not None and self._update_thread.is_alive():
            return
        result: dict = {}

        def work() -> None:
            try:
                result["info"] = updates.check(__version__)
            except updates.UpdateError as exc:
                result["error"] = exc
            except Exception as exc:  # noqa: BLE001 - never let the check break the app
                log.exception("Update check failed")
                result["error"] = updates.UpdateError(f"The update check failed: {exc}")

        def poll() -> None:
            if self._update_thread.is_alive():
                self.after(200, poll)
                return
            self.settings.data["last_update_check"] = date.today().isoformat()
            self.settings.save()
            if "error" in result:
                log.info("Update check: %s", result["error"])
                if not quiet:
                    self.status("Update check failed.")
                    messagebox.showwarning("Check for Updates", str(result["error"]), parent=self)
                return
            info = result["info"]
            if info is None:
                if not quiet:
                    self.status("No updates available.")
                    messagebox.showinfo("Check for Updates", f"You have the latest version of {APP_NAME} "
                                        f"({__version__}).", parent=self)
                return
            if quiet and self.settings.data.get("skip_version") == info.version:
                return
            self.status(f"Version {info.version} is available.")
            choice = UpdateDialog(self, info).show()
            if choice == "skip":
                self.settings.data["skip_version"] = info.version
                self.settings.save()
            elif choice == "install":
                self.install_update(info)

        if not quiet:
            self.status("Checking for updates…")
        self._update_thread = threading.Thread(target=work, daemon=True)
        self._update_thread.start()
        self.after(200, poll)

    def install_update(self, info: updates.ReleaseInfo) -> None:
        if not getattr(sys, "frozen", False):
            messagebox.showinfo("Update", f"This copy is running from the source code, so it can't update "
                                f"itself. Use git pull to get version {info.version}, or download the installer "
                                f"from the releases page.", parent=self)
            return
        if not info.setup_url:
            if messagebox.askyesno("Update", f"Version {info.version} has no installer attached yet. Open the "
                                   f"releases page?", parent=self):
                webbrowser.open(info.page_url)
            return
        if not self.confirm_discard():
            return
        # Portable copies keep the download on their own drive; installed copies use the temp folder.
        dest = (paths.portable_data_dir() / "Updates" if paths.is_portable()
                else Path(tempfile.gettempdir()) / "TimeBooks-Update")
        for old in dest.glob("TimeBooks-Setup-*.exe") if dest.is_dir() else ():
            old.unlink(missing_ok=True)
        setup = DownloadDialog(self, info, dest).show()
        if setup is None:
            self.status("Update cancelled.")
            return
        self._backup_before_update(info.version)
        try:
            subprocess.Popen([str(setup), "--update", sys.executable, "--wait-pid", str(os.getpid()),
                              "--from-version", __version__], cwd=str(setup.parent))
        except OSError as exc:
            messagebox.showerror("Update", f"Could not start the installer:\n{exc}", parent=self)
            return
        log.info("Starting update to %s; closing.", info.version)
        self._close()

    def _backup_before_update(self, version: str) -> Path | None:
        """A copy of the open workbook named "<workbook> before update to X.Y.Z" (1.10), through the normal backup:
        to the backup folder (encrypted when backups are), else beside the workbook. Go Back offers it."""
        if self.book is None or self.book.path is None:
            return None
        dest, key = self.safety_copy_target(Path(self.book.path))
        try:
            copy = backup.before_update(self.book.path, dest, version, key=key)
        except OSError as exc:
            log.warning("No copy of the workbook before updating: %s", exc)
            return None
        log.info("Copied the workbook before updating to %s: %s", version, copy)
        return copy

    def go_back(self) -> None:
        """Help > Go Back to the Previous Version… (and Settings > This computer): put back the program the last
        update replaced (previous_version.py). The workbooks stay as they are."""
        folder = Path(sys.executable).resolve().parent
        portable = paths.is_portable()
        version = previous_version.available(folder, portable) if getattr(sys, "frozen", False) else None
        if version is None:
            messagebox.showinfo("Go Back", "There's no previous version kept on this computer.\n\nTimeBooks keeps "
                                "the version an update replaced (from 1.10 on) when there's room on the drive. To "
                                "go back by hand, reinstall that version from the GitHub releases page.", parent=self)
            return
        old = f"version {version}" if version else "the previous version"
        copy = None
        if self.book is not None and self.book.path is not None:
            dest, _key = self.safety_copy_target(Path(self.book.path))
            copy = backup.before_update_copy(self.book.path, dest, self.book.path.parent)
        msg = (f"Go back from {APP_NAME} {__version__} to {old}?\n\nTimeBooks closes, puts the previous version "
               "back and opens again. Your workbooks, PIN and settings stay as they are.\n\nA workbook saved by "
               f"{__version__} can be opened by the older version but not saved there (it would lose what's new).")
        if copy is not None:
            msg += (f"\n\nThe copy of this workbook from just before the update is kept here:\n{copy}\nIf you "
                    "need it in the older version: " + (
                        "File > Restore from Backup, then choose that file." if copy.suffix == backup.ENCRYPTED_SUFFIX
                        else "open that file with File > Open."))
        if not messagebox.askyesno("Go Back", msg, parent=self) or not self.confirm_discard():
            return
        try:
            helper = previous_version.stage_helper(folder)
            subprocess.Popen([str(helper), previous_version.GO_BACK_FLAG, str(folder), "--wait-pid",
                              str(os.getpid())], cwd=str(helper.parent), env=previous_version.own_env())
        except OSError as exc:
            messagebox.showerror("Go Back", f"Couldn't start going back:\n{exc}", parent=self)
            return
        self.settings.data["skip_version"] = __version__   # the older version mustn't offer this one again at once
        log.info("Going back to %s; closing.", old)
        self._close()

    def _tidy_update_files(self) -> None:
        """After an update: the installer it downloaded (57 MB on a 124 MB flash drive on 12/7) and copies left by
        Go Back are removed once this version is running."""
        previous_version.clear_helpers()
        if not paths.is_portable():
            return
        folder = paths.portable_data_dir() / "Updates"
        for old in folder.glob("TimeBooks-Setup-*.exe") if folder.is_dir() else ():
            ver = old.stem.removeprefix("TimeBooks-Setup-")
            if not updates.is_newer(ver, __version__):   # this version or older: it was installed (or skipped)
                try:
                    old.unlink()
                    log.info("Removed the update installer %s", old.name)
                except OSError as exc:
                    log.warning("Could not remove %s: %s", old, exc)

    # ----- receipt pop-up (Sales tab > Receipt Pop-up…)
    def start_receipt_watch(self) -> None:
        """(Re)start watching the receipt printer per this PC's settings; stop when it's off. Receipts noticed by a
        watcher that's being replaced are dropped with it: they belong to the old setting. The TimeBooks printer's
        inbox is (re)started too."""
        if self._receipt_watch is not None:
            self._receipt_watch.stop()
            self._receipt_watch = None
        self._receipt_jobs = queue.Queue()   # a stopped watcher still holding the old queue can't reach the new one
        self._receipt_pending = 0
        self._receipt_watch_error = ""
        self._start_inbox()
        printer = self.settings.data.get("receipt_printer") or ""
        if self.settings.data.get("receipt_popup") and printer and receipt_watch.available():
            # a job arrives as a PrintJob, a printer that can't be watched (or stopped) as its message (str)
            self._receipt_watch = receipt_watch.PrinterWatch(printer, self._receipt_jobs.put, self._receipt_jobs.put)
            self._receipt_watch.start()
        # 12/5: the pop-up was off on the shop PC and nothing said so; say what's on every time it (re)starts
        log.info("Receipt pop-up %s; TimeBooks printer %s", f"on: watching {printer}" if self._receipt_watch
                 else "off on this PC", f"on: {self._inbox.folder}" if self._inbox else "not set up on this PC")
        if hasattr(self, "sales_tab"):
            self.sales_tab.show_receipt_state(printer if self._receipt_watch else "", self._inbox is not None)
        self._schedule_receipt_poll()

    def _schedule_receipt_poll(self, delay_ms: int = RECEIPT_POLL_MS) -> None:
        if self._receipt_job is None and (self._receipt_watch is not None or self._inbox is not None
                                          or self._receipt_pending or self._inbox_ask or self._inbox_busy):
            try:
                self._receipt_job = self.after(delay_ms, self._receipt_poll)
            except tk.TclError:   # the app is closing
                pass

    def _receipt_poll(self) -> None:
        """Runs on Tk's thread: take what the watcher and the TimeBooks printer's inbox saw and, while the app isn't
        waiting on the user for something else, ask about one receipt at a time (the TimeBooks printer's first: they
        come filled in). Always reschedules itself while there's a watcher, an inbox or a receipt left, whatever a
        pop-up does. It's rescheduled before a pop-up opens, so receipts printed to the TimeBooks printer still reach
        paper while the pop-up waits for an answer; the next pop-up waits for that one."""
        self._receipt_job = None
        asking = failed = False
        try:
            while True:
                try:
                    item = self._receipt_jobs.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, str):   # the printer can't be watched (any more)
                    self._receipt_watch = None
                    self._receipt_watch_error = item
                    if self.book is not None:
                        self.home_tab.refresh()   # Home says so too (1.10): the 12/5 pop-up was off with no word
                    self.sales_tab.show_receipt_state("", self._inbox is not None)
                    self.status(f"Receipt pop-up: {item} Check Sales > Receipt Pop-up.", error=True)
                elif self._is_forwarded(item):   # a receipt TimeBooks printed itself: it's asked about from the inbox
                    continue
                elif self.book is not None and self.book.company.use_sales:
                    self._receipt_pending += 1
            self._inbox_step()
            if self._asking:
                # another receipt came in while one is being asked about: never queue it silently (1.10)
                waiting = self._receipt_pending + len(self._inbox_ask) + len(self._inbox_busy)
                popup = self.sales_tab.popup
                if popup is not None and waiting != popup.waiting:
                    popup.set_waiting(waiting)
                return
            if app_busy(self):
                return
            popup = bool(self.settings.data.get("receipt_popup"))
            inbox_next = bool(self._inbox_ask) and (self.book is not None or not popup)
            if inbox_next or self._receipt_pending:
                self._asking = asking = True
                self._schedule_receipt_poll()   # keep printing while the pop-up waits
                if inbox_next:
                    self._ask_inbox(self._inbox_ask.pop(0))
                else:
                    self._receipt_pending -= 1
                    self.sales_tab.receipt_printed()
        except Exception as exc:  # noqa: BLE001 - one bad pop-up must not end the pop-up for the rest of the day
            if isinstance(exc, tk.TclError) and not self._alive():   # the app is closing
                return
            failed = True
            log.exception("Receipt pop-up failed")
            self.status("Receipt pop-up: something went wrong; see the log. The next receipt will ask again.",
                        error=True)
            self.after(4000, lambda e=sys.exc_info(): self.offer_report(e[0], e[2]))
        finally:
            if asking:
                self._asking = False
            # after a failure wait a while: on 12/17 and 12/18 the same error came back every 0.3 s
            self._schedule_receipt_poll(RECEIPT_RETRY_MS if failed else RECEIPT_POLL_MS)

    def _alive(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    # ----- the TimeBooks printer (1.8; receipt_printer.py, receipt_inbox.py)
    def timebooks_printer_state(self) -> str:
        """"ok", "missing", "moved" or "unknown": see receipt_printer.setup_state."""
        return receipt_printer.setup_state(receipt_watch.printer_port(receipt_printer.PRINTER_NAME),
                                           paths.receipt_inbox_dir() / receipt_inbox.INCOMING)

    def _start_inbox(self) -> None:
        """Pick up receipts printed to the TimeBooks printer once it's set up on this PC. Ones left from last time
        carry on: "waiting" ones are printed (they never reached paper), "printed" ones are asked about."""
        self._inbox = None
        self._inbox_failed.clear()
        self._inbox_ask.clear()
        if self.settings.data.get("timebooks_printer") != "done" or not receipt_printer.available():
            return
        if not self.settings.data.get("invoice_dir"):
            # set up before 1.10: the invoice folder was still Downloads, where no invoice is saved; use the printer's
            self.settings.invoice_dir = paths.receipt_inbox_dir()
            self.settings.save()
        self._inbox = receipt_inbox.Inbox(paths.receipt_inbox_dir())
        # the one being asked about now (setup can finish under its pop-up) mustn't be asked about twice
        self._inbox_ask.extend(p for p in self._inbox.files(receipt_inbox.PRINTED) if p != self._inbox_current)
        for path in self._inbox.files(receipt_inbox.WAITING):
            self._forward(path)

    def _is_forwarded(self, job: receipt_watch.PrintJob) -> bool:
        """A job on the receipt printer that TimeBooks printed itself. Windows names it as it's added; an unnamed
        one while TimeBooks is printing (or just after) is taken to be ours rather than ask twice."""
        if job.document == receipt_printer.DOC_NAME:
            return True
        return not job.document and (bool(self._inbox_busy) or _time.monotonic() < self._forward_until)

    def _forward(self, path: Path) -> None:
        """Print a receipt from the inbox on the receipt printer, on a thread (it takes a few seconds); the result
        comes back through _inbox_results."""
        if path in self._inbox_busy or path in self._inbox_failed:
            return
        printer = self.settings.data.get("receipt_printer") or ""
        if not printer or printer.lower() == receipt_printer.PRINTER_NAME.lower():
            self._inbox_failed.add(path)
            self.status("A receipt came in on the TimeBooks printer, but there's no receipt printer to print it on. "
                        "Pick it in Sales > Receipt Pop-up.", error=True)
            return
        self._inbox_busy.add(path)
        # one queue for good: a receipt that reached paper must be marked printed even if the settings changed
        # meanwhile, or it would print again
        results = self._inbox_results

        def run() -> None:
            try:
                receipt_printer.print_pdf(path, printer)
                results.put((path, None))
            except receipt_printer.PrintError as exc:
                log.warning('Receipt "%s" didn\'t print on "%s": %s', path.name, printer, exc)
                results.put((path, str(exc)))
            except Exception:  # noqa: BLE001 - say so in the window, don't die quietly on a thread
                log.exception('Printing receipt "%s" failed', path.name)
                results.put((path, "something went wrong; see the log."))

        threading.Thread(target=run, name="receipt-print", daemon=True).start()

    def _inbox_step(self) -> None:
        """Take what the printing thread finished and any receipt just printed to the TimeBooks printer."""
        while True:
            try:
                path, err = self._inbox_results.get_nowait()
            except queue.Empty:
                break
            self._inbox_busy.discard(path)
            self._forward_until = _time.monotonic() + 5
            if err:
                self._inbox_failed.add(path)
                self.status(f"A receipt didn't print: {err} TimeBooks tries again when it next opens.", error=True)
                continue
            printed = receipt_inbox.Inbox.mark(path, receipt_inbox.PRINTED)
            if printed is None:
                log.warning('Receipt "%s" printed but stays marked waiting: it may print again next time', path.name)
            self._inbox_ask.append(printed or path)
        if self._inbox is not None:
            path = self._inbox.take_incoming()
            if path is not None:
                self._forward(path)

    def _ask_inbox(self, path: Path) -> None:
        """"Save this sale?" for a receipt that's on paper, filled in from it; moved to Done or Skipped once
        answered (1.10: kept for 90 days, no longer deleted)."""
        book = self.book
        folders = [str(paths.receipt_inbox_dir())]
        if not self.settings.data.get("receipt_popup") or book is None or not book.company.use_sales:
            invoice_import.file_away(path, folders, saved=False)   # on paper already, and nobody asked for it
            log.info('Receipt "%s" moved to Skipped: the receipt pop-up is off', path.name)
            return
        self._inbox_current = path
        try:
            outcome = self.sales_tab.receipt_printed(path)
        finally:
            self._inbox_current = None
        if outcome == "closed":   # the workbook was closed while asking: ask again with the next one
            self._inbox_ask.append(path)
        elif outcome == "wrong_year":
            receipt_inbox.Inbox.mark(path, receipt_inbox.KEPT)
        else:
            moved = invoice_import.file_away(path, folders, saved=outcome == "saved")
            if moved is not None:
                log.info('Receipt "%s" moved to %s', path.name, moved.parent.name)
            else:
                receipt_inbox.Inbox.remove(path)   # couldn't be moved: never asked about twice

    def _offer_timebooks_printer(self) -> None:
        """Once per PC: offer to set up the TimeBooks printer, and to set it up again when it has gone or moved (a
        portable drive with a new letter). Only with the Sales tab on; "no" isn't asked again."""
        book = self.book
        if (not receipt_printer.available() or book is None or not book.company.use_sales
                or self._printer_setup is not None):
            return
        st = self.settings.data
        asked = st.get("timebooks_printer", "")
        if asked == "declined":
            return
        if app_busy(self):
            self.after(5000, self._offer_timebooks_printer)
            return
        state = self.timebooks_printer_state()
        if state == "unknown":
            return
        if state == "ok":
            if asked != "done":   # set up by hand, or on another day
                st["timebooks_printer"] = "done"
                self.settings.save()
                self.start_receipt_watch()
            return
        if asked == "done":
            question = ("The TimeBooks printer still saves receipts to its old folder (did the drive letter change?)."
                        if state == "moved" else "The TimeBooks printer isn't on this PC any more.")
            question += "\n\nSet it up again now? Windows will ask for an administrator's OK."
        else:
            question = ("New: TimeBooks can fill in \"Save this sale?\" by itself. Print receipts to a printer "
                        f"called \"{receipt_printer.PRINTER_NAME}\": TimeBooks reads each one, prints it on your "
                        "receipt printer, and asks \"Save this sale?\" with the figures filled in.\n\n"
                        "Set up that printer on this PC now? Windows will ask for an administrator's OK. You can "
                        "also do it later in Sales > Receipt Pop-up.")
        if messagebox.askyesno("TimeBooks printer", question, parent=self):
            self.setup_timebooks_printer(on_done=self._printer_ready)
            return
        st["timebooks_printer"] = "declined"
        self.settings.save()
        self.start_receipt_watch()
        self.status("You can set up the TimeBooks printer any time in Sales > Receipt Pop-up.")

    def setup_timebooks_printer(self, parent: tk.Misc | None = None,
                                on_done: Callable[[bool], None] | None = None) -> None:
        """Add (or fix) the TimeBooks printer: a copy of TimeBooks started with an administrator's OK does it through
        Windows' printer functions (receipt_printer.run_setup_elevated; no PowerShell since 1.10), on a thread so the
        window keeps drawing while Windows asks. on_done(True / False) runs on Tk's thread when it's over."""
        if self._printer_setup is not None:
            self.status("The TimeBooks printer is being set up already.")
            return
        folder = paths.receipt_inbox_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("TimeBooks printer", f"Couldn't make the folder for receipts:\n{folder}\n\n{exc}",
                                 parent=parent or self)
            return
        result = folder / receipt_printer.RESULT_NAME
        receipt_inbox.Inbox.remove(result)
        incoming = folder / receipt_inbox.INCOMING
        why = receipt_printer.check_setup_paths(incoming, result)
        if why is not None:
            messagebox.showerror("TimeBooks printer", f"The TimeBooks printer can't be set up here.\n\n{why}",
                                 parent=parent or self)
            return
        try:
            hwnd = int(self.wm_frame(), 16)
        except (tk.TclError, ValueError):
            hwnd = None
        q: queue.Queue = queue.Queue()
        self._printer_setup = q

        def run() -> None:
            try:
                q.put(("code", receipt_printer.run_setup_elevated(incoming, result, hwnd)))
            except OSError as exc:
                q.put(("error", str(exc)))
            except Exception:  # noqa: BLE001 - say so in the window, don't die quietly on a thread
                log.exception("Setting up the TimeBooks printer failed")
                q.put(("error", "Something went wrong; see the log."))

        threading.Thread(target=run, name="printer-setup", daemon=True).start()
        self.status("Setting up the TimeBooks printer. Windows will ask for an administrator's OK…")
        self.after(300, lambda: self._printer_setup_poll(parent or self, result, on_done))

    def _printer_setup_poll(self, parent: tk.Misc, result: Path, on_done: Callable[[bool], None] | None) -> None:
        q = self._printer_setup
        if q is None:
            return
        try:
            kind, value = q.get_nowait()
        except queue.Empty:
            self.after(300, lambda: self._printer_setup_poll(parent, result, on_done))
            return
        self._printer_setup = None
        try:
            said = result.read_text(encoding="utf-8-sig").strip()
        except OSError:
            said = ""
        receipt_inbox.Inbox.remove(result)
        ok = False
        if kind == "code" and value is None:
            self.status("The TimeBooks printer wasn't set up: the administrator's OK was cancelled.")
        elif kind == "code" and value == 0 and self.timebooks_printer_state() == "ok":
            ok = True
            self.settings.data["timebooks_printer"] = "done"
            # saved invoices (Edge's Ctrl+S) go beside the printer's receipts, so the pop-up finds them (1.10; it
            # defaulted to Downloads, where no invoice was ever saved)
            # one the owner chose stays
            if self._default_invoice_dir():
                self.settings.invoice_dir = paths.receipt_inbox_dir()
            self.settings.save()
            self.start_receipt_watch()
            log.info("TimeBooks printer set up, saving to %s", paths.receipt_inbox_dir())
            self.status(f"The TimeBooks printer is ready: print receipts to \"{receipt_printer.PRINTER_NAME}\".")
        else:
            why = value if kind == "error" else (said if said and said != "OK" else "Windows didn't add it.")
            log.warning("TimeBooks printer setup failed: %s", why)
            try:
                top = parent if parent.winfo_exists() else self
            except tk.TclError:
                top = self
            messagebox.showerror("TimeBooks printer", f"The TimeBooks printer wasn't set up.\n\n{why}", parent=top)
        if on_done is not None:
            on_done(ok)

    def _default_invoice_dir(self) -> bool:
        """Whether the invoice folder is still the default (Downloads) or is gone (a drive with a new letter)."""
        folder = Path(self.settings.invoice_dir)
        return (not self.settings.data.get("invoice_dir") or folder == Path(paths.downloads_dir())
                or not folder.is_dir())

    def _printer_ready(self, ok: bool) -> None:
        """After the first-time setup: say how it works, then check which printer receipts go on to."""
        if not ok:
            return
        messagebox.showinfo(
            "TimeBooks printer", f"The TimeBooks printer is ready.\n\nIn Edge, print receipts to "
            f"\"{receipt_printer.PRINTER_NAME}\". TimeBooks prints each one on your receipt printer and asks "
            "\"Save this sale?\" with the figures filled in. If TimeBooks is closed, the receipt prints when it "
            "next opens.\n\nNext, check the receipt printer TimeBooks prints them on.", parent=self)
        # the pop-up goes on here, not only in the Receipt Pop-up dialog: that can be cancelled, or not open at all
        # with Sales locked, and with the pop-up off every receipt from the TimeBooks printer would go unasked
        self.settings.data["receipt_popup"] = True
        self.settings.save()
        self.start_receipt_watch()
        if self.sales_tab.locked:
            messagebox.showinfo("TimeBooks printer", "The Sales tab is locked. Unlock it and check the receipt "
                                "printer under Sales > Receipt Pop-up.", parent=self)
        else:
            self.sales_tab.receipt_settings(turn_on=True)

    def exit(self) -> None:
        if not self.confirm_discard():
            return
        self._close()

    def _close(self) -> None:
        """Remember the window state and close (the caller has already dealt with unsaved changes)."""
        self.closing = True   # a receipt pop-up still open wasn't answered: its receipt is asked about next time
        if self._receipt_watch is not None:
            self._receipt_watch.stop()
            self._receipt_watch = None
        if self.clock is not None:
            self.clock.stop()
            self.clock = None
        self._backup_after_autosaves()
        try:
            zoomed = self.state() == "zoomed"
            self.settings.data["zoomed"] = zoomed
            if not zoomed:
                self.settings.data["geometry"] = self.geometry()
            if self.book is not None and self.book.path is not None:
                self.settings.last_workbook = self.book.path
            self.settings.save()
        except tk.TclError:
            pass
        self.destroy()


def _enable_dpi_awareness() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001 - best effort only
            pass


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == receipt_printer.SETUP_FLAG:
        # the copy started with an administrator's OK to set up the TimeBooks printer: that, and nothing else
        return receipt_printer.setup_main(argv[1:])
    if argv and argv[0] == previous_version.GO_BACK_FLAG:
        # the temporary copy that puts the previous version back once TimeBooks has closed (Help > Go Back)
        return previous_version.go_back_main(argv[1:])
    setup_logging()
    _enable_dpi_awareness()
    app = App(load_last=not argv)
    if argv and argv[0].lower().endswith(".xlsx"):
        app.after(50, lambda: app.open_path(argv[0]))
    app.mainloop()
    return 0
