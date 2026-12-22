import tkinter as tk
from contextlib import contextmanager
from typing import Any, Callable, NamedTuple

from gui_collect.frontend.style import ERROR_FG

from ..xtk.FoldableMultiSelect import FoldableMultiSelect
from .widgets import BG, FG, create_label


class Field(NamedTuple):
    # Returns the attributes of the item which the input stands for, or raises ValueError
    read: Callable[[Any], dict]
    show: Callable[[Any], None]


class FieldForm(tk.Frame):
    """
    Inputs for one item, a texture spec or a preset rule.
    on_edit gets the name of the field whose input is to be applied,
    and on_typed the name of the field whose text is being typed.
    Subclasses fill fields in the order of showing, and set blank_item for an empty form.
    """

    # Fields with text entries, which are applied only once the user is done typing
    TYPED_FIELDS: tuple[str, ...] = ()
    blank_item: Any

    def __init__(
        self,
        parent,
        on_edit: Callable[[str], None],
        on_typed: Callable[[str], None],
    ):
        super().__init__(parent, bg=BG)
        self.on_edit = on_edit
        self.on_typed = on_typed
        self.loading = False
        self.labels: dict[str, tk.Label] = {}
        self.fields: dict[str, Field] = {}
        self.grid_columnconfigure(1, weight=1)

    def show(self, item) -> None:
        with self._loading_item():
            self._reset_inputs()
            for field in self.fields.values():
                field.show(item)

        for name in self.labels:
            self.mark(name, False)

    def show_field(self, name: str, item) -> None:
        with self._loading_item():
            self.fields[name].show(item)

    def clear(self) -> None:
        self.show(self.blank_item)

    def mark(self, name: str, invalid: bool) -> None:
        if name in self.labels:
            self.labels[name].config(fg=ERROR_FG if invalid else FG)

    def set_enabled(self, enabled: bool) -> None:
        raise NotImplementedError

    def commit_pending(self) -> None:
        # Text typed without pressing Return or leaving the entry is part of the input.
        for name in self.TYPED_FIELDS:
            self._edited(name)

    def _reset_inputs(self) -> None:
        """
        Close what is open over the form: a later pick must not change the next item.
        """

    def _create_row(
        self, row: int, name: str, label: str, widget: tk.Widget, sticky: str = "w"
    ) -> None:
        self.labels[name] = create_label(self, label)
        self.labels[name].grid(row=row, column=0, sticky="w", padx=(0, 8))
        widget.grid(row=row, column=1, sticky=sticky, padx=(0, 4), pady=2)

    def _create_wide_row(self, row: int, widget: tk.Widget) -> None:
        # For widgets which show their own title, or need the full width.
        widget.grid(row=row, column=0, columnspan=2, sticky="we", pady=2)

    def _edited(self, name: str) -> None:
        # Variable traces also fire when an item is shown, which is not an edit.
        if not self.loading:
            self.on_edit(name)

    def _typed(self, name: str) -> None:
        if not self.loading:
            self.on_typed(name)

    @contextmanager
    def _loading_item(self):
        self.loading = True
        try:
            yield
        finally:
            self.loading = False


def multi_select_field(
    select: FoldableMultiSelect,
    name: str,
    to_item: Callable[[str], Any] = str,
    to_value: Callable[[Any], str] = str,
) -> Field:
    """
    to_item and to_value convert between the select's values and the attribute's items.
    """
    return Field(
        lambda item: {
            name: _in_stored_order(
                [to_item(value) for value in select.get_selected()],
                getattr(item, name),
            )
        },
        lambda item: select.set_selected([to_value(i) for i in getattr(item, name)]),
    )


def _in_stored_order(selected: list, stored: list) -> list:
    # The multi-selects list values in option order:
    # an unchanged item must be saved as it was loaded.
    ranks = {value: index for index, value in enumerate(stored)}
    return sorted(selected, key=lambda value: ranks.get(value, len(stored)))
