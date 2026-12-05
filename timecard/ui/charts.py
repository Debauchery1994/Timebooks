"""Charts drawn on a Tk canvas (1.7, the Dashboard). No charting package: TimeBooks installs nothing.

Drawn to one set of rules (the dataviz method): thin bars with 4px rounded ends at the top, a 2px gap of the card
colour between stacked parts and between neighbouring bars, faint grid lines, one money axis, a legend when there's
more than one series, and text in the text colours (never the series colour). Hovering anywhere over a column shows
its figures; the table under each chart has the exact numbers. Colours follow the theme: the light steps on the Light
theme, the dark steps on Dark and High Contrast.
"""
from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable, Sequence
from decimal import Decimal

from .common import F, P, scaled, theme_name

# categorical slots 1-3 (blue, orange, aqua): the first three validate as a set in both modes
SERIES_LIGHT = ("#2a78d6", "#eb6834", "#1baf7a")
SERIES_DARK = ("#3987e5", "#d95926", "#199e70")


def series_colors() -> tuple[str, ...]:
    return SERIES_LIGHT if theme_name() == "Light" else SERIES_DARK


def nice_top(v: float, ticks: int = 4) -> float:
    """A round axis top at or above v whose tick steps are 1, 2, 2.5 or 5 x 10^n."""
    if v <= 0:
        return 1.0
    raw = v / ticks
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    return step * ticks


def short_money(v: float) -> str:
    """Axis money: $0, $250, $1.5k, $12k, $1.2M."""
    a = abs(v)
    if a >= 1_000_000:
        txt = f"{v / 1_000_000:.1f}M"
    elif a >= 1_000:
        txt = f"{v / 1_000:.1f}k".replace(".0k", "k")
    else:
        txt = f"{v:.0f}"
    return f"${txt}"


def _rounded_top(c: tk.Canvas, x0: float, y0: float, x1: float, y1: float, r: float, **kw) -> None:
    """A bar from y1 (bottom, square) up to y0 with rounded top corners of radius r."""
    r = max(0.0, min(r, (x1 - x0) / 2, y1 - y0))
    if r < 1:
        c.create_rectangle(x0, y0, x1, y1, width=0, outline="", **kw)
        return
    pts = [x0, y1, x0, y0 + r]
    for i in range(1, 6):   # quarter circle, top left
        a = math.pi - i * math.pi / 12
        pts += [x0 + r + r * math.cos(a), y0 + r - r * math.sin(a)]
    for i in range(0, 7):   # top right
        a = math.pi / 2 - i * math.pi / 12
        pts += [x1 - r + r * math.cos(a), y0 + r - r * math.sin(a)]
    pts += [x1, y1]
    c.create_polygon(pts, width=0, outline="", **kw)


class _Chart(tk.Canvas):
    """Shared canvas behaviour: redraw on resize, hover tooltip, empty message."""

    def __init__(self, master, height: int = 260):
        super().__init__(master, height=scaled(height), highlightthickness=0, borderwidth=0)
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", lambda e: self._unhover())
        self.empty_text = "Nothing to show for this range."

    def colors(self) -> dict:
        return dict(bg=P["card_bg"], fg=P["card_fg"], muted=P["muted"], grid=P["card_border"], band=P["total_bg"])

    def draw(self) -> None:  # pragma: no cover - overridden
        pass

    def _hover(self, event) -> None:  # pragma: no cover - overridden
        pass

    def clear(self) -> None:
        """Forget the figures (e.g. when the tab is locked by the PIN)."""
        self.delete("all")

    def _unhover(self) -> None:
        self.delete("hover")
        self.delete("tip")

    def _empty(self, k: dict) -> None:
        self.create_text(self.winfo_width() / 2, self.winfo_height() / 2, text=self.empty_text, fill=k["muted"],
                         font=F("base"))

    def _tip(self, x: float, y: float, lines: list[str]) -> None:
        """A tooltip box near (x, y), kept inside the canvas."""
        k = self.colors()
        self.delete("tip")
        pad = scaled(8)
        tid = self.create_text(0, 0, text="\n".join(lines), anchor="nw", fill=k["fg"], font=F("small"), tags="tip")
        x0, y0, x1, y1 = self.bbox(tid)
        w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
        tx = x + scaled(14) if x + scaled(14) + w < self.winfo_width() else x - scaled(14) - w
        ty = min(max(y - h / 2, 2), self.winfo_height() - h - 2)
        self.coords(tid, tx + pad, ty + pad)
        self.create_rectangle(tx, ty, tx + w, ty + h, fill=k["bg"], outline=k["grid"], tags="tip")
        self.tag_raise(tid)


