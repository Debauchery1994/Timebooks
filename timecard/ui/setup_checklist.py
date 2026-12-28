"""Settings > This computer > Setup Checklist… (1.10): what's set up on this PC, each with a Fix… button that opens the
same window the Settings menu does. The rows come from setup_check.py; nothing here shows money, pay or tax IDs, so
it needs no PIN (a fix that does asks for it)."""
from __future__ import annotations

from tkinter import ttk
from typing import TYPE_CHECKING

from .. import setup_check, setup_menu
from .common import ModalDialog, scaled

if TYPE_CHECKING:
    from .app import App

MARK = {setup_check.OK: "✓", setup_check.BAD: "✗", setup_check.UNKNOWN: "?"}


class SetupChecklistDialog(ModalDialog):
    def __init__(self, master, app: "App"):
        self.app = app
        self.fix_step: setup_menu.Step | None = None
        super().__init__(master, "What's Set Up on This Computer")

    def body(self, f):
        rows = setup_check.rows(self.app.setup_facts())
        steps = {s.key: s for _t, group in setup_menu.GROUPS for s in group}
        for r, row in enumerate(rows):
            style = "Bold.TLabel" if row.state != setup_check.OK else "TLabel"
            ttk.Label(f, text=MARK[row.state], style=style, width=2).grid(row=r, column=0, sticky="nw", pady=3)
            ttk.Label(f, text=row.title, style="Bold.TLabel").grid(row=r, column=1, sticky="nw", pady=3,
                                                                    padx=(0, 12))
            # Fix… right after the name, ahead of the long text: still on the screen at the largest text size
            step = steps.get(row.fix)
            if step is not None and row.state != setup_check.OK:
                ttk.Button(f, text="Fix…", command=lambda s=step: self._fix(s)).grid(
                    row=r, column=2, sticky="nw", pady=1, padx=(0, 12))
            ttk.Label(f, text=row.detail, wraplength=scaled(360)).grid(row=r, column=3, sticky="nw", pady=3)
        ttk.Label(f, text="Fix… opens the same window as the Settings menu. These are this computer's settings; "
                  "company settings travel with the workbook.", style="Muted.TLabel",
                  wraplength=scaled(520)).grid(row=len(rows), column=0, columnspan=4, sticky="w", pady=(10, 0))
        return None

    def buttons(self, frame) -> None:
        ttk.Button(frame, text="Close", style="Accent.TButton", command=self.ok).pack(side="right")

    def _fix(self, step: setup_menu.Step) -> None:
        # the fix runs once this window has closed (it may switch tabs or ask for the PIN)
        self.fix_step = step
        self.ok()

    def apply(self) -> bool:
        self.result = self.fix_step
        return True
