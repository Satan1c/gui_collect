import tkinter as tk
from typing import Callable, Optional

from gui_collect.backend.config.texture_presets import (
    PresetOwner,
    add_spec,
    delete_spec,
    duplicate_spec,
)
from gui_collect.backend.config.texture_specs import (
    TextureSpec,
    describe_spec,
    validate_spec,
)

from .field_binding import FieldBinding
from .rule_text import check_requirement_types
from .spec_form import SpecForm
from .widgets import (
    BG,
    create_button_row,
    create_label,
    create_listbox,
    fill_listbox,
    select_item,
    selected_index,
)


class SpecView(tk.Frame):
    """
    The game's texture specs, with a form which edits the selected one.
    """

    def __init__(
        self,
        parent,
        game_config: PresetOwner,
        accent_color: str,
        show_message: Callable[[str], None],
        on_change: Callable[[], None],
    ):
        super().__init__(parent, bg=BG)
        self.game_config = game_config
        self.show_message = show_message
        self.on_change = on_change

        self._create_widgets(accent_color)
        self._refresh()
        self._select(0 if game_config.texture_specs else None)

    def reload(self) -> None:
        # Only this view changes specs, so what it shows is still current.
        self.show_message("")

    def flush(self) -> Optional[str]:
        """
        Apply pending input. Returns the message, already shown, if a field is invalid.
        """
        return self.binding.flush()

    def _create_widgets(self, accent_color: str) -> None:
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self._create_spec_panel(accent_color).grid(
            row=0, column=0, sticky="nsew", padx=(0, 16)
        )
        self.form = SpecForm(
            self,
            accent_color,
            on_edit=lambda name: self.binding.apply(name),
            on_typed=lambda name: self.binding.check(name),
        )
        self.binding = FieldBinding(
            self.form, self._validate_spec, self._replace_spec, self.show_message
        )
        self.form.grid(row=0, column=1, sticky="new")

    def _create_spec_panel(self, accent_color: str) -> tk.Frame:
        panel = tk.Frame(self, bg=BG)
        panel.grid_rowconfigure(1, weight=1)

        create_label(panel, "Texture specs").grid(row=0, column=0, sticky="w")
        # Wide enough for a spec with several formats and size ranges.
        self.listbox = create_listbox(panel, accent_color, width=76)
        self.listbox.grid(row=1, column=0, sticky="nsew")
        self.listbox.bind("<<ListboxSelect>>", lambda _: self._show_selected())

        create_button_row(
            panel,
            (
                ("New", self._add),
                ("Duplicate", self._duplicate),
                ("Delete", self._delete),
            ),
        ).grid(row=2, column=0, sticky="w", pady=(8, 0))

        return panel

    def _refresh(self, selected: Optional[int] = None) -> None:
        rows = [describe_spec(spec) for spec in self.game_config.texture_specs]
        fill_listbox(self.listbox, rows, selected)

    def _select(self, index: Optional[int]) -> None:
        spec = None
        if index is not None:
            select_item(self.listbox, index)
            spec = self.game_config.texture_specs[index]

        self.binding.bind(spec)

    def _show_selected(self) -> None:
        index = selected_index(self.listbox)
        # Binding the shown spec again would drop the text of its invalid fields.
        if index is None or self.game_config.texture_specs[index] is self.binding.item:
            return

        if self.flush() is not None:
            shown = self.game_config.texture_specs.index(self.binding.item)
            select_item(self.listbox, shown)
            return

        self._select(index)
        self.show_message("")

    def _require_selection(self) -> Optional[TextureSpec]:
        index = selected_index(self.listbox)
        if index is None:
            self.show_message("Select a spec first")
            return None

        return self.game_config.texture_specs[index]

    def _commit(self, selected: Optional[int]) -> None:
        self.show_message("")
        self._refresh()
        self._select(selected)
        self.on_change()

    def _other_specs(self, spec_id: int) -> list[TextureSpec]:
        return [spec for spec in self.game_config.texture_specs if spec.id != spec_id]

    def _validate_spec(self, spec: TextureSpec) -> None:
        validate_spec(spec, self._other_specs(spec.id))

    def _replace_spec(self, old: TextureSpec, new: TextureSpec) -> TextureSpec:
        specs = [new if s is old else s for s in self.game_config.texture_specs]
        self._check_presets(specs)

        self.game_config.texture_specs = specs
        self._refresh(specs.index(new))
        self.on_change()

        return new

    def _check_presets(self, specs: list[TextureSpec]) -> None:
        """
        A new type must not leave any rule depending on a rule of the same type.
        """
        specs_by_id = {spec.id: spec for spec in specs}
        for preset in self.game_config.texture_presets:
            try:
                check_requirement_types(preset.rules, specs_by_id)
            except ValueError as error:
                raise ValueError(f'in preset "{preset.name}", {error}') from error

    def _add(self) -> None:
        if self.flush() is not None:
            return

        add_spec(self.game_config)
        self._commit(len(self.game_config.texture_specs) - 1)

    def _duplicate(self) -> None:
        if self.flush() is not None:
            return

        spec = self._require_selection()
        if spec is None:
            return

        duplicate_spec(self.game_config, spec)
        self._commit(len(self.game_config.texture_specs) - 1)

    def _delete(self) -> None:
        spec = self._require_selection()
        if spec is None:
            return

        index = selected_index(self.listbox)
        try:
            delete_spec(self.game_config, spec.id)
        except ValueError as error:
            self.show_message(str(error))
            return

        remaining = len(self.game_config.texture_specs)
        self._commit(min(index, remaining - 1) if remaining else None)
