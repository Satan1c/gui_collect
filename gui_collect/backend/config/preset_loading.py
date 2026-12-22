"""
Build specs and presets from config.json data.
Invalid items are reported and dropped, and the valid ones are kept.
"""

from typing import Callable, NamedTuple, Optional

from .legacy_presets import convert_legacy_rules, is_legacy_preset
from .rule_validation import (
    describe_invalid_rule,
    incompatibility_problem,
    requirement_problem,
    validate_rule_fields,
)
from .texture_presets import PresetRule, TexturePreset, validate_preset_name
from .texture_specs import TextureSpec, validate_spec


class LoadedPresets(NamedTuple):
    specs: list[TextureSpec]
    presets: list[TexturePreset]
    # True if anything in the data was dropped or repaired
    changed_invalid_data: bool
    converted_count: int


def load_presets(
    raw_specs: object, raw_presets: object, game_path: str
) -> LoadedPresets:
    problems: list[str] = []
    specs = _parse_specs(raw_specs, f"{game_path}/texture_specs", problems)

    presets: list[TexturePreset] = []
    converted_count = 0
    presets_path = f"{game_path}/texture_presets"
    for item in _as_list(raw_presets, presets_path, problems):
        try:
            preset, rule_items = _parse_preset(item, presets)
            rules_path = f"{presets_path}/{preset.name}"
            if is_legacy_preset(rule_items):
                preset.rules = convert_legacy_rules(
                    rule_items, specs, rules_path, problems
                )
                converted_count += 1
            else:
                preset.rules = _parse_rules(rule_items, specs, rules_path, problems)
            presets.append(preset)
        except (TypeError, ValueError) as error:
            problems.append(
                f'Removed invalid preset from "{presets_path}": {error}: {item!r}'
            )

    for problem in problems:
        print(f"\t- {problem}")

    return LoadedPresets(specs, presets, bool(problems), converted_count)


def _as_list(raw: object, path: str, problems: list[str]) -> list:
    if isinstance(raw, list):
        return raw

    problems.append(f'Removed invalid value of "{path}": expected a list')
    return []


def _parse_specs(raw: object, path: str, problems: list[str]) -> list[TextureSpec]:
    specs: list[TextureSpec] = []
    for item in _as_list(raw, path, problems):
        try:
            if not isinstance(item, dict):
                raise ValueError("expected an object")
            # Specs had a name before the first release of this format.
            fields = {key: item[key] for key in item if key != "name"}
            spec = TextureSpec(**fields)
            validate_spec(spec, specs)
            specs.append(spec)
        except (TypeError, ValueError) as error:
            problems.append(f'Removed invalid spec from "{path}": {error}: {item!r}')

    return specs


def _parse_preset(
    item: object, presets: list[TexturePreset]
) -> tuple[TexturePreset, list[dict]]:
    """
    The preset without its rules, which are returned as found in the data.
    """
    if not isinstance(item, dict):
        raise ValueError("expected an object")

    preset = TexturePreset(**item)
    validate_preset_name(preset.name, presets)
    rule_items, preset.rules = preset.rules, []
    if not isinstance(rule_items, list) or not all(
        isinstance(rule, dict) for rule in rule_items
    ):
        raise ValueError("rules must be a list of objects")

    return preset, rule_items


def _parse_rules(
    items: list[dict], specs: list[TextureSpec], path: str, problems: list[str]
) -> list[PresetRule]:
    types_by_spec = {spec.id: spec.texture_type for spec in specs}
    rules_by_id: dict[int, PresetRule] = {}
    for item in items:
        try:
            rule = PresetRule(**item)
            validate_rule_fields(rule, types_by_spec, rules_by_id)
            rules_by_id[rule.id] = rule
        except (TypeError, ValueError) as error:
            problems.append(describe_invalid_rule(path, error, item))

    _repair_references(rules_by_id, types_by_spec, path, problems)

    return list(rules_by_id.values())


def _repair_references(
    rules_by_id: dict[int, PresetRule],
    types_by_spec: dict[int, str],
    path: str,
    problems: list[str],
) -> None:
    """
    Drop the references which are invalid, then list each incompatibility on both rules.
    """
    for rule in rules_by_id.values():
        rule.requires = _valid_references(
            rule.requires,
            lambda i: requirement_problem(rule, i, rules_by_id, types_by_spec),
            path,
            problems,
        )

    for rule in rules_by_id.values():
        rule.incompatible = _valid_references(
            rule.incompatible,
            lambda i: incompatibility_problem(rule, i, rules_by_id),
            path,
            problems,
        )

    _mirror_incompatibilities(rules_by_id, path, problems)


def _valid_references(
    ids: list[int],
    find_problem: Callable[[int], Optional[str]],
    path: str,
    problems: list[str],
) -> list[int]:
    valid = []
    for other_id in ids:
        problem = find_problem(other_id)
        if problem is None:
            valid.append(other_id)
        else:
            problems.append(f'Removed invalid reference from "{path}": {problem}')

    return valid


def _mirror_incompatibilities(
    rules_by_id: dict[int, PresetRule], path: str, problems: list[str]
) -> None:
    for rule in rules_by_id.values():
        for other_id in rule.incompatible:
            other = rules_by_id[other_id]
            if rule.id not in other.incompatible:
                other.incompatible.append(rule.id)
                problems.append(
                    f'Added missing incompatibility to "{path}": '
                    f"rule {other_id} with rule {rule.id}"
                )
