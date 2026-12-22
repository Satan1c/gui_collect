import tkinter as tk
from functools import partial
from typing import Callable, Optional

from gui_collect.frontend.style import COLOR, DISABLED_FG, brighter

from .FlatButton import FlatButton

BG = "#222"
SEGMENT_BG = "#111"
FG = "#e8eaed"
SELECTED_FG = "#111"
DISABLED_SELECTED_BG = "#333"
FONT = ("Arial", 12)


class SegmentedToggle(tk.Frame):
    """
    Row of adjacent segments of which exactly one is selected.
    Options are (value, label) pairs; on_change is called for clicks only, not for set().
    """

    def __init__(
        self,
        parent,
        options: list[tuple[str, str]],
        on_change: Optional[Callable[[str], None]] = None,
        accent_color: str = COLOR["Aquamarine"],
        **frame_kwargs,
    ):
        super().__init__(parent)
        self.config(bg=BG)
        self.config(**frame_kwargs)

        self.on_change = on_change
        self.accent_color = accent_color
        self._value = ""
        self._enabled = True
        self._segments: dict[str, FlatButton] = {}

        self.set_options(options)

    def set_options(self, options: list[tuple[str, str]]) -> None:
        """
        Replace the segments. The first one is selected if the selected value is gone.
        Segments which are in both sets stay in place, and new ones are appended.
        """
        if not options:
            raise ValueError("SegmentedToggle needs at least one option")

        labels = dict(options)
        if labels == self._labels():
            return

        for value in self._segments.keys() - labels.keys():
            self._segments.pop(value).destroy()
        for value, label in labels.items():
            self._show_segment(value, label)

        if self._value not in self._segments:
            self._value = options[0][0]

        self._paint()

    def get(self) -> str:
        return self._value

    def set(self, value: str) -> None:
        if value not in self._segments:
            raise ValueError(f'"{value}" is not one of the options')

        self._value = value
        self._paint()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._paint()

    def _labels(self) -> dict[str, str]:
        return {value: segment["text"] for value, segment in self._segments.items()}

    def _show_segment(self, value: str, label: str) -> None:
        if value in self._segments:
            self._segments[value].config(text=label)
        else:
            self._segments[value] = self._create_segment(value, label)

    def _create_segment(self, value: str, label: str) -> FlatButton:
        segment = FlatButton(
            self,
            text=label,
            font=FONT,
            padx=8,
            pady=2,
            on_click=partial(self._click, value),
        )
        segment.pack(side="left", padx=(0, 1))

        return segment

    def _click(self, value: str, _) -> None:
        if value == self._value:
            return

        self.set(value)
        if self.on_change:
            self.on_change(value)

    def _paint(self) -> None:
        for value, segment in self._segments.items():
            if value == self._value:
                bg, fg, hover_bg = self.accent_color, SELECTED_FG, self.accent_color
            else:
                bg, fg, hover_bg = SEGMENT_BG, FG, brighter(SEGMENT_BG)

            if not self._enabled:
                fg = DISABLED_FG
                bg = DISABLED_SELECTED_BG if value == self._value else SEGMENT_BG

            segment.update_args(bg, fg, new_hover_fg=fg, new_hover_bg=hover_bg)
            self._apply_enabled(segment)

    def _apply_enabled(self, segment: FlatButton) -> None:
        if segment.is_active != self._enabled:
            segment.toggle()
        elif not self._enabled:
            # update_args brought back the hand cursor.
            segment.config(**segment.disabled_args)
