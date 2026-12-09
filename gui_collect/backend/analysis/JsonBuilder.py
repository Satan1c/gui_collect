from dataclasses import dataclass, field, asdict

from typing import Optional

from .structs import Component, ComponentTextures


@dataclass
class JsonComponent:
    component_name: str = ""
    root_vs: str = ""
    draw_vb: str = ""
    pre_draw_vb: str = ""
    position_vb: str = ""
    blend_vb: str = ""
    sk_deltas_vb: str = ""
    texcoord_vb: str = ""
    ib: str = ""

    object_indexes: list[int] = field(default_factory=lambda: [])
    object_index_counts: list[int] = field(default_factory=lambda: [])
    object_classifications: list[str] = field(default_factory=lambda: [])

    texture_hashes: list[list[list[str]]] = field(default_factory=list)
    textures: dict[str, dict[str, str]] = field(default_factory=dict)


JsonComponentData = dict[str, object]


def filtered_as_dict(component: JsonComponent) -> JsonComponentData:
    return {
        key: value
        for key, value in asdict(component).items()
        if key not in ("pre_draw_vb", "sk_deltas_vb") or value != ""
    }


class JsonBuilder:
    def __init__(self) -> None:
        self.components: list[JsonComponent] = []

    def build(self) -> list[JsonComponentData]:
        return [filtered_as_dict(c) for c in self.components]

    def add_component(
        self,
        component: Component,
        textures: Optional[ComponentTextures] = None,
        game: str = "zzz",
    ) -> JsonComponent:
        metadata = self.jsonify_component(component, textures, game)
        self.components.append(metadata)
        return metadata

    def jsonify_component(
        self,
        component: Component,
        textures: Optional[ComponentTextures] = None,
        game: str = "zzz",
    ) -> JsonComponent:
        json_component = JsonComponent(component_name=component.name)

        json_component.texture_hashes = [[] for _ in component.object_indices]
        json_component.object_indexes = component.object_indices
        json_component.object_index_counts = component.object_indices_counts
        json_component.object_classifications = component.object_classification[
            : len(component.object_indices)
        ]

        if component.options["collect_texture_hashes"]:
            if textures:
                json_component.texture_hashes = [
                    [
                        [texture_type, texture.path.suffix, texture.hash]
                        for texture, texture_type in selections
                    ]
                    for selections in textures.values()
                ]
                json_component.textures = _texture_metadata(textures)
            if game == "zzz":
                json_component.ib = component.ib_hash
                json_component.blend_vb = component.blend_hash

        if component.options["collect_model_hashes"]:
            json_component.ib = component.ib_hash
            json_component.draw_vb = component.draw_hash

            if component.position_path:
                json_component.root_vs = component.root_vs_hash
                json_component.position_vb = component.position_hash
            elif component.backup_position_paths:
                json_component.position_vb = component.draw_hash

            if component.shapekey_buffer_hash:
                json_component.sk_deltas_vb = component.shapekey_buffer_hash

            json_component.pre_draw_vb = component.pre_draw_hash
            json_component.texcoord_vb = component.texcoord_hash
            json_component.blend_vb = component.blend_hash

        return json_component


def _texture_metadata(textures: ComponentTextures) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for selections in textures.values():
        for texture, _ in selections:
            metadata = result.setdefault(texture.hash, {})
            if texture.dhash:
                metadata.setdefault("dhash", texture.dhash)

            if "format" in metadata:
                continue

            texture.load_format()
            pixel_format = texture.pixel_format
            if pixel_format and pixel_format != "???":
                metadata["format"] = pixel_format

    return result
