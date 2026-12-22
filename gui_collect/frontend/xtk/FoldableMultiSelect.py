import tkinter as tk
from functools import partial
from tkinter.font import Font
from typing import Callable, Iterable, Optional

from gui_collect.frontend.style import COLOR, DISABLED_FG

from .CompactCheckbox import CompactCheckbox
from .Dropdown import BORDER_WIDTH, Dropdown
from .EntryWithPlaceholder import EntryWithPlaceholder
from .ScrollableFrame import ScrollableFrame
from .Tooltip import Tooltip

BG = "#222"
LIST_BG = "#111"
FG = "#e8eaed"
ROW_FG = "#CCC"
FONT = ("Arial", 12)
TITLE_FONT = ("Arial", 12, "bold")
ROW_HEIGHT = 24
ROW_PAD_Y = 1
ENTRY_PAD_Y = 2
ROW_PITCH = ROW_HEIGHT + 2 * ROW_PAD_Y
WHEEL_STEP_ROWS = 2
# CompactCheckbox draws its label after the box, which is as wide as the row is high.
TEXT_X = ROW_HEIGHT + 4
COLLAPSED_ARROW = "▸"
EXPANDED_ARROW = "▾"
ELLIPSIS = "..."


class FoldableMultiSelect(tk.Frame):
    """
    Multi-select that folds into a one-line summary of the selected values.
    Unfolded, its options are shown over the window, so that nothing in it moves.

    Selected values that are not among the options get their own rows,
    so that stored values are shown instead of dropped.
    A disabled value is never selected.
    """

    def __init__(
        self,
        parent,
        title: str,
        empty_text: str = "Any",
        allow_custom: bool = False,
        custom_placeholder: str = "",
        on_change: Optional[Callable[[], None]] = None,
        max_visible_rows: int = 6,
        accent_color: str = COLOR["Aquamarine"],
        **frame_kwargs,
    ):
        super().__init__(parent)
        self.config(bg=BG)
        self.config(**frame_kwargs)

        self.empty_text = empty_text
        self.on_change = on_change
        self.max_visible_rows = max_visible_rows
        self.accent_color = accent_color
        self.expanded = False
        self._enabled = True

        self._choices: list[tuple[str, str]] = []
        self._disabled: set[str] = set()
        self._extras: list[str] = []
        self._selected: set[str] = set()
        self._font = _LabelFont(self, font=FONT)
        self._custom_entry: Optional[EntryWithPlaceholder] = None
        self._rows: dict[str, _OptionRow] = {}

        self._create_header(title)
        self._create_body(allow_custom, custom_placeholder)
        self._sync_rows()

    def set_options(
        self, options: list[tuple[str, str]], disabled: Iterable[str] = ()
    ) -> None:
        """
        Options are (value, label) pairs.
        """
        values = {value for value, _ in options}
        removed = {value for value, _ in self._choices} - values

        self._choices = list(options)
        self._disabled = set(disabled)
        self._extras = [value for value in self._extras if value not in values]
        self._selected -= removed | self._disabled
        self._sync_rows()

    def get_selected(self) -> list[str]:
        return [value for value in self._row_values() if value in self._selected]

    def set_selected(self, values: Iterable[str]) -> None:
        chosen = dict.fromkeys(values)
        known = {value for value, _ in self._choices}

        self._extras = [value for value in chosen if value not in known]
        self._selected = set(chosen) - self._disabled

        # Pending text belongs to the replaced selection:
        # a FocusOut that arrives later must not add it to the new one.
        if self._custom_entry is not None:
            self._set_custom_text("")

        self._sync_rows()

    def commit_custom(self) -> None:
        """
        Select the comma-separated values typed in the custom entry, without calling on_change.
        """
        if self._custom_entry is None:
            return

        parts = (part.strip() for part in self._custom_entry.get().split(","))
        typed = [part for part in parts if part]
        if not typed:
            return

        # Disabled values stay in the entry: their greyed rows show why they were not added.
        kept = ", ".join(value for value in typed if value in self._disabled)
        self._set_custom_text(kept)
        self._select([value for value in typed if value not in self._disabled])

    def set_expanded(self, expanded: bool) -> None:
        """
        Folding selects the values still typed in the custom entry, and calls on_change.
        """
        was_expanded = self.expanded
        self.expanded = expanded
        self._arrow.config(text=EXPANDED_ARROW if expanded else COLLAPSED_ARROW)

        if expanded:
            self._unfold()
        elif was_expanded:
            # Committed first: the entry must be empty when hiding takes its focus.
            self.commit_typed()
            self._body.hide()

    def set_enabled(self, enabled: bool) -> None:
        """
        A disabled select stays folded, so that nothing in it can be changed.
        """
        self._enabled = enabled
        if not enabled:
            self.set_expanded(False)

        header = self._arrow.master
        header.config(cursor="hand2" if enabled else "arrow")
        for label in header.winfo_children():
            label.config(fg=FG if enabled else DISABLED_FG)

    def commit_typed(self, _=None) -> None:
        """
        Like commit_custom, but calls on_change if the selection changed.
        """
        before = self.get_selected()
        self.commit_custom()

        if self.get_selected() != before:
            self._notify()

    def _toggle_expanded(self, _) -> None:
        if self._enabled:
            self.set_expanded(not self.expanded)

    def _unfold(self) -> None:
        # Labels are not fitted while folded, where their changes are not seen.
        for row in self._rows.values():
            row.fit_label()

        self._body.show(self._body_height())

    def _body_height(self) -> int:
        height = self._visible_rows() * ROW_PITCH + 2 * BORDER_WIDTH
        if self._custom_entry is not None:
            height += self._custom_entry.winfo_reqheight() + ENTRY_PAD_Y

        return height

    def _visible_rows(self) -> int:
        return max(1, min(len(self._row_values()), self.max_visible_rows))

    def _row_values(self) -> list[str]:
        return [value for value, _ in self._choices] + self._extras

    def _create_header(self, title: str) -> None:
        header = tk.Frame(self, bg=self["bg"], cursor="hand2")
        header.pack(side="top", fill="x")

        self._arrow = self._create_header_label(header, COLLAPSED_ARROW, width=2)
        title_label = self._create_header_label(header, title, font=TITLE_FONT)
        # A width of one character keeps a long summary from widening the window.
        self._summary = self._create_header_label(header, "", width=1, anchor="w")

        self._arrow.pack(side="left")
        title_label.pack(side="left", padx=(0, 8))
        self._summary.pack(side="left", fill="x", expand=True)

        self._summary.bind("<Configure>", lambda _: self._show_summary())
        for widget in (header, self._arrow, title_label, self._summary):
            widget.bind("<Button-1>", self._toggle_expanded)

    def _create_header_label(self, header: tk.Frame, text: str, **kwargs) -> tk.Label:
        kwargs.setdefault("font", FONT)
        return tk.Label(
            header, text=text, bg=header["bg"], fg=FG, padx=0, borderwidth=0, **kwargs
        )

    def _create_body(self, allow_custom: bool, custom_placeholder: str) -> None:
        self._body = Dropdown(self, partial(self.set_expanded, False), bg=self["bg"])

        self._list = _RowList(
            self._body, bg=LIST_BG, wheel_step_px=WHEEL_STEP_ROWS * ROW_PITCH
        )
        if allow_custom:
            self._create_custom_entry(custom_placeholder)

        # Packed last: a window without room for the body shrinks the list, not the entry.
        self._list.pack(side="top", fill="both", expand=True)

    def _create_custom_entry(self, placeholder: str) -> None:
        entry = EntryWithPlaceholder(self._body, placeholder=placeholder, font=FONT)
        entry.pack(side="bottom", fill="x", pady=(ENTRY_PAD_Y, 0))
        entry.bind("<Return>", self.commit_typed)
        # Added, so that the entry keeps restoring its placeholder.
        entry.bind("<FocusOut>", self.commit_typed, add="+")
        self._custom_entry = entry

    def _sync_rows(self) -> None:
        """
        Make the rows match the options and the selection.
        A row is created or destroyed only when its value appears or disappears,
        so that showing another selection does not flicker.
        """
        labels = dict(self._choices + [(value, value) for value in self._extras])
        for value in self._rows.keys() - labels.keys():
            self._rows.pop(value).destroy()

        for position, (value, label) in enumerate(labels.items()):
            row = self._rows.get(value) or self._create_row(value)
            row.show(label, value in self._selected, value in self._disabled)
            self._place_row(row, position)

        self._list.set_view_height(self._visible_rows() * ROW_PITCH)
        self._show_summary()

        if self.expanded:
            self._unfold()

    def _create_row(self, value: str) -> "_OptionRow":
        row = _OptionRow(
            self._list.interior,
            font=self._font,
            on_change=partial(self._toggle, value),
            active_bg=self.accent_color,
        )
        row.bind("<Configure>", partial(self._on_row_configure, row))
        self._rows[value] = row

        return row

    def _on_row_configure(self, row: "_OptionRow", event: tk.Event) -> None:
        # Rows of a folded list are laid out too, and are fitted when it is unfolded.
        if self.expanded:
            row.fit_label(event.width)

    def _place_row(self, row: "_OptionRow", position: int) -> None:
        placed = self._list.interior.pack_slaves()
        if position < len(placed) and placed[position] is row:
            return

        following = {"before": placed[position]} if position < len(placed) else {}
        row.pack(side="top", fill="x", pady=ROW_PAD_Y, **following)

    def _toggle(self, value: str, active: bool) -> None:
        if active:
            self._selected.add(value)
        else:
            self._selected.discard(value)

        self._show_summary()
        self._notify()

    def _set_custom_text(self, text: str) -> None:
        entry = self._custom_entry
        entry.delete(0, "end")
        entry.insert(0, text)

        # An unfocused entry gets no further FocusOut to restore its placeholder.
        if not text and self.focus_get() is not entry:
            entry.put_placeholder()

    def _select(self, values: list[str]) -> None:
        added = [
            value for value in dict.fromkeys(values) if value not in self._selected
        ]
        if not added:
            return

        known = set(self._row_values())
        self._extras += [value for value in added if value not in known]
        self._selected.update(added)
        self._sync_rows()

    def _notify(self) -> None:
        if self.on_change:
            self.on_change()

    def _show_summary(self) -> None:
        text = ", ".join(self.get_selected()) or self.empty_text
        width = self._summary.winfo_width()
        self._summary.config(text=self._font.truncate(text, width))


