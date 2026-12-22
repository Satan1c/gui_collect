import re
import tkinter as tk
from functools import partial
from typing import Callable

from gui_collect.backend.config.texture_presets import PresetRule
from gui_collect.backend.config.texture_specs import TextureSpec

from ..xtk.FoldableMultiSelect import FoldableMultiSelect
from .form import Field, FieldForm, multi_select_field
from .rule_text import Choices, choice_value
from .spec_select import SpecSelect
from .widgets import bind_commit, create_entry, create_label

# Accepts "2", "t2" and "ps-t2", which is how the texture grid labels a slot.
SLOT_PATTERN = re.compile(r"(?:(?:ps-)?t)?(\d+)", re.IGNORECASE)
DEPENDS_HINT = 'Several rules of one type in "Depends on" mean any of them.'


class RuleForm(FieldForm):
    """
    Inputs for one preset rule. No slot allows any slot.
    """

    TYPED_FIELDS = ("slots",)
    blank_item = PresetRule(id=0, spec_id=0)

    def __init__(
        self,
        parent,
        accent_color: str,
        on_edit: Callable[[str], None],
        on_typed: Callable[[str], None],
    ):
        super().__init__(parent, on_edit, on_typed)
        self.slots = tk.StringVar(self)
        self.spec_select = SpecSelect(self, accent_color, partial(self._edited, "spec"))
        self.slots_entry = create_entry(self, self.slots, 24)
        self.requires_select = self._create_reference_select(
            "Depends on", "requires", accent_color
        )
        self.incompatible_select = self._create_reference_select(
            "Incompatible with", "incompatible", accent_color
        )
        self._shown_choices: dict[FoldableMultiSelect, Choices] = {}
        self._numbers: dict[int, int] = {}

        self._create_widgets()
        self.fields = self._create_fields()

        bind_commit(self.slots_entry, partial(self._edited, "slots"))
        self.slots.trace_add("write", lambda *_: self._typed("slots"))

    def set_choices(
        self,
        specs: list[TextureSpec],
        numbers: dict[int, int],
        depends_on: Choices,
        incompatible: Choices,
    ) -> None:
        """
        Set what the rule about to be shown can pick, and the current numbers of the rules.
        """
        self._numbers = numbers
        self.spec_select.set_specs(specs)
        for select, choices in (
            (self.requires_select, depends_on),
            (self.incompatible_select, incompatible),
        ):
            # Unchanged options are kept: setting them scrolls the list back to the top.
            if self._shown_choices.get(select) != choices:
                self._shown_choices[select] = choices
                select.set_options(choices.options, disabled=choices.disabled)

    def set_enabled(self, enabled: bool) -> None:
        self.slots_entry.config(state="normal" if enabled else "disabled")
        for widget in (
            self.spec_select,
            self.requires_select,
            self.incompatible_select,
        ):
            widget.set_enabled(enabled)

    def _create_reference_select(
        self, title: str, name: str, accent_color: str
    ) -> FoldableMultiSelect:
        return FoldableMultiSelect(
            self,
            title,
            empty_text="None",
            on_change=partial(self._edited, name),
            accent_color=accent_color,
        )

    def _create_widgets(self) -> None:
        self._create_row(0, "spec", "Spec", self.spec_select, sticky="we")
        self._create_row(1, "slots", "Slot (e.g. 2 or t2)", self.slots_entry)
        self._create_wide_row(2, self.requires_select)

        hint = create_label(self, DEPENDS_HINT, font=("Arial", 10))
        self._create_wide_row(3, hint)

        self._create_wide_row(4, self.incompatible_select)

    def _create_fields(self) -> dict[str, Field]:
        return {
            "spec": Field(
                lambda _: {"spec_id": self.spec_select.get()},
                lambda rule: self.spec_select.set(rule.spec_id),
            ),
            "slots": Field(
                lambda _: {"slots": _parse_slots(self.slots.get())},
                lambda rule: self.slots.set(", ".join(map(str, rule.slots))),
            ),
            "requires": self._reference_field(self.requires_select, "requires"),
            "incompatible": self._reference_field(
                self.incompatible_select, "incompatible"
            ),
        }

    def _reference_field(self, select: FoldableMultiSelect, name: str) -> Field:
        return multi_select_field(
            select,
            name,
            to_item=self._rule_id,
            to_value=lambda rule_id: choice_value(self._numbers[rule_id]),
        )

    def _rule_id(self, value: str) -> int:
        return next(i for i, n in self._numbers.items() if choice_value(n) == value)

    def _reset_inputs(self) -> None:
        self.spec_select.close()
        for select in (self.requires_select, self.incompatible_select):
            select.set_expanded(False)


def _parse_slots(text: str) -> list[int]:
    return [_parse_slot(token) for token in re.split(r"[,\s]+", text) if token]


def _parse_slot(token: str) -> int:
    match = SLOT_PATTERN.fullmatch(token)
    if match is None:
        raise ValueError(f'Slots: "{token}" is not a slot number such as 2 or t2')

    return int(match.group(1))
