import tkinter as tk
from typing import Callable, Optional

from gui_collect.backend.config.texture_presets import (
    PresetOwner,
    TexturePreset,
    add_preset,
    delete_preset,
    duplicate_preset,
    rename_preset,
)

from .rule_list import RuleList
from .widgets import (
    BG,
    bind_commit,
    create_button_row,
    create_entry,
    create_label,
    create_listbox,
    fill_listbox,
    select_item,
    selected_index,
)


class PresetView(tk.Frame):
    """
    The game's presets, with the rules of the selected one.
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
        # The preset whose name is in the name entry
        self.named_preset: Optional[TexturePreset] = None

        self._create_widgets(accent_color)
        self._refresh_presets(0 if game_config.texture_presets else None)

    def reload(self) -> None:
        self.rule_list.reload()

    def flush(self) -> Optional[str]:
        """
        Apply pending input. Returns the message to show if some of it can't be.
        """
        name_error = self._apply_name()

        return self.rule_list.flush() or name_error

    def _create_widgets(self, accent_color: str) -> None:
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self._create_preset_panel(accent_color).grid(
            row=0, column=0, sticky="nsew", padx=(0, 8)
        )
        self.rule_list = RuleList(
            self,
            self.game_config,
            accent_color,
            show_message=self.show_message,
            on_change=self.on_change,
        )
        self.rule_list.grid(row=0, column=1, sticky="nsew")

    def _create_preset_panel(self, accent_color: str) -> tk.Frame:
        panel = tk.Frame(self, bg=BG)
        panel.grid_rowconfigure(1, weight=1)

        create_label(panel, "Presets").grid(row=0, column=0, sticky="w")
        self.listbox = create_listbox(panel, accent_color, width=28)
        self.listbox.grid(row=1, column=0, sticky="nsew")
        self.listbox.bind(
            "<<ListboxSelect>>", lambda _: self._after_naming(self._show_selected)
        )

        self.name_var = tk.StringVar(self)
        entry = create_entry(panel, self.name_var, width=28)
        entry.grid(row=2, column=0, sticky="we", pady=8)
        bind_commit(entry, self._commit_name)

        create_button_row(
            panel,
            (
                ("Add", lambda: self._after_naming(self._add)),
                ("Duplicate", lambda: self._after_naming(self._duplicate)),
                ("Delete", self._delete),
            ),
        ).grid(row=3, column=0, sticky="w")

        return panel

    def _selected_preset(self) -> Optional[TexturePreset]:
        index = selected_index(self.listbox)
        return None if index is None else self.game_config.texture_presets[index]

    def _require_preset(self) -> Optional[TexturePreset]:
        preset = self._selected_preset()
        if preset is None:
            self.show_message("Select a preset first")

        return preset

    def _refresh_presets(self, selected: Optional[int]) -> None:
        names = [preset.name for preset in self.game_config.texture_presets]
        fill_listbox(self.listbox, names, selected)
        self._show_selected()

    def _show_selected(self) -> None:
        preset = self._selected_preset()
        self.named_preset = preset
        self.name_var.set(preset.name if preset else "")
        self.rule_list.load(preset)
        self.show_message("")

    def _commit(self, preset: Optional[TexturePreset]) -> None:
        presets = self.game_config.texture_presets
        self._refresh_presets(None if preset is None else presets.index(preset))
        self.on_change()

    def _add(self) -> None:
        self._commit(add_preset(self.game_config))

    def _apply_name(self) -> Optional[str]:
        """
        Rename the preset to the entry's text. Returns the message to show if it can't be.
        """
        preset = self.named_preset
        old_name = preset.name if preset else ""
        entered = self.name_var.get()
        name = entered.strip()
        # A stored name may have surrounding spaces: an untouched entry is not a rename.
        if old_name in (entered, name):
            return None

        try:
            if preset is None:
                raise ValueError("Select a preset first")
            rename_preset(self.game_config, preset, name)
        except ValueError as error:
            self.name_var.set(old_name)
            return str(error)

        self._relabel(preset)
        self.show_message("")
        self.on_change()
        return None

    def _relabel(self, preset: TexturePreset) -> None:
        # Refreshing the whole list would reload the rule form and drop its unsaved input.
        index = self.game_config.texture_presets.index(preset)
        was_selected = self.listbox.selection_includes(index)

        self.listbox.delete(index)
        self.listbox.insert(index, preset.name)
        if was_selected:
            select_item(self.listbox, index)

    def _commit_name(self) -> None:
        error = self._apply_name()
        if error:
            self.show_message(error)

    def _after_naming(self, action: Callable[[], None]) -> None:
        # Clicking a button keeps the focus in the entry,
        # and a listbox reports the selection before it takes the focus:
        # pending input must be applied before either one acts.
        error = self.flush()
        if error is None or self.named_preset is None:
            action()
        else:
            presets = self.game_config.texture_presets
            select_item(self.listbox, presets.index(self.named_preset))

        # Shown last because the action clears the message.
        if error:
            self.show_message(error)

    def _duplicate(self) -> None:
        preset = self._require_preset()
        if preset is not None:
            self._commit(duplicate_preset(self.game_config, preset))

    def _delete(self) -> None:
        preset = self._require_preset()
        if preset is None:
            return

        delete_preset(self.game_config, preset)
        self._commit(None)
