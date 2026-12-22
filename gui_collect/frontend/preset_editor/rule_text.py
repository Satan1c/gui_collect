"""
How rules are named in the editor: by their number in the current order, never by id.
"""

from typing import NamedTuple

from gui_collect.backend.config.rule_validation import have_same_type
from gui_collect.backend.config.texture_presets import PresetRule
from gui_collect.backend.config.texture_specs import (
    TextureSpec,
    summarize_filters,
)


class Choices(NamedTuple):
    # (value, label) pairs and the values which cannot be selected
    options: list[tuple[str, str]]
    disabled: list[str]


NO_CHOICES = Choices([], [])


def describe_rule(
    number: int, rule: PresetRule, spec: TextureSpec, numbers: dict[int, int]
) -> str:
    parts = [f"#{number} {_describe_pick(rule, spec)}"]
    for label, ids in (("depends on", rule.requires), ("not with", rule.incompatible)):
        if ids:
            others = ", ".join(f"#{n}" for n in sorted(numbers[i] for i in ids))
            parts.append(f"{label} {others}")

    return " | ".join(parts)


def number_rules(rules: list[PresetRule]) -> dict[int, int]:
    return {rule.id: number for number, rule in enumerate(rules, start=1)}


def choice_value(number: int) -> str:
    # The folded multi-select lists its values:
    # they must be what the user knows a rule by.
    return f"#{number}"


def depends_on_choices(
    rules: list[PresetRule], own: PresetRule, specs: dict[int, TextureSpec]
) -> Choices:
    """
    The rules which own can depend on: those of its own type are left out.
    """
    types = _types_by_spec(specs)
    reasons = {
        rule.id: "in Incompatible with" if rule.id in own.incompatible else ""
        for rule in rules
        if not have_same_type(own, rule, types)
    }

    return _build_choices(rules, reasons, specs)


def incompatible_choices(
    rules: list[PresetRule], own: PresetRule, specs: dict[int, TextureSpec]
) -> Choices:
    reasons = {
        rule.id: _why_not_incompatible(own, rule) for rule in rules if rule.id != own.id
    }

    return _build_choices(rules, reasons, specs)


def check_requirement_types(
    rules: list[PresetRule], specs: dict[int, TextureSpec]
) -> None:
    """
    Raise ValueError naming the first rule which depends on a rule of its own type.
    """
    types = _types_by_spec(specs)
    rules_by_id = {rule.id: rule for rule in rules}
    numbers = number_rules(rules)
    for rule in rules:
        for other_id in rule.requires:
            if have_same_type(rule, rules_by_id[other_id], types):
                raise ValueError(
                    f"#{numbers[rule.id]} depends on #{numbers[other_id]}, "
                    "which would have the same type"
                )


def _types_by_spec(specs: dict[int, TextureSpec]) -> dict[int, str]:
    return {spec_id: spec.texture_type for spec_id, spec in specs.items()}


def _why_not_incompatible(own: PresetRule, other: PresetRule) -> str:
    if other.id in own.requires:
        return "in Depends on"
    if own.id in other.requires:
        return "depends on this rule"

    return ""


def _build_choices(
    rules: list[PresetRule],
    reasons: dict[int, str],
    specs: dict[int, TextureSpec],
) -> Choices:
    """
    Choices among the rules which have an entry in reasons;
    a rule with a reason is disabled and labelled with it.
    """
    options, disabled = [], []
    for number, rule in enumerate(rules, start=1):
        if rule.id not in reasons:
            continue

        # The reason comes first: the end of a long label is cut off.
        reason = reasons[rule.id]
        value = choice_value(number)
        label = (
            f"{value} "
            + (f"({reason}) " if reason else "")
            + _describe_pick(rule, specs[rule.spec_id])
        )
        options.append((value, label))
        if reason:
            disabled.append(value)

    return Choices(options, disabled)


def _describe_pick(rule: PresetRule, spec: TextureSpec) -> str:
    slots = _describe_slots(rule.slots)
    return f"{spec.texture_type}: {slots}, {summarize_filters(spec)}"


def _describe_slots(slots: list[int]) -> str:
    return ", ".join(f"t{slot}" for slot in slots) or "any slot"
