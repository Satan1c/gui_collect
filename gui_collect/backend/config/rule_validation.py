from typing import Optional

from .texture_presets import PresetRule
from .texture_specs import TextureSpec


def validate_rules(rules: list[PresetRule], specs: list[TextureSpec]) -> None:
    """
    Check the rules of one preset against each other and the game's specs.
    """
    types_by_spec = {spec.id: spec.texture_type for spec in specs}
    rules_by_id: dict[int, PresetRule] = {}
    for rule in rules:
        validate_rule_fields(rule, types_by_spec, rules_by_id)
        rules_by_id[rule.id] = rule

    for rule in rules:
        _validate_references(rule, rules_by_id, types_by_spec)


def validate_rule_fields(
    rule: PresetRule,
    types_by_spec: dict[int, str],
    earlier_rules: dict[int, PresetRule],
) -> None:
    """
    Check everything in a rule except which rules its references point to.
    """
    if type(rule.id) is not int or rule.id < 1:
        raise ValueError("Rule id must be a whole number >= 1")
    if rule.id in earlier_rules:
        raise ValueError(f"Rule id {rule.id} is already used")
    if type(rule.spec_id) is not int or rule.spec_id not in types_by_spec:
        raise ValueError(f"No spec with id {rule.spec_id!r}")

    validate_slots(rule.slots)
    _validate_id_list("Requires", rule.requires)
    _validate_id_list("Incompatible", rule.incompatible)


def validate_slots(slots: list[int]) -> None:
    if not isinstance(slots, list) or not all(
        type(slot) is int and slot >= 0 for slot in slots
    ):
        raise ValueError("Slots must be a list of whole numbers >= 0")
    if len(set(slots)) < len(slots):
        raise ValueError("Slots must not repeat")


def describe_invalid_rule(path: str, error: object, item: dict) -> str:
    return f'Removed invalid rule from "{path}": {error}: {item!r}'


def _validate_id_list(label: str, ids: list[int]) -> None:
    if not isinstance(ids, list) or not all(type(i) is int for i in ids):
        raise ValueError(f"{label} must be a list of rule ids")
    if len(set(ids)) < len(ids):
        raise ValueError(f"{label} must not repeat a rule")


def _validate_references(
    rule: PresetRule,
    rules_by_id: dict[int, PresetRule],
    types_by_spec: dict[int, str],
) -> None:
    for other_id in rule.requires:
        problem = requirement_problem(rule, other_id, rules_by_id, types_by_spec)
        if problem:
            raise ValueError(problem)

    for other_id in rule.incompatible:
        problem = incompatibility_problem(rule, other_id, rules_by_id)
        if problem:
            raise ValueError(problem)
        if rule.id not in rules_by_id[other_id].incompatible:
            raise ValueError(
                f"Rules {rule.id} and {other_id} must both list the incompatibility"
            )


def have_same_type(
    rule: PresetRule, other: PresetRule, types_by_spec: dict[int, str]
) -> bool:
    """
    A type is assigned once, so neither rule could ever meet a requirement on the other.
    """
    return types_by_spec[rule.spec_id] == types_by_spec[other.spec_id]


def requirement_problem(
    rule: PresetRule,
    other_id: int,
    rules_by_id: dict[int, PresetRule],
    types_by_spec: dict[int, str],
) -> Optional[str]:
    if other_id == rule.id:
        return f"Rule {rule.id} cannot require itself"
    if other_id not in rules_by_id:
        return f"Rule {rule.id} requires rule {other_id}, which does not exist"
    if have_same_type(rule, rules_by_id[other_id], types_by_spec):
        return f"Rule {rule.id} cannot require rule {other_id} of its own type"

    return None


def incompatibility_problem(
    rule: PresetRule, other_id: int, rules_by_id: dict[int, PresetRule]
) -> Optional[str]:
    if other_id == rule.id:
        return f"Rule {rule.id} cannot be incompatible with itself"
    if other_id not in rules_by_id:
        return f"Rule {rule.id} is incompatible with missing rule {other_id}"
    if other_id in rule.requires or rule.id in rules_by_id[other_id].requires:
        return f"Rules {rule.id} and {other_id} cannot be required and incompatible"

    return None
