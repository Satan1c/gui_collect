import tkinter as tk
from functools import partial
from typing import Callable, Optional

from gui_collect.backend.config.texture_presets import NO_PRESET_LABEL


class PresetSelect(tk.Frame):
    """
    Dropdown of texture presets. The empty name stands for no preset.
    """

    def __init__(self, parent, on_change: Callable[[str], None]):
        super().__init__(parent, bg="#222")
        self.on_change = on_change
        # None makes the next choice count as a change, whichever entry it is.
        self.selected: Optional[str] = ""

        label = tk.Label(
            self, text="Preset", font=("Arial", 14, "bold"), bg="#222", fg="#e8eaed"
        )
        label.pack(side="left", padx=8)

        self.button = tk.Menubutton(
            self,
            font=("Arial", 14, "bold"),
            bg="#333",
            fg="#e8eaed",
            activebackground="#A00",
            activeforeground="#e8eaed",
            relief="flat",
            highlightthickness=0,
            cursor="hand2",
            indicatoron=True,
            # A fixed text width keeps long preset names from widening the texture bar.
            width=1,
        )
        self.button.pack(side="left", fill="both", expand=True)

        self.menu = tk.Menu(self.button, tearoff=0)
        self.button.config(menu=self.menu)
        # Counted here because Tk 9 returns "" for "end" on an empty menu,
        # which tkinter before Python 3.11.4 cannot parse.
        self.entry_count = 0

    def load(self, names: list[str], selected: str) -> None:
        self._show(selected)

        if self.entry_count:
            self.menu.delete(0, self.entry_count - 1)
            self.entry_count = 0

        for name in ["", *names]:
            self.menu.add_command(
                label=name or NO_PRESET_LABEL, command=partial(self._select, name)
            )
            self.entry_count += 1

    def allow_reselect(self) -> None:
        self.selected = None

    def _show(self, name: str) -> None:
        self.selected = name
        self.button.config(text=name or NO_PRESET_LABEL)

    def _select(self, name: str) -> None:
        if name == self.selected:
            return

        self._show(name)
        self.on_change(name)
