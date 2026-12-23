from dataclasses import dataclass, field, asdict, is_dataclass, InitVar
from pathlib import Path
from typing import Union

from gui_collect.backend.config.preset_loading import load_presets
from gui_collect.backend.config.texture_presets import TexturePreset, find_preset
from gui_collect.backend.config.texture_specs import TextureSpec

default_extract_path = str(Path(".", "_Extracted").absolute())

GAME_NAME = {
    "zzz": "Zenless Zone Zero",
    "hsr": "Honkai: Star Rail",
    "gi": "Genshin Impact",
    "hi3": "Honkai Impact 3rd",
}


@dataclass
class _TargetedConfigOptionData:
    force_dump_dds: bool = False
    dump_rt: bool = True
    symlink: bool = False
    share_dupes: bool = False
    hide_targeted_parts: bool = False


@dataclass
class _GameConfigOptionData:
    clean_extract_folder: bool = True
    open_extract_folder: bool = True
    delete_frame_analysis: bool = False


@dataclass
class _MultiTextureSelectOptions:
    only_selected_draw_call: bool
    ignore_texture_bleed: bool
    min_draw_call_id: Union[int, None]
    max_draw_call_id: Union[int, None]


@dataclass
class _GameConfigData:
    _game: InitVar[str]
    frame_analysis_parent_path: str = ""
    extract_path: str = default_extract_path
    game_options: _GameConfigOptionData = field(
        default_factory=lambda: _GameConfigOptionData()
    )
    targeted_options: _TargetedConfigOptionData = field(
        default_factory=lambda: _TargetedConfigOptionData()
    )
    multi_texture_select_options: _MultiTextureSelectOptions = None
    texture_specs: list[TextureSpec] = field(default_factory=list)
    texture_presets: list[TexturePreset] = field(default_factory=list)
    active_texture_preset: str = ""

    def __post_init__(self, _game):
        if not is_dataclass(self.game_options):
            self.game_options = _GameConfigOptionData(**self.game_options)
            self.targeted_options = _TargetedConfigOptionData(**self.targeted_options)
            self.multi_texture_select_options = _MultiTextureSelectOptions(
                **self.multi_texture_select_options
            )

        # Set Defaults based on _game init only var
        if self.multi_texture_select_options is None:
            self.multi_texture_select_options = _MultiTextureSelectOptions(
                only_selected_draw_call=True
                if _game in ["hsr", "gi", "hi3"]
                else False,
                ignore_texture_bleed=False if _game in ["hsr", "gi", "hi3"] else True,
                min_draw_call_id=None,
                max_draw_call_id=None,
            )

        self._parse_texture_presets(_game)

    def _parse_texture_presets(self, game: str):
        loaded = load_presets(self.texture_specs, self.texture_presets, f"game/{game}")
        self.texture_specs, self.texture_presets = loaded.specs, loaded.presets
        # Not dataclass fields, so that they are never saved.
        self.dropped_preset_data = loaded.changed_invalid_data
        self.converted_presets = loaded.converted_count > 0
        if self.converted_presets:
            print(
                f"\t- Converted {loaded.converted_count} texture preset(s) of game/{game} "
                f"to specs and rules, {len(self.texture_specs)} spec(s) in total"
            )

        active = self.active_texture_preset
        if active != "" and find_preset(self, active) is None:
            key = f"game/{game}/active_texture_preset"
            print(f'\t- Reset "{key}": no preset {active!r}')
            self.active_texture_preset = ""
            self.dropped_preset_data = True

    def get_active_preset(self) -> Union[TexturePreset, None]:
        return find_preset(self, self.active_texture_preset)


@dataclass
class ConfigData:
    active_game: str = "zzz"
    debugging: str = False
    targeted_analysis_enabled: bool = False
    export_binary_buffers: bool = False
    reverse_shapekeys_hsr: bool = True
    reverse_shapekeys_zzz: bool = True
    game: dict[str, _GameConfigData] = field(
        default_factory=lambda: {
            "zzz": _GameConfigData(_game="zzz"),
            "hsr": _GameConfigData(_game="hsr"),
            "gi": _GameConfigData(_game="gi"),
            "hi3": _GameConfigData(_game="hi3"),
        }
    )

    def __post_init__(self):
        for k in self.game:
            if not is_dataclass(self.game[k]):
                self.game[k] = _GameConfigData(_game=k, **self.game[k])

    def has_dropped_preset_data(self) -> bool:
        return any(game.dropped_preset_data for game in self.game.values())

    def has_converted_presets(self) -> bool:
        return any(game.converted_presets for game in self.game.values())

    @staticmethod
    def validate_config_data(d: dict):
        """
        This method will check if all keys are present and
        add if needed add those keys with default values.
        Unrecognized and deprecated keys will be removed.
        The value is not validated.
        """
        default_config_data = asdict(ConfigData())

        _validate_helper(
            d,
            default_config_data,
            [],
            {
                "active_game",
                "debugging",
                "targeted_analysis_enabled",
                "export_binary_buffers",
                "reverse_shapekeys_hsr",
                "reverse_shapekeys_zzz",
                "game",
            },
        )
        _validate_helper(d, default_config_data, ["game"], {"zzz", "hsr", "gi", "hi3"})
        for g in GAME_NAME:
            _validate_helper(
                d,
                default_config_data,
                ["game", g],
                {
                    "extract_path",
                    "frame_analysis_parent_path",
                    "game_options",
                    "targeted_options",
                    "multi_texture_select_options",
                    "texture_specs",
                    "texture_presets",
                    "active_texture_preset",
                },
            )
            _validate_helper(
                d,
                default_config_data,
                ["game", g, "game_options"],
                {
                    "clean_extract_folder",
                    "open_extract_folder",
                    "delete_frame_analysis",
                },
            )
            _validate_helper(
                d,
                default_config_data,
                ["game", g, "targeted_options"],
                {
                    "force_dump_dds",
                    "dump_rt",
                    "symlink",
                    "share_dupes",
                    "hide_targeted_parts",
                },
            )
            _validate_helper(
                d,
                default_config_data,
                ["game", g, "multi_texture_select_options"],
                {
                    "only_selected_draw_call",
                    "ignore_texture_bleed",
                    "min_draw_call_id",
                    "max_draw_call_id",
                },
            )


def _validate_helper(d: dict, dd: dict, path: list[str], keys_to_be_added: set[str]):
    for p in path:
        d = d[p]
        dd = dd[p]

    keys_to_be_removed = []
    for k in d:
        if k in keys_to_be_added:
            keys_to_be_added.remove(k)
        else:
            keys_to_be_removed.append(k)
    for k in keys_to_be_removed:
        print(
            '\t- Removed unrecognized/deprecated key "{}/{}"'.format("/".join(path), k)
        )
        del d[k]
    for k in keys_to_be_added:
        print('\t- Added missing key "{}/{}"'.format("/".join(path), k))
        d[k] = dd[k]
