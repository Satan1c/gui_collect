import tkinter as tk
from copy import deepcopy
from typing import Callable, Optional

from gui_collect.backend.config.rule_validation import (
    validate_rule_fields,
    validate_rules,
)
from gui_collect.backend.config.texture_presets import (
    PresetOwner,
    PresetRule,
    TexturePreset,
    delete_rule,
    set_incompatible,
)
from gui_collect.backend.config.texture_specs import TextureSpec, next_free_id

from .field_binding import FieldBinding
from .rule_form import RuleForm
from .rule_text import (
    NO_CHOICES,
    check_requirement_types,
    depends_on_choices,
    describe_rule,
    incompatible_choices,
    number_rules,
)
from .widgets import (
    BG,
    create_button_row,
    create_label,
    create_listbox,
    fill_listbox,
    select_item,
    selected_index,
)

NO_SPEC_MESSAGE = "Add a texture spec first, in the Texture specs view"


class RuleList(tk.Frame):
    """
    Ordered rules of one preset, with a form which edits the selected one.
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
        self.preset: Optional[TexturePreset] = None
        self._create_widgets(accent_color)

    def _create_widgets(self, accent_color: str) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        create_label(self, "Rules, applied from top to bottom").grid(
            row=0, column=0, sticky="w"
        )
        self.listbox = create_listbox(self, accent_color, width=60)
        self.listbox.grid(row=1, column=0, sticky="nsew")
        self.listbox.bind("<<ListboxSelect>>", lambda _: self._show_selected())

        self.form = RuleForm(
            self,
            accent_color,
            on_edit=lambda name: self.binding.apply(name),
            on_typed=lambda name: self.binding.check(name),
        )
        self.binding = FieldBinding(
            self.form, self._validate_rule, self._replace_rule, self.show_message
        )
        self.form.grid(row=2, column=0, sticky="we", pady=8)

        create_button_row(
            self,
            (
                ("Add rule", self.add),
                ("Delete rule", self.delete),
                ("Move up", lambda: self.move(-1)),
                ("Move down", lambda: self.move(1)),
            ),
        ).grid(row=3, column=0, sticky="w")

    def load(self, preset: Optional[TexturePreset]) -> None:
        self.preset = preset
        self._refresh()
        self._select(0 if preset and preset.rules else None)

    def reload(self) -> None:
        """
        Show the preset again after its specs may have changed, keeping the selection.
        """
        index = selected_index(self.listbox)
        self._refresh()
        self._select(index)

    def flush(self) -> Optional[str]:
        """
        Apply pending input. Returns the message, already shown, if a field is invalid.
        """
        return self.binding.flush()

    def _specs_by_id(self) -> dict[int, TextureSpec]:
        return {spec.id: spec for spec in self.game_config.texture_specs}

    def _refresh(self, selected: Optional[int] = None) -> None:
        rules = self.preset.rules if self.preset else []
        specs, numbers = self._specs_by_id(), number_rules(rules)
        rows = [
            describe_rule(numbers[rule.id], rule, specs[rule.spec_id], numbers)
            for rule in rules
        ]
        fill_listbox(self.listbox, rows, selected)

    def _refresh_choices(self, rule: Optional[PresetRule]) -> None:
        numbers, depends_on, incompatible = {}, NO_CHOICES, NO_CHOICES
        if rule is not None:
            numbers = number_rules(self.preset.rules)
            specs = self._specs_by_id()
            depends_on = depends_on_choices(self.preset.rules, rule, specs)
            incompatible = incompatible_choices(self.preset.rules, rule, specs)

        self.form.set_choices(
            self.game_config.texture_specs, numbers, depends_on, incompatible
        )

    def _select(self, index: Optional[int]) -> None:
        rule = None
        if index is not None:
            select_item(self.listbox, index)
            rule = self.preset.rules[index]

        self._refresh_choices(rule)
        self.binding.bind(rule)

    def _show_selected(self) -> None:
        index = selected_index(self.listbox)
        # Binding the shown rule again would drop the text of its invalid fields.
        if index is None or self.preset.rules[index] is self.binding.item:
            return

        if self.flush() is not None:
            select_item(self.listbox, self.preset.rules.index(self.binding.item))
            return

        self._select(index)
        self.show_message("")

    def _require_preset(self) -> bool:
        if self.preset is None:
            self.show_message("Add or select a preset first")

        return self.preset is not None

    def _require_selection(self) -> Optional[int]:
        index = selected_index(self.listbox)
        if index is None:
            self.show_message("Select a rule first")

        return index

    def _commit(self, selected: Optional[int]) -> None:
        self.show_message("")
        self._refresh()
        self._select(selected)
        self.on_change()

    def _validate_rule(self, rule: PresetRule) -> None:
        # References are checked against the whole preset when the rule is stored.
        types = {spec.id: spec.texture_type for spec in self.game_config.texture_specs}
        validate_rule_fields(rule, types, {})

    def _replace_rule(self, old: PresetRule, new: PresetRule) -> PresetRule:
        # By identity: two rules of a preset may be equal.
        index = next(i for i, rule in enumerate(self.preset.rules) if rule is old)
        rules = deepcopy(self.preset.rules)
        rules[index] = new
        _mirror_incompatibilities(rules, new)

        check_requirement_types(rules, self._specs_by_id())
        validate_rules(rules, self.game_config.texture_specs)

        self.preset.rules = rules
        self._refresh(index)
        self._refresh_choices(new)
        self.on_change()

        return new

    def add(self) -> None:
        if not self._require_preset() or self.flush() is not None:
            return

        specs = self.game_config.texture_specs
        if not specs:
            self.show_message(NO_SPEC_MESSAGE)
            return

        rules = self.preset.rules
        used = {self._specs_by_id()[rule.spec_id].texture_type for rule in rules}
        spec = next((s for s in specs if s.texture_type not in used), specs[0])
        rules.append(PresetRule(next_free_id(rules), spec.id))
        self._commit(len(rules) - 1)

    def delete(self) -> None:
        index = self._require_selection()
        if index is None:
            return

        delete_rule(self.preset, self.preset.rules[index].id)
        rules = self.preset.rules
        self._commit(min(index, len(rules) - 1) if rules else None)

    def move(self, offset: int) -> None:
        index = self._require_selection()
        if index is None or not 0 <= index + offset < len(self.preset.rules):
            return
        if self.flush() is not None:
            return

        rules = self.preset.rules
        rules[index], rules[index + offset] = rules[index + offset], rules[index]
        self._commit(index + offset)


def _mirror_incompatibilities(rules: list[PresetRule], edited: PresetRule) -> None:
    preset = TexturePreset("", rules)
    for other in rules:
        if other.id != edited.id:
            incompatible = other.id in edited.incompatible
            set_incompatible(preset, edited.id, other.id, incompatible)
