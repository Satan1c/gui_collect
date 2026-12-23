from collections import Counter
from fnmatch import fnmatchcase
from functools import partial
from itertools import chain
from typing import Iterable, Iterator, Optional

from gui_collect.backend.config.texture_presets import PresetRule, TexturePreset
from gui_collect.backend.config.texture_specs import TextureSpec

from .structs import Component, Texture

UNKNOWN_DIMENSIONS = (1, 1)
UNKNOWN_FORMAT = "???"


def match_textures(
    textures: Iterable[Texture],
    preset: TexturePreset,
    specs: Iterable[TextureSpec],
) -> list[tuple[Texture, str]]:
    """
    Match a preset against the textures of one draw call.
    """
    specs_by_id = {spec.id: spec for spec in specs}
    matches = _run_until_stable(textures, preset.rules, specs_by_id)

    return [(t, specs_by_id[rule.spec_id].texture_type) for t, rule in matches]


def match_best_draw(
    draws: dict[str, list[Texture]],
    preset: TexturePreset,
    specs: Iterable[TextureSpec],
) -> tuple[str, list[tuple[Texture, str]]]:
    """
    Match a preset against each draw call of one component part on its own.
    Return the ID and matches of the draw call with the most matched rules:
    on a tie, the first one.
    """
    matches_by_draw = {
        draw_id: match_textures(textures, preset, specs)
        for draw_id, textures in draws.items()
    }
    best_id = max(matches_by_draw, key=lambda draw_id: len(matches_by_draw[draw_id]))

    return best_id, matches_by_draw[best_id]


def _run_until_stable(
    textures: Iterable[Texture],
    rules: list[PresetRule],
    specs_by_id: dict[int, TextureSpec],
) -> list[tuple[Texture, PresetRule]]:
    """
    Run the rules until all requirements are met and no matched rules are incompatible.
    """
    textures = list(textures)
    types_by_rule = {rule.id: specs_by_id[rule.spec_id].texture_type for rule in rules}
    possible = _possible_rules(rules, types_by_rule)
    candidates = {
        rule.id: _rank_candidates(textures, specs_by_id[rule.spec_id], rule.slots)
        for rule in possible
    }

    # A dropped rule stays out for good.
    # An overruled one is considered again after a drop: the rule it lost to may be gone.
    dropped: set[int] = set()
    overruled: set[int] = set()

    # Each pass drops a rule, or overrules one until the next drop, so this ends.
    while True:
        active = [rule for rule in possible if rule.id not in dropped | overruled]
        matches = _run_rules(active, candidates, types_by_rule)

        # Requirements come first: a conflict with an unmet rule must not count.
        if unmet := _unmet_rule_ids(matches, types_by_rule):
            dropped |= unmet
            overruled = set()
        elif conflicts := _overruled_ids(matches):
            overruled |= conflicts
        else:
            return matches


def _possible_rules(
    rules: list[PresetRule], types_by_rule: dict[int, str]
) -> list[PresetRule]:
    """
    Leave out the rules which need two incompatible rules:
    they can never apply, but could get other rules dropped or overruled.
    """
    rules_by_id = {rule.id: rule for rule in rules}

    possible = []
    for rule in rules:
        needed_ids = _needed_rule_ids(rule, rules_by_id, types_by_rule)
        excluded_ids = {i for n in needed_ids for i in rules_by_id[n].incompatible}
        if needed_ids.isdisjoint(excluded_ids):
            possible.append(rule)

    return possible


def _needed_rule_ids(
    rule: PresetRule, rules_by_id: dict[int, PresetRule], types_by_rule: dict[int, str]
) -> set[int]:
    """
    The rule itself and the rules it cannot do without, directly or through other rules.
    Of several required rules of one type any one is enough, so none of them counts.
    """
    needed_ids: set[int] = set()
    pending = [rule.id]

    while pending:
        rule_id = pending.pop()
        if rule_id in needed_ids:
            continue

        needed_ids.add(rule_id)
        required = rules_by_id[rule_id].requires
        type_counts = Counter(types_by_rule[i] for i in required)
        pending += [i for i in required if type_counts[types_by_rule[i]] == 1]

    return needed_ids


def _rank_candidates(
    textures: list[Texture], spec: TextureSpec, slots: list[int]
) -> list[Texture]:
    """
    The textures a rule could pick, best first.
    """
    fitting = [t for t in textures if _satisfies(t, spec, slots)]
    return sorted(fitting, key=partial(_rank, preferred_slots=slots))


def _unmet_rule_ids(
    matches: list[tuple[Texture, PresetRule]], types_by_rule: dict[int, str]
) -> set[int]:
    """
    The matched rules which require a type that none of their required rules has filled.
    """
    matched_ids = {rule.id for _, rule in matches}

    unmet = set()
    for _, rule in matches:
        required = {types_by_rule[i] for i in rule.requires}
        met = {types_by_rule[i] for i in rule.requires if i in matched_ids}
        if required != met:
            unmet.add(rule.id)

    return unmet


