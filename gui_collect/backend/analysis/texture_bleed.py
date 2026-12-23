from collections import defaultdict
from typing import Iterator


# D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT
ALL_TEXTURE_SLOTS = frozenset(str(slot) for slot in range(128))


def mark_texture_bleed(log_data: dict[str, dict]) -> None:
    """
    Store the texture slots in use in every draw, and `bleed` in every texture.
    D3D11 bindings persist between draws, so a slot which the draw does not bind may still be in use:
    another draw may bind it for the same pixel shader,
    or the draw binds no textures and the previous draw used that slot.
    """
    slots_by_shader = _collect_slots_by_shader(log_data)

    # The origin of textures bound before the log starts is unknown, so none counts as bleed.
    used_slots = ALL_TEXTURE_SLOTS
    for shader_hash, draw in _iter_draws_with_shader(log_data):
        shader_slots = slots_by_shader[shader_hash]
        if draw.get("PSSetShaderResources"):
            used_slots = shader_slots
        elif not shader_slots <= used_slots:
            # Draws share one set until a slot is added: a set per draw would slow down large logs.
            used_slots |= shader_slots

        draw["used_texture_slots"] = used_slots
        for info in draw.get("textures", {}).values():
            info["bleed"] = is_texture_bleed(draw, info["texture_slot"], info["texture_hash"])


def is_texture_bleed(draw: dict, slot: str, texture_hash: str) -> bool:
    bindings = draw.get("PSSetShaderResources", {})
    if slot in bindings:
        return texture_hash not in bindings[slot]

    return slot not in draw["used_texture_slots"]


def _collect_slots_by_shader(log_data: dict[str, dict]) -> dict[str, frozenset[str]]:
    slots_by_shader: dict[str, set[str]] = defaultdict(set)
    for shader_hash, draw in _iter_draws_with_shader(log_data):
        slots_by_shader[shader_hash].update(draw.get("PSSetShaderResources", ()))

    return {shader_hash: frozenset(slots) for shader_hash, slots in slots_by_shader.items()}


def _iter_draws_with_shader(log_data: dict[str, dict]) -> Iterator[tuple[str, dict]]:
    shader_hash = ""
    for draw in log_data.values():
        shader_hash = draw.get("PSSetShader", shader_hash)
        yield shader_hash, draw