class _LabelFont(Font):
    """
    Font which remembers its truncations: measuring text is slow enough to delay clicks.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._truncations: dict[tuple[str, int], str] = {}

    def truncate(self, text: str, width: int) -> str:
        """
        Cut the text to the pixel width, marking the cut with an ellipsis.
        """
        key = (text, width)
        if key not in self._truncations:
            self._truncations[key] = self._cut(text, width)

        return self._truncations[key]

    def _cut(self, text: str, width: int) -> str:
        if self.measure(text) <= width:
            return text

        # Bisected, as every measurement costs about the same, however short the text is.
        fitting, too_long = 0, len(text)
        while too_long - fitting > 1:
            middle = (fitting + too_long) // 2
            if self.measure(text[:middle] + ELLIPSIS) <= width:
                fitting = middle
            else:
                too_long = middle

        return text[:fitting] + ELLIPSIS


class _RowList(ScrollableFrame):
    def set_view_height(self, height: int) -> None:
        self._canvas.config(height=height)
        # The old position may lie past the end of the new rows.
        self._canvas.yview_moveto(0)


class _TruncationTooltip(Tooltip):
    """
    Shows a row's full label, only while the row displays a truncated one.
    """

    def schedule(self):
        if self.widget.itemcget(self.widget.text_id, "text") != self.text:
            super().schedule()


class _OptionRow(CompactCheckbox):
    """
    Checkbox whose label is kept truncated to the row's width.
    A greyed row ignores the mouse, except to show its tooltip.
    """

    def __init__(self, parent, font: _LabelFont, **kwargs):
        self.greyed = False
        super().__init__(
            parent,
            text="",
            font=FONT,
            bg=parent["bg"],
            height=ROW_HEIGHT,
            # The row is stretched to the list's width:
            # requesting the label's width would widen the window.
            width=ROW_HEIGHT,
            # Skips measuring the label for a width which is set here anyway.
            fill=True,
            **kwargs,
        )
        self._label_font = font
        self._tooltip = _TruncationTooltip(self, text="", bg="#FFF")

        # A row can be destroyed while hovered, before its tooltip is shown.
        self.bind("<Destroy>", lambda _: self._tooltip.unschedule(), add="+")

    def show(self, label: str, active: bool, greyed: bool) -> None:
        self.text = self._tooltip.text = label
        self.active = active
        self.greyed = greyed

        self.config(cursor="arrow" if greyed else "hand2")
        self.itemconfig(self.text_id, fill=DISABLED_FG if greyed else ROW_FG)
        self.itemconfig(self.border_id, fill=DISABLED_FG if greyed else self.active_bg)
        self.itemconfig(self.core_id, fill=self.active_bg if active else self["bg"])

    def handle_click(self, event):
        if not self.greyed:
            super().handle_click(event)

    def handle_enter(self, event):
        if not self.greyed:
            super().handle_enter(event)

    def handle_leave(self, event):
        if not self.greyed:
            super().handle_leave(event)

    def fit_label(self, width: Optional[int] = None) -> None:
        width = width or self.winfo_width()

        # Before the first layout the width is 1, and <Configure> follows with the real one.
        text = self.text
        if width > 1:
            text = self._label_font.truncate(text, width - TEXT_X)

        self.itemconfig(self.text_id, text=text)