class ColumnChart(_Chart):
    """Periods along the bottom, money up the side. Each period has the same bars side by side; a bar can stack
    several series (e.g. Revenue | Expenses + Payroll).

    series: the series names (legend order = colour slot order). bars: each bar's series indexes, bottom first.
    groups: (label, values per series). tip(i): the tooltip lines for period i."""

    def __init__(self, master, series: Sequence[str], bars: Sequence[Sequence[int]], height: int = 260):
        super().__init__(master, height)
        self.series, self.bar_series = list(series), [list(b) for b in bars]
        self.groups: list[tuple[str, list[Decimal]]] = []
        self.tip_fn: Callable[[int], list[str]] = lambda i: []
        self._cols: tuple[float, float, int] | None = None   # (plot left, column width, count)

    def set_data(self, groups: list[tuple[str, list[Decimal]]], tip: Callable[[int], list[str]]) -> None:
        self.groups, self.tip_fn = groups, tip
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        k = self.colors()
        self.configure(background=k["bg"])
        w, h = self.winfo_width(), self.winfo_height()
        if w < 50 or h < 50:
            return
        colors = series_colors()
        small, pad = F("small"), scaled(8)
        # legend, top left: swatch + name in text colour
        x = pad
        sw = scaled(10)
        for i, name in enumerate(self.series):
            self.create_rectangle(x, pad + 2, x + sw, pad + 2 + sw, fill=colors[i], width=0, outline="")
            t = self.create_text(x + sw + scaled(5), pad + 2 + sw / 2, text=name, anchor="w", fill=k["fg"],
                                 font=small)
            x = self.bbox(t)[2] + scaled(16)
        top = pad + sw + scaled(16)
        line = small.metrics("linespace")
        bottom = h - line - scaled(10)
        heights = [max(sum((vals[s] for s in bar), Decimal(0)) for bar in self.bar_series)
                   for _label, vals in self.groups] or [Decimal(0)]
        peak = float(max(heights))
        if not self.groups or peak <= 0:
            self._cols = None
            self._empty(k)
            return
        ymax = nice_top(peak)
        labels = [short_money(ymax * i / 4) for i in range(5)]
        left = max(small.measure(t) for t in labels) + 2 * pad
        right = w - pad
        scale = (bottom - top) / ymax
        for i, txt in enumerate(labels):   # recessive grid + axis labels
            y = bottom - (ymax * i / 4) * scale
            self.create_line(left, y, right, y, fill=k["grid"], width=1)
            self.create_text(left - pad, y, text=txt, anchor="e", fill=k["muted"], font=small)
        n = len(self.groups)
        col = (right - left) / n
        self._cols = (left, col, n)
        nb = len(self.bar_series)
        bw = max(2.0, min(col * 0.7 / nb, scaled(30)))
        gap = 2
        group_w = nb * bw + (nb - 1) * gap
        every = max(1, math.ceil((max(small.measure(g[0]) for g in self.groups) + scaled(6)) / col))
        for gi, (label, vals) in enumerate(self.groups):
            cx = left + col * gi + col / 2
            x0 = cx - group_w / 2
            for bi, bar in enumerate(self.bar_series):
                bx0 = x0 + bi * (bw + gap)
                y = bottom
                drawn = [s for s in bar if vals[s] > 0]
                for si, s in enumerate(drawn):
                    hgt = float(vals[s]) * scale
                    top_y = y - hgt
                    if si == len(drawn) - 1:
                        _rounded_top(self, bx0, top_y, bx0 + bw, y, scaled(4), fill=colors[s], tags="bars")
                    else:
                        self.create_rectangle(bx0, top_y, bx0 + bw, y, fill=colors[s], width=0, outline="", tags="bars")
                    if si:   # 2px card-colour gap between stacked parts
                        self.create_line(bx0, y, bx0 + bw, y, fill=k["bg"], width=2, tags="bars")
                    y = top_y
            if gi % every == 0:
                self.create_text(cx, bottom + scaled(6), text=label, anchor="n", fill=k["muted"], font=small)
        self.create_line(left, bottom, right, bottom, fill=k["muted"], width=1)

    def _hover(self, event) -> None:
        self._unhover()
        if self._cols is None:
            return
        left, col, n = self._cols
        i = int((event.x - left) // col)
        if not 0 <= i < n:
            return
        x0 = left + i * col
        band = self.create_rectangle(x0, 0, x0 + col, self.winfo_height(), fill=self.colors()["band"], width=0,
                                     tags="hover")
        self.tag_lower(band)
        self._tip(event.x, event.y, self.tip_fn(i))


class RowChart(_Chart):
    """One bar per row (e.g. hours worked per person), names on the left and the figure at the bar's end. One
    series, so no legend: the title above names it."""

    def __init__(self, master, height: int = 260):
        super().__init__(master, height)
        self.rows: list[tuple[str, float, str]] = []
        self.tip_fn: Callable[[int], list[str]] = lambda i: []
        self._rows: tuple[float, float, int] | None = None   # (top, row height, count)

    def set_data(self, rows: list[tuple[str, float, str]], tip: Callable[[int], list[str]]) -> None:
        self.rows, self.tip_fn = rows, tip
        line = F("small").metrics("linespace")
        self.configure(height=max(scaled(120), len(rows) * (line + scaled(14)) + scaled(24)))
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        k = self.colors()
        self.configure(background=k["bg"])
        w, h = self.winfo_width(), self.winfo_height()
        if w < 50 or h < 50:
            return
        peak = max((v for _n, v, _t in self.rows), default=0)
        if not self.rows or peak <= 0:
            self._rows = None
            self._empty(k)
            return
        small, pad = F("small"), scaled(8)
        left = min(max(small.measure(n) for n, _v, _t in self.rows) + 2 * pad, w * 0.4)
        right = w - pad - max(small.measure(t) for _n, _v, t in self.rows) - pad
        top, row_h = pad, (h - 2 * pad) / len(self.rows)
        self._rows = (top, row_h, len(self.rows))
        bh = min(row_h * 0.6, scaled(22))
        color = series_colors()[0]
        for i, (name, v, txt) in enumerate(self.rows):
            cy = top + row_h * i + row_h / 2
            self.create_text(left - pad, cy, text=name, anchor="e", fill=k["fg"], font=small)
            x1 = left + (right - left) * (v / peak)
            if v > 0:   # rounded end at the right, square at the axis
                self.create_rectangle(left, cy - bh / 2, max(left, x1 - scaled(4)), cy + bh / 2, fill=color, width=0,
                                      outline="")
                self.create_oval(x1 - 2 * scaled(4), cy - bh / 2, x1, cy - bh / 2 + 2 * scaled(4), fill=color,
                                 width=0, outline="")
                self.create_oval(x1 - 2 * scaled(4), cy + bh / 2 - 2 * scaled(4), x1, cy + bh / 2, fill=color,
                                 width=0, outline="")
                self.create_rectangle(x1 - scaled(4), cy - bh / 2 + scaled(4), x1, cy + bh / 2 - scaled(4),
                                      fill=color, width=0, outline="")
            self.create_text(x1 + pad, cy, text=txt, anchor="w", fill=k["fg"], font=small)
        self.create_line(left, top, left, h - pad, fill=k["muted"], width=1)

    def _hover(self, event) -> None:
        self._unhover()
        if self._rows is None:
            return
        top, row_h, n = self._rows
        i = int((event.y - top) // row_h)
        if not 0 <= i < n:
            return
        band = self.create_rectangle(0, top + i * row_h, self.winfo_width(), top + (i + 1) * row_h,
                                     fill=self.colors()["band"], width=0, tags="hover")
        self.tag_lower(band)
        self._tip(event.x, event.y, self.tip_fn(i))
