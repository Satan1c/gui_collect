from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Optional, Protocol

from .texture_specs import (
    TEXTURE_TYPES,
    TextureSpec,
    describe_spec,
    next_free_id,
    unique_name,
)

# The dropdown entry for no preset, so no preset may take this name.
NO_PRESET_LABEL = "None"

NEW_SPEC_EXTENSION = "dds"


@dataclass
class PresetRule:
    """
    Picks a texture which fits the spec. An empty slots list allows any slot,
    otherwise slots are listed in order of preference.
    requires and incompatible hold ids of rules of the same preset:
    for each texture type among the required rules, one of that type must match,
    and no two incompatible rules match together.
    """

    id: int
    spec_id: int
    slots: list[int] = field(default_factory=list)
    requires: list[int] = field(default_factory=list)
    incompatible: list[int] = field(default_factory=list)

    def __post_init__(self):
        for name in ("slots", "requires", "incompatible"):
            value = getattr(self, name)
            if value is None or value == "":
                setattr(self, name, [])


@dataclass
class TexturePreset:
    name: str
    rules: list[PresetRule] = field(default_factory=list)


class PresetOwner(Protocol):
    """
    The part of a game config which the functions below read and change.
    """

    texture_specs: list[TextureSpec]
    texture_presets: list[TexturePreset]
    active_texture_preset: str


def validate_preset_name(name: str, presets: list[TexturePreset]) -> None:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Preset name is required")
    if name.strip().casefold() == NO_PRESET_LABEL.casefold():
        raise ValueError(f'"{NO_PRESET_LABEL}" is reserved for using no preset')
    if any(preset.name == name for preset in presets):
        raise ValueError(f'A preset named "{name}" already exists')


def find_preset(game_config: PresetOwner, name: str) -> Optional[TexturePreset]:
    return next((p for p in game_config.texture_presets if p.name == name), None)


def add_preset(game_config: PresetOwner) -> TexturePreset:
    name = unique_name("New preset", game_config.texture_presets)
    preset = TexturePreset(name)
    game_config.texture_presets.append(preset)
    return preset


def duplicate_preset(game_config: PresetOwner, preset: TexturePreset) -> TexturePreset:
    name = unique_name(f"{preset.name} copy", game_config.texture_presets)
    duplicate = TexturePreset(name, deepcopy(preset.rules))
    game_config.texture_presets.append(duplicate)
    return duplicate


def rename_preset(game_config: PresetOwner, preset: TexturePreset, name: str) -> None:
    if name == preset.name:
        return

    validate_preset_name(name, game_config.texture_presets)
    if game_config.active_texture_preset == preset.name:
        game_config.active_texture_preset = name
    preset.name = name


def delete_preset(game_config: PresetOwner, preset: TexturePreset) -> None:
    game_config.texture_presets.remove(preset)
    if game_config.active_texture_preset == preset.name:
        game_config.active_texture_preset = ""


def find_rule(preset: TexturePreset, rule_id: int) -> PresetRule:
    rule = next((rule for rule in preset.rules if rule.id == rule_id), None)
    if rule is None:
        raise ValueError(f"No rule with id {rule_id}")

    return rule


def set_incompatible(
    preset: TexturePreset, first_id: int, second_id: int, incompatible: bool
) -> None:
    """
    Set or clear an incompatibility on both rules of the pair.
    """
    first, second = find_rule(preset, first_id), find_rule(preset, second_id)
    if incompatible:
        _check_can_be_incompatible(first, second)

    for rule, other in ((first, second), (second, first)):
        if not incompatible:
            rule.incompatible = [i for i in rule.incompatible if i != other.id]
        elif other.id not in rule.incompatible:
            rule.incompatible.append(other.id)


def _check_can_be_incompatible(first: PresetRule, second: PresetRule) -> None:
    if first.id == second.id:
        raise ValueError("A rule cannot be incompatible with itself")
    if second.id in first.requires or first.id in second.requires:
        raise ValueError("Rules which require each other cannot be incompatible")


def delete_rule(preset: TexturePreset, rule_id: int) -> None:
    """
    Remove a rule and every reference to it.
    """
    preset.rules.remove(find_rule(preset, rule_id))
    for rule in preset.rules:
        rule.requires = [i for i in rule.requires if i != rule_id]
        rule.incompatible = [i for i in rule.incompatible if i != rule_id]


def add_spec(game_config: PresetOwner) -> TextureSpec:
    specs = game_config.texture_specs
    spec = TextureSpec(
        next_free_id(specs), _unused_texture_type(specs), extension=NEW_SPEC_EXTENSION
    )
    specs.append(spec)
    return spec


def duplicate_spec(game_config: PresetOwner, spec: TextureSpec) -> TextureSpec:
    specs = game_config.texture_specs
    duplicate = replace(deepcopy(spec), id=next_free_id(specs))
    specs.append(duplicate)
    return duplicate


def _unused_texture_type(specs: list[TextureSpec]) -> str:
    """
    The first known type which no spec has, or the first one if all are taken.
    """
    taken = {spec.texture_type for spec in specs}
    unused = (name for name in TEXTURE_TYPES if name not in taken)
    return next(unused, TEXTURE_TYPES[0])


def presets_using_spec(game_config: PresetOwner, spec_id: int) -> list[str]:
    return [
        preset.name
        for preset in game_config.texture_presets
        if any(rule.spec_id == spec_id for rule in preset.rules)
    ]


def delete_spec(game_config: PresetOwner, spec_id: int) -> None:
    spec = next((s for s in game_config.texture_specs if s.id == spec_id), None)
    if spec is None:
        raise ValueError(f"No spec with id {spec_id}")

    users = presets_using_spec(game_config, spec_id)
    if users:
        names = ", ".join(f'"{name}"' for name in users)
        raise ValueError(f'"{describe_spec(spec)}" is used by presets: {names}')

    game_config.texture_specs.remove(spec)
