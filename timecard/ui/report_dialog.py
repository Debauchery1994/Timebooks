"""Help > Report a Problem… (1.10; problem_report.py has the rules): says in plain words what's in the report folder,
asks for one line about what went wrong, and offers Report to Claude and Report on GitHub."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from .. import problem_report as pr
from .common import ModalDialog, scaled


class ReportDialog(ModalDialog):
    """result = ("claude" | "github", what the person typed)."""

    def __init__(self, master, folder: Path, rid: str, claude_ok: bool, error: str = ""):
        self.folder, self.rid, self.claude_ok, self.error = folder, rid, claude_ok, error
        super().__init__(master, "Report a Problem")

    def body(self, f):
        wrap = scaled(480)
        ttk.Label(f, text=f"Report {self.rid}", style="Bold.TLabel").pack(anchor="w")
        if self.error:
            ttk.Label(f, text=f"TimeBooks hit an error it didn't expect ({self.error}).", wraplength=wrap).pack(
                anchor="w", pady=(4, 0))
        ttk.Label(f, text="What went wrong? (one line, e.g. \"the pop-up didn't show\")").pack(anchor="w",
                                                                                              pady=(10, 2))
        self.e_what = ttk.Entry(f, width=60)
        self.e_what.pack(anchor="w", fill="x")
        ttk.Label(f, text=(
            f"TimeBooks put three files in a new folder:\n{self.folder}\n\n"
            f"• {pr.REPORT_MD}: the TimeBooks and Windows versions, the text size, which features are on, the "
            "printer and receipt pop-up setup, the setup checklist, the workbook's size and the free space on its "
            "drive.\n"
            f"• {pr.LOG_TXT} and {pr.UPDATE_TXT}: the last part of TimeBooks' log and of the update log.\n\n"
            "Names, amounts, pay, bank and tax ID numbers and your PIN are taken out. Your workbooks, settings and "
            "receipts aren't in it, and nothing is sent until you press Enter in Claude or Submit on GitHub."),
            wraplength=wrap, justify="left").pack(anchor="w", pady=(10, 0))
        if not self.claude_ok:
            ttk.Label(f, text="The Claude app isn't on this PC (or not signed in), so Report on GitHub is the way "
                      "to send this from here.", style="Muted.TLabel", wraplength=wrap).pack(anchor="w",
                                                                                         pady=(8, 0))
        return self.e_what

    def buttons(self, frame) -> None:
        ttk.Button(frame, text="Cancel", command=self.cancel).pack(side="right")
        order = [("Report to Claude", "claude"), ("Report on GitHub", "github")]
        if not self.claude_ok:
            order.reverse()   # the one that works here comes first
        for i, (text, how) in enumerate(reversed(order)):
            ttk.Button(frame, text=text, style="Accent.TButton" if i == len(order) - 1 else "TButton",
                       command=lambda h=how: self._go(h)).pack(side="right", padx=(0, 8))

    def _go(self, how: str) -> None:
        if how == "github" and not messagebox.askokcancel(
                "Report on GitHub", pr.GITHUB_WARNING + "\n\nOnly the report (with names and numbers taken out) goes "
                "on the page. You attach the log yourself, after looking at it. Continue?", parent=self):
            return
        self.how = how
        self.ok()

    def apply(self) -> bool:
        how = getattr(self, "how", "")
        if not how:   # Enter in the box: a button says where it goes
            return False
        self.result = (how, " ".join(self.e_what.get().split()))
        return True


def copy_to_clipboard(widget: tk.Misc, text: str) -> None:
    widget.clipboard_clear()
    widget.clipboard_append(text)
