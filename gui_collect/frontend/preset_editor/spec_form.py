import tkinter as tk
from functools import partial
from typing import Callable, Optional

from gui_collect.backend.config.texture_specs import (
    FORMAT_OPTIONS,
    SPEC_BOUNDS,
    TextureSpec,
)

from ..texture_type_popup import open_texture_type_popup
from ..xtk.FoldableMultiSelect import FoldableMultiSelect
from ..xtk.SegmentedToggle import SegmentedToggle
from .bound_row import BoundRow
from .form import Field, FieldForm, multi_select_field
from .widgets import create_button, set_button_enabled

EXTENSIONS = ("", "dds", "jpg")
ANY_EXTENSION_LABEL = "Any"
FORMATS_VISIBLE_ROWS = 8
NO_TYPE_TEXT = "Select type"


class SpecForm(FieldForm):
    """
    Inputs for one texture spec. Empty filters match any texture.
    """

    TYPED_FIELDS = tuple(low.removeprefix("min_") for low, _ in SPEC_BOUNDS)
    blank_item = TextureSpec(id=0, texture_type="")

    def __init__(
        self,
        parent,
        accent_color: str,
        on_edit: Callable[[str], None],
        on_typed: Callable[[str], None],
    ):
        super().__init__(parent, on_edit, on_typed)
        self.texture_type = tk.StringVar(self)
        self.type_button = create_button(self, NO_TYPE_TEXT, self._pick_type)
        self.type_popup: Optional[tk.Frame] = None
        self.formats_select = self._create_formats_select(accent_color)
        self.extension_toggle = SegmentedToggle(
            self,
            _extension_options(self.blank_item.extension),
            on_change=lambda _: self._edited("extension"),
            accent_color=accent_color,
        )
        self.bound_rows = {
            (low, high): self._create_bound_row(low.removeprefix("min_"), accent_color)
            for low, high in SPEC_BOUNDS
        }

        self._create_widgets()
        self.fields = self._create_fields()

        self.texture_type.trace_add("write", self._on_type_change)

    def set_enabled(self, enabled: bool) -> None:
        set_button_enabled(self.type_button, enabled)
        for widget in (
            self.extension_toggle,
            *self.bound_rows.values(),
            self.formats_select,
        ):
            widget.set_enabled(enabled)

    def commit_pending(self) -> None:
        self.formats_select.commit_typed()
        super().commit_pending()

    def _create_bound_row(self, name: str, accent_color: str) -> BoundRow:
        return BoundRow(
            self,
            name.capitalize(),
            accent_color,
            on_edit=partial(self._edited, name),
            on_typed=partial(self._typed, name),
        )

    def _create_formats_select(self, accent_color: str) -> FoldableMultiSelect:
        formats_select = FoldableMultiSelect(
            self,
            "Formats",
            empty_text="Any",
            allow_custom=True,
            custom_placeholder="Custom pattern, e.g. BC7*",
            on_change=partial(self._edited, "formats"),
            max_visible_rows=FORMATS_VISIBLE_ROWS,
            accent_color=accent_color,
        )
        formats_select.set_options([(name, name) for name in FORMAT_OPTIONS])

        return formats_select

    def _create_widgets(self) -> None:
        self._create_row(0, "texture_type", "Type", self.type_button)
        self._create_wide_row(1, self.formats_select)
        self._create_row(2, "extension", "Extension", self.extension_toggle)

        for row, bound_row in enumerate(self.bound_rows.values(), start=3):
            self._create_row(row, bound_row.name.lower(), bound_row.name, bound_row)

    def _create_fields(self) -> dict[str, Field]:
        fields = {
            "texture_type": Field(
                lambda _: {"texture_type": self.texture_type.get()},
                self._show_type,
            ),
            "formats": multi_select_field(self.formats_select, "formats"),
            "extension": Field(
                lambda _: {"extension": self.extension_toggle.get()},
                self._show_extension,
            ),
        }
        for bounds, bound_row in self.bound_rows.items():
            fields[bound_row.name.lower()] = _bound_field(bound_row, *bounds)

        return fields

    def _show_type(self, spec: TextureSpec) -> None:
        self.texture_type.set(spec.texture_type)
        # A revert runs inside the variable's write trace, where Tk does not trace again.
        self._update_type_button()

    def _show_extension(self, spec: TextureSpec) -> None:
        self.extension_toggle.set_options(_extension_options(spec.extension))
        self.extension_toggle.set(spec.extension)

    def _reset_inputs(self) -> None:
        self._close_type_popup()
        # Folded here: what folding selects belongs to the spec being replaced.
        self.formats_select.set_expanded(False)

    def _pick_type(self) -> None:
        if self.type_popup is not None and self.type_popup.winfo_exists():
            return

        self.type_popup = open_texture_type_popup(
            self.type_button,
            self.texture_type.get(),
            self.texture_type.set,
            close_on_outside_click=True,
        )

    def _close_type_popup(self) -> None:
        if self.type_popup is not None:
            self.type_popup.destroy()
            self.type_popup = None

    def _on_type_change(self, *_) -> None:
        self._update_type_button()
        self._edited("texture_type")

    def _update_type_button(self) -> None:
        self.type_button.config(text=self.texture_type.get() or NO_TYPE_TEXT)


def _bound_field(bound_row: BoundRow, low: str, high: str) -> Field:
    return Field(
        lambda _: dict(zip((low, high), bound_row.get())),
        lambda spec: bound_row.set(getattr(spec, low), getattr(spec, high)),
    )


def _extension_options(extension: str) -> list[tuple[str, str]]:
    # Loading accepts any text:
    # an unlisted extension gets its own segment, so that it is saved as it was loaded.
    values = EXTENSIONS if extension in EXTENSIONS else (*EXTENSIONS, extension)
    return [(value, value or ANY_EXTENSION_LABEL) for value in values]