def _overruled_ids(matches: list[tuple[Texture, PresetRule]]) -> set[int]:
    """
    The rules which the highest matched rule with a conflict is incompatible with.
    The other conflicts wait for the next pass, since dropping these may already settle them.
    """
    matched_ids = {rule.id for _, rule in matches}
    for _, rule in matches:
        conflicts = matched_ids.intersection(rule.incompatible)
        if conflicts:
            return conflicts

    return set()


def _run_rules(
    rules: list[PresetRule],
    candidates: dict[int, list[Texture]],
    types_by_rule: dict[int, str],
) -> list[tuple[Texture, PresetRule]]:
    """
    Run the rules in order. Each rule picks at most one texture;
    a later rule of the same type is a fallback.
    """
    used_slots: set[int] = set()
    assigned_types: set[str] = set()

    matches: list[tuple[Texture, PresetRule]] = []
    for rule in rules:
        texture_type = types_by_rule[rule.id]
        if texture_type in assigned_types:
            continue

        best = next((t for t in candidates[rule.id] if t.slot not in used_slots), None)
        if best is None:
            continue

        matches.append((best, rule))
        assigned_types.add(texture_type)
        used_slots.add(best.slot)

    return matches


def iter_part_draws(
    components: Iterable[Component], *, ignore_texture_bleed: bool
) -> Iterator[tuple[int, int, dict[str, list[Texture]]]]:
    """
    Yield (component index, first index, textures by draw ID) for every component part.
    The preferred draw call comes first, then the others by ID.
    """
    for component_index, component in enumerate(components):
        for first_index in component.object_indices:
            draw_data = component.draw_data[first_index]
            draw_ids = dict.fromkeys(
                [component.tex_index_id[first_index], *sorted(draw_data)]
            )

            draws = {
                draw_id: [
                    t
                    for t in draw_data[draw_id].textures
                    if not (ignore_texture_bleed and t.bleed)
                ]
                for draw_id in draw_ids
            }
            yield component_index, first_index, draws


def read_match_metadata(
    components: Iterable[Component], preset: TexturePreset, *, ignore_texture_bleed: bool
) -> None:
    """
    Fill the metadata caches ahead of matching, so that the file reads happen off the Tk thread.
    Textures in a slot that no rule uses are left out: each may cost a texdiag run.
    """
    uses_any_slot = any(not rule.slots for rule in preset.rules)
    rule_slots = {slot for rule in preset.rules for slot in rule.slots}

    for _, _, draws in iter_part_draws(
        components, ignore_texture_bleed=ignore_texture_bleed
    ):
        for texture in chain.from_iterable(draws.values()):
            if uses_any_slot or texture.slot in rule_slots:
                texture.load_format()
                texture.dimensions
                texture.source.mip_count


def _rank(texture: Texture, preferred_slots: list[int]) -> tuple[int, int, int, str]:
    preference = preferred_slots.index(texture.slot) if preferred_slots else 0
    width, height = _known_dimensions(texture) or (0, 0)
    return preference, -width * height, texture.slot, texture.hash


def _known_dimensions(texture: Texture) -> Optional[tuple[int, int]]:
    dimensions = texture.dimensions
    return None if dimensions == UNKNOWN_DIMENSIONS else dimensions


def _satisfies(texture: Texture, spec: TextureSpec, slots: list[int]) -> bool:
    # Cheap checks first, the rest may read the file.
    if slots and texture.slot not in slots:
        return False

    extension = spec.extension.lstrip(".").lower()
    if extension and texture.extension.lower() != extension:
        return False

    if spec.formats and not _matches_format(texture, spec.formats):
        return False

    return _matches_dimensions(texture, spec) and _matches_mips(texture, spec)


def _matches_format(texture: Texture, patterns: list[str]) -> bool:
    texture.load_format()
    pixel_format = texture.pixel_format
    if pixel_format == UNKNOWN_FORMAT:
        return False

    return any(fnmatchcase(pixel_format.upper(), p.upper()) for p in patterns)


def _matches_dimensions(texture: Texture, spec: TextureSpec) -> bool:
    bounds = (spec.min_width, spec.max_width, spec.min_height, spec.max_height)
    if all(bound is None for bound in bounds):
        return True

    width, height = _known_dimensions(texture) or (None, None)
    return _within(width, spec.min_width, spec.max_width) and _within(
        height, spec.min_height, spec.max_height
    )


def _matches_mips(texture: Texture, spec: TextureSpec) -> bool:
    if spec.min_mips is None and spec.max_mips is None:
        return True

    return _within(texture.source.mip_count, spec.min_mips, spec.max_mips)


def _within(value: Optional[int], low: Optional[int], high: Optional[int]) -> bool:
    if low is None and high is None:
        return True
    if value is None:
        return False

    return (low is None or value >= low) and (high is None or value <= high)
