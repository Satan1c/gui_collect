"""
Presets saved before texture specs existed:
each rule held a texture type, its filters, slots and the types it requires.
"""

from dataclasses import replace
from typing import NamedTuple

from .rule_validation import describe_invalid_rule, validate_slots
from .texture_presets import PresetRule
from .texture_specs import (
    TextureSpec,
    is_valid_texture_type,
    next_free_id,
    validate_filters,
)


class LegacyRule(NamedTuple):
    # The rule as found in the data
    item: dict
    # A spec without id
    filters: TextureSpec
    slots: list[int]
    required_types: list[str]


def is_legacy_preset(rules: list[dict]) -> bool:
    # A stray texture_type must not turn a preset with specs into a legacy one.
    return any("texture_type" in rule for rule in rules) and not any(
        "spec_id" in rule for rule in rules
    )


def convert_legacy_rules(
    items: list[dict], specs: list[TextureSpec], path: str, problems: list[str]
) -> list[PresetRule]:
    """
    Convert the rules of one preset, adding the specs they need to specs.
    Invalid rules are added to problems and left out.
    """
    parsed = _parse_legacy_rules(items, path, problems)
    rules = _drop_unmeetable_rules(parsed, path, problems)
    ids_by_type: dict[str, list[int]] = {}
    for rule_id, rule in enumerate(rules, start=1):
        ids_by_type.setdefault(rule.filters.texture_type, []).append(rule_id)

    return [
        PresetRule(
            id=rule_id,
            spec_id=_find_or_add_spec(rule.filters, specs).id,
            slots=rule.slots,
            requires=sorted(i for t in rule.required_types for i in ids_by_type[t]),
        )
        for rule_id, rule in enumerate(rules, start=1)
    ]


def _parse_legacy_rules(
    items: list[dict], path: str, problems: list[str]
) -> list[LegacyRule]:
    rules = []
    for item in items:
        try:
            rules.append(_parse_legacy_rule(item))
        except (TypeError, ValueError) as error:
            problems.append(describe_invalid_rule(path, error, item))

    return rules


def _parse_legacy_rule(item: dict) -> LegacyRule:
    filters = dict(item)
    slots = filters.pop("slots", [])
    required = filters.pop("requires", [])
    slots = [] if slots is None or slots == "" else slots
    required = [] if required is None or required == "" else required

    spec = TextureSpec(id=0, **filters)
    validate_filters(spec)
    validate_slots(slots)
    _validate_required_types(spec.texture_type, required)

    return LegacyRule(item, spec, slots, required)


def _validate_required_types(texture_type: str, required: list[str]) -> None:
    if not isinstance(required, list) or not all(
        isinstance(name, str) and is_valid_texture_type(name) for name in required
    ):
        raise ValueError("Requires must be a list of texture types")
    if len(set(required)) < len(required):
        raise ValueError("Requires must not repeat a type")
    if texture_type in required:
        raise ValueError("A rule cannot require its own type")


def _drop_unmeetable_rules(
    rules: list[LegacyRule], path: str, problems: list[str]
) -> list[LegacyRule]:
    """
    Drop the rules which require a type that no rule has.
    Each drop may remove the last rule of a type, so this repeats until none is left.
    """
    while True:
        types = {rule.filters.texture_type for rule in rules}
        kept = []
        for rule in rules:
            missing = next((t for t in rule.required_types if t not in types), None)
            if missing is None:
                kept.append(rule)
                continue

            error = f"requires {missing}, but no rule has that type"
            problems.append(describe_invalid_rule(path, error, rule.item))

        if len(kept) == len(rules):
            return kept

        rules = kept


def _find_or_add_spec(filters: TextureSpec, specs: list[TextureSpec]) -> TextureSpec:
    for spec in specs:
        if replace(filters, id=spec.id) == spec:
            return spec

    spec = replace(filters, id=next_free_id(specs))
    specs.append(spec)

    return spec
