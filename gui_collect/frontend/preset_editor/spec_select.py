import tkinter as tk
from functools import partial
from typing import Callable, Optional

from gui_collect.backend.config.texture_specs import TextureSpec, describe_spec

from ..xtk.Dropdown import BORDER_WIDTH, Dropdown
from ..xtk.FlatButton import FlatButton
from ..xtk.ScrollableFrame import ScrollableFrame
from .widgets import BG, FG, set_button_enabled

LIST_BG = "#111"
BUTTON_BG = "#333"
HOVER_BG = "#444"
SELECTED_FG = "#111"
FONT = ("Arial", 12)
MAX_VISIBLE_ROWS = 8
ROW_PAD_Y = 1
NO_SPEC_TEXT = "Select spec"


class SpecSelect(tk.Frame):
    """
    Dropdown of texture specs, listed by type with their filters.
    on_change is called for picks only, not for set().
    """

    def __init__(self, parent, accent_color: str, on_change: Callable[[], None]):
        super().__init__(parent, bg=BG)
        self.accent_color = accent_color
        self.on_change = on_change
        self.spec_id = 0
        self._labels: dict[int, str] = {}
        self._rows: list[tk.Label] = []
        self._create_widgets()

    def _create_widgets(self) -> None:
        self.button = FlatButton(
            self,
            text=NO_SPEC_TEXT,
            font=FONT,
            bg=BUTTON_BG,
            hover_bg=HOVER_BG,
            anchor="w",
            # A fixed text width keeps long summaries from widening the window.
            width=1,
            padx=8,
            pady=4,
            on_click=lambda _: self._toggle(),
        )
        self.button.pack(fill="x")

        self._body = Dropdown(self, self.close, bg=LIST_BG)
        self._list = ScrollableFrame(self._body, bg=LIST_BG)
        self._list.pack(fill="both", expand=True)

    def set_specs(self, specs: list[TextureSpec]) -> None:
        self._labels = {spec.id: describe_spec(spec) for spec in specs}
        self.set(self.spec_id)

    def get(self) -> int:
        return self.spec_id

    def set(self, spec_id: int) -> None:
        self.spec_id = spec_id
        self.button.config(text=self._labels.get(spec_id, NO_SPEC_TEXT))

    def set_enabled(self, enabled: bool) -> None:
        if not enabled:
            self.close()

        set_button_enabled(self.button, enabled)

    def close(self) -> None:
        self._body.hide()

    def _toggle(self) -> None:
        if self._body.is_open():
            self.close()
            return

        self._sync_rows()
        row_height = self._rows[0].winfo_reqheight() + 2 * ROW_PAD_Y
        visible = min(len(self._labels), MAX_VISIBLE_ROWS)
        self._body.show(visible * row_height + 2 * BORDER_WIDTH)

        if self.spec_id in self._labels:
            self._list.see(self._rows[list(self._labels).index(self.spec_id)])

    def _sync_rows(self) -> None:
        """
        Show one row per spec, reusing the rows of the last time.
        """
        while len(self._rows) < len(self._labels):
            self._rows.append(self._create_row())

        for row in self._rows:
            row.pack_forget()
        for row, (spec_id, label) in zip(self._rows, self._labels.items()):
            self._show_row(row, spec_id, label)

    def _create_row(self) -> tk.Label:
        return tk.Label(
            self._list.interior, font=FONT, anchor="w", width=1, padx=8, cursor="hand2"
        )

    def _show_row(self, row: tk.Label, spec_id: int, label: str) -> None:
        selected = spec_id == self.spec_id
        bg = self.accent_color if selected else LIST_BG
        row.config(text=label, bg=bg, fg=SELECTED_FG if selected else FG)

        hover_bg = self.accent_color if selected else HOVER_BG
        row.bind("<Enter>", lambda _: row.config(bg=hover_bg))
        row.bind("<Leave>", lambda _: row.config(bg=bg))
        row.bind("<Button-1>", partial(self._pick, spec_id))
        row.pack(side="top", fill="x", pady=ROW_PAD_Y)

    def _pick(self, spec_id: int, _: Optional[tk.Event] = None) -> None:
        self.close()
        if spec_id == self.spec_id:
            return

        self.set(spec_id)
        self.on_change()
