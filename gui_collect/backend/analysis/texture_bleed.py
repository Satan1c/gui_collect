from collections import defaultdict
from typing import Iterator, Optional


# D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT
ALL_TEXTURE_SLOTS = frozenset(str(slot) for slot in range(128))


def mark_texture_bleed(log_data: dict[str, dict]) -> None:
    """
    Store the texture slots in use in every draw, and `bleed` in every texture.
    D3D11 bindings persist between draws, so a slot which the draw does not bind may still be in use:
    it is when another draw binds it for the same pixel shader.
    A draw without a pixel shader samples no textures, so it uses no inherited slot.
    """
    slots_by_shader = _collect_slots_by_shader(log_data)

    has_bindings = False
    for shader_hash, draw in _iter_draws_with_shader(log_data):
        has_bindings = has_bindings or bool(draw.get("PSSetShaderResources"))

        if shader_hash is None:
            used_slots = frozenset()
        elif has_bindings:
            used_slots = slots_by_shader[shader_hash]
        else:
            # The origin of textures bound before the log starts is unknown, so none counts as bleed.
            used_slots = ALL_TEXTURE_SLOTS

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
        if shader_hash is not None:
            slots_by_shader[shader_hash].update(draw.get("PSSetShaderResources", ()))

    return {shader_hash: frozenset(slots) for shader_hash, slots in slots_by_shader.items()}


def _iter_draws_with_shader(log_data: dict[str, dict]) -> Iterator[tuple[Optional[str], dict]]:
    """
    Yield the pixel shader hash with every draw:
    None without a pixel shader, "" before the first shader call.
    """
    shader_hash = ""
    is_null = False
    for draw in log_data.values():
        shader_hash = draw.get("PSSetShader", shader_hash)
        is_null = draw.get("null_pixel_shader", is_null)
        yield None if is_null else shader_hash, draw
