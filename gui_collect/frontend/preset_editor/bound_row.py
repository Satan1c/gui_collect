import tkinter as tk
from typing import Callable, Optional

from ..xtk.SegmentedToggle import SegmentedToggle
from .widgets import BG, bind_commit, create_entry

ANY = "any"
EXACT = "="
AT_LEAST = ">="
AT_MOST = "<="
RANGE = "range"

# Number of entries each operator uses
ENTRY_COUNTS = {ANY: 0, EXACT: 1, AT_LEAST: 1, AT_MOST: 1, RANGE: 2}
ENTRY_PAD_X = 4


class BoundRow(tk.Frame):
    """
    Operator and entries for the inclusive bounds of one TextureSpec dimension.
    on_edit is called when the input is to be applied,
    and on_typed on each change of an entry's text.
    """

    def __init__(
        self,
        parent,
        name: str,
        accent_color: str,
        on_edit: Callable[[], None],
        on_typed: Callable[[], None],
    ):
        super().__init__(parent, bg=BG)
        self.name = name
        self.on_edit = on_edit

        self.operator = SegmentedToggle(
            self,
            [(operator, operator) for operator in ENTRY_COUNTS],
            on_change=self._change_operator,
            accent_color=accent_color,
        )
        self.values = (tk.StringVar(self), tk.StringVar(self))
        self.entries = tuple(create_entry(self, value, 8) for value in self.values)
        self._create_widgets()
        self._show_entries(ANY)

        for value in self.values:
            value.trace_add("write", lambda *_: on_typed())
        for entry in self.entries:
            bind_commit(entry, self.on_edit)

    def _create_widgets(self) -> None:
        self.operator.grid(row=0, column=0, padx=(0, 4))

        for column, entry in enumerate(self.entries, start=1):
            entry.grid(row=0, column=column, padx=(0, ENTRY_PAD_X))
            # Reserved while the entry is hidden:
            # the form's columns must not depend on the rule shown.
            self.grid_columnconfigure(column, minsize=entry.winfo_reqwidth() + ENTRY_PAD_X)

    def _change_operator(self, operator: str) -> None:
        self._show_entries(operator)
        self.on_edit()

    def set_enabled(self, enabled: bool) -> None:
        self.operator.set_enabled(enabled)
        for entry in self.entries:
            entry.config(state="normal" if enabled else "disabled")

    def _show_entries(self, operator: str) -> None:
        count = ENTRY_COUNTS[operator]
        for index, entry in enumerate(self.entries):
            if index < count:
                entry.grid()
            else:
                entry.grid_remove()

    def set(self, low: Optional[int], high: Optional[int]) -> None:
        if low is None and high is None:
            operator, shown = ANY, ()
        elif low == high:
            operator, shown = EXACT, (low,)
        elif low is None:
            operator, shown = AT_MOST, (high,)
        elif high is None:
            operator, shown = AT_LEAST, (low,)
        else:
            operator, shown = RANGE, (low, high)

        texts = [str(number) for number in shown]
        for index, value in enumerate(self.values):
            value.set(texts[index] if index < len(texts) else "")
        self.operator.set(operator)
        self._show_entries(operator)

    def get(self) -> tuple[Optional[int], Optional[int]]:
        """
        Raises ValueError with a message for the user if the input is invalid.
        """
        operator = self.operator.get()
        numbers = [self._read(value) for value in self.values[: ENTRY_COUNTS[operator]]]

        if operator == ANY:
            return None, None
        if operator == EXACT:
            return numbers[0], numbers[0]
        if operator == AT_LEAST:
            return numbers[0], None
        if operator == AT_MOST:
            return None, numbers[0]

        low, high = numbers
        if low > high:
            raise ValueError(f"{self.name}: min must not exceed max")

        return low, high

    def _read(self, value: tk.StringVar) -> int:
        text = value.get().strip()
        if not text:
            raise ValueError(f'{self.name}: enter a number or pick "{ANY}"')
        if not text.isdecimal():
            raise ValueError(f'{self.name}: "{text}" is not a whole number >= 0')

        return int(text)
