"""Year-End Checklist window (1.6): the steps in yearend.py, each with its status and a button that goes there."""
from __future__ import annotations

from tkinter import ttk
from typing import TYPE_CHECKING

from .. import yearend
from .common import ModalDialog

if TYPE_CHECKING:
    from .app import App

BUTTONS = {"reconcile": "Accounts Tab", "close": "Close Books…", "statements": "Employees Tab",
           "next_year": "New Year Workbook…", "backup": "Back Up Now"}


class YearEndDialog(ModalDialog):
    """result = the key of the step to go to (the app does it after this window closes), or None."""

    def __init__(self, master, app: "App"):
        self.app = app
        super().__init__(master, f"Year-End Checklist {app.book.company.year}")

    def body(self, f):
        book = self.app.book
        ttk.Label(f, text="Finish the year in this order. Each step shows whether it's done; the button takes you "
                  "there (open this checklist again from the File menu afterwards).", style="Muted.TLabel",
                  wraplength=600).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        exported = (self.app.settings.data.get("statements_exported") or {}).get(str(book.path), "")
        for r, step in enumerate(yearend.steps(book, self.app.settings.data.get("last_backup_iso", ""), exported),
                                 start=1):
            ttk.Label(f, text="✔" if step.done else f"{r}.", style="Bold.TLabel", width=3).grid(
                row=r * 2 - 1, column=0, sticky="nw")
            ttk.Label(f, text=step.title, style="Bold.TLabel").grid(row=r * 2 - 1, column=1, sticky="w")
            ttk.Label(f, text=step.detail, style="Muted.TLabel", wraplength=440).grid(row=r * 2, column=1, sticky="w",
                                                                                   pady=(0, 8))
            ttk.Button(f, text=BUTTONS[step.key], command=lambda k=step.key: self._go(k)).grid(
                row=r * 2 - 1, column=2, rowspan=2, sticky="ne", padx=(12, 0))
        return None

    def _go(self, key: str) -> None:
        self.result = key
        self.destroy()

    def apply(self) -> bool:
        self.result = None
        return True
