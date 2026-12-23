import time
import logging
import tkinter as tk

from concurrent.futures import Future
from functools import partial
from pathlib import Path
from typing import Callable, NamedTuple, Optional

from .xtk.FlatButton import FlatButton
from .xtk.EntryWithPlaceholder import EntryWithPlaceholder
from .xtk.InputComponentList import InputComponentFrameList
from .xtk.CompactCheckbox import CompactCheckbox
from .xtk.PathPicker import PathPicker
from .xtk.ScrollableFrame import ScrollableFrame

from .data import Page
from .style import brighter, GAME_ACCENT_MAPPING
from .state import State

from gui_collect.backend.config.Config import Config
from gui_collect.backend.analysis.FrameAnalysis import FrameAnalysis
from gui_collect.backend.analysis.texture_matcher import read_match_metadata
from gui_collect.backend.analysis.structs import (
    CollectionOptions,
    Component,
    ComponentTextures,
)
from gui_collect.backend.utils import is_valid_hash
from gui_collect.backend.analysis import targeted_analysis
from gui_collect.backend.analysis.frame_analysis_folders import list_frame_analysis_folders
from gui_collect.backend.analysis.skinning_resolver import (
    ResolvedTarget,
    resolve_targets,
)


logger = logging.getLogger(__name__)

INI_NOT_UPDATED = "Targeted Ini Generation Failed! The ini was not updated."


class ExtractionInput(NamedTuple):
    name: str
    hashes: list[str]
    component_names: list[str]
    options: list[CollectionOptions]
    path: Path


class TargetedRequest(NamedTuple):
    game: str
    inputs: ExtractionInput


class TargetedGeneration(NamedTuple):
    game: str
    # Takes the targeted options only: the inputs of the Generate are already bound.
    write_ini: Callable[..., None]


def _texture_component_indices(components: list[Component]) -> list[int]:
    return [
        idx
        for idx, component in enumerate(components)
        if component.options["collect_texture_data"]
        or component.options["collect_texture_hashes"]
    ]


def _report_targeted_ini(
    resolved: dict[str, ResolvedTarget], missing: list[str], untraced: set[str]
) -> None:
    for target_hash, target in resolved.items():
        passes = len(target.capture_points)
        logger.info(
            "[%s] found in <PATH>%s</PATH>: skinning passes: %d",
            target_hash,
            target.folder.name,
            passes,
        )
        # With a missing hash, the built-in pose shaders may supply this data.
        if not passes and not missing:
            logger.warning(
                "<WARNING>No pose pass was found for %s. This is expected only for static meshes. "
                "A skinned mesh dumped with this ini will lack position and blend data.</WARNING>",
                target_hash,
            )

    if missing:
        _report_builtin_hashes(
            "Not seen in a recent dump, using the built-in shader list: %s",
            [h for h in missing if h not in untraced],
        )
        _report_builtin_hashes(
            "Seen in a dump but not traced to a shader, using the built-in shader list: %s",
            [h for h in missing if h in untraced],
        )
        logger.info("Reload the ini in game and take a frame analysis.")


def _report_builtin_hashes(message: str, hashes: list[str]) -> None:
    if hashes:
        logger.info(message, ", ".join(hashes))


class ExtractForm(tk.Frame):
    def __init__(self, parent, variant, *args, **kwargs):
        tk.Frame.__init__(self, parent)
        self.config(*args, **kwargs)
        self.config(bg="#111")
        self.parent = parent
        self.variant = variant
        self._extraction_active = False

        self.accent_color = GAME_ACCENT_MAPPING[self.variant.value]

        self.cfg = Config.get_instance()
        self.state = State.get_instance()
        self.state.register_extract_form(self)

        self.configure_grid()
        self.create_widgets()
        self.grid_widgets()

    def configure_grid(self):
        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=0)
        self.grid_rowconfigure(2, weight=1)

        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0)

    def create_widgets(self):
        self.component_options_frame = ScrollableFrame(self, bg="#222", width=600)
        self.extract_options_frame = tk.Frame(self, bg="#222", padx=16, pady=16)
        self.targeted_dump = tk.Frame(self, bg="#222", padx=16, pady=16)
        self.extract_frame = tk.Frame(self, bg="#111")

        self.create_component_options()
        self.create_extract_options()
        self.create_targeted_options()

        extract_button = FlatButton(
            self.extract_frame, text="Extract", bg="#A00", hover_bg="#F00"
        )
        extract_button.bind("<Button-1>", lambda _: self.start_extraction())
        extract_button.pack(fill="x", side="bottom", anchor="e", ipadx=16, ipady=16)

    def create_component_options(self):
        self.input_component_list = InputComponentFrameList(
            self.component_options_frame.interior
        )
        self.input_component_list.pack(
            anchor="w", padx=(0, 4), pady=(16, 0), fill="both"
        )

    def create_targeted_options(self):
        targeted_dump_frame_title = tk.Label(
            self.targeted_dump,
            text="Targeted Frame Analysis",
            bg="#222",
            fg="#555",
            anchor="w",
            font=("Arial", "16", "bold"),
        )
        targeted_dump_frame_title.pack(fill="x")

        pp = PathPicker(
            self.targeted_dump,
            value=Path("include", "auto_generated.ini"),
            callback=None,
            bg="#333",
            button_bg=self.accent_color,
        )
        pp.pack(side="top", fill="x", pady=(0, 12))

        targeted_options = self.cfg.data.game[self.variant.value].targeted_options

        checkbox_frame = tk.Frame(
            self.targeted_dump, height=100, bg=self.targeted_dump["bg"]
        )
        checkbox_frame.pack(fill="both", expand=True, pady=(0, 12))
        checkbox_frame.grid_rowconfigure(0, weight=1)
        checkbox_frame.grid_rowconfigure(1, weight=1)
        checkbox_frame.grid_columnconfigure(0, weight=1)
        checkbox_frame.grid_columnconfigure(1, weight=0)

        checkbox_0 = CompactCheckbox(
            checkbox_frame,
            height=30,
            width=260,
            bg="#222",
            active_bg=self.accent_color,
            on_change=partial(self._set_targeted_option, "force_dump_dds"),
            active=targeted_options.force_dump_dds,
            text="Force dump textures as .dds",
            tooltip_text="Some textures default to dumping as .jpg. Enable this option to ask 3dm to dump all texture as .dds which may improve their quality over their .jpg counterpart.",
        )
        checkbox_1 = CompactCheckbox(
            checkbox_frame,
            height=30,
            width=260,
            bg="#222",
            active_bg=self.accent_color,
            on_change=partial(self._set_targeted_option, "dump_rt"),
            active=targeted_options.dump_rt,
            text="Dump render targets",
            tooltip_text=(
                "Render targets are helpful to try guess what draw call has the desired textures and have that as the initially selected draw call in the texture picker. "
                "This is not a perfect nor mandatory option and very slightly increases how long F8 takes to finish. Make sure to check the draw calls other than the initially "
                "selected one for any textures you'd be interested in. If you disable dumping render targets, checking those other draw calls is even more important."
            ),
        )
        checkbox_2 = CompactCheckbox(
            checkbox_frame,
            height=30,
            width=170,
            bg="#222",
            active_bg=self.accent_color,
            on_change=partial(self._set_targeted_option, "symlink"),
            active=targeted_options.symlink,
            text="Symlink",
            tooltip_text=(
                "Sets the symlink option in targeted analyse_options. Can significantly reduce frame analysis file size. "
                "Will fall back to hard links if symlinks are not supported. Extraction with hard links will NOT work with gui_collect."
                "Refer to d3dx.ini for further information about the symlink option."
            ),
        )
        checkbox_3 = CompactCheckbox(
            checkbox_frame,
            height=30,
            width=170,
            bg="#222",
            active_bg=self.accent_color,
            on_change=partial(self._set_targeted_option, "share_dupes"),
            active=targeted_options.share_dupes,
            text="Share dupes",
            tooltip_text="Sets the share_dupes option in targeted analyse_options. Refer to d3dx.ini for further information about the share_dupes options.",
        )
        checkbox_4 = CompactCheckbox(
            self.targeted_dump,
            height=30,
            width=260,
            bg="#222",
            active_bg=self.accent_color,
            on_change=partial(self._set_targeted_option, "hide_targeted_parts"),
            active=targeted_options.hide_targeted_parts,
            text="Hide targeted parts",
            tooltip_text="Hides the added parts in game, so parts still visible are not added yet. Dumps are not affected.",
        )

        checkbox_0.grid(row=0, column=0, padx=(3, 8), pady=(3, 0), sticky="nsew")
        checkbox_1.grid(row=1, column=0, padx=(3, 8), pady=(3, 0), sticky="nsew")
        checkbox_2.grid(row=0, column=1, padx=(3, 8), pady=(3, 0), sticky="nsew")
        checkbox_3.grid(row=1, column=1, padx=(3, 8), pady=(3, 3), sticky="nsew")
        # Beside the buttons: another row would squeeze Extract at the default window size.
        checkbox_4.pack(side="left", padx=(3, 8))

        generate_targeted_button = FlatButton(
            self.targeted_dump,
            text="Generate",
            bg=self.accent_color,
            hover_bg=brighter(self.accent_color),
        )
        generate_targeted_button.bind(
            "<Button-1>", lambda _: self.generated_targeted_dump_ini()
        )
        generate_targeted_button.pack(side="right", ipadx=10, ipady=10, padx=(8, 0))

        clear_targeted_button = FlatButton(
            self.targeted_dump,
            text="Clear",
            bg=self.accent_color,
            hover_bg=brighter(self.accent_color),
        )
        clear_targeted_button.bind(
            "<Button-1>", lambda _: self.clear_targeted_dump_ini()
        )
        clear_targeted_button.pack(side="right", ipadx=10, ipady=10)

    def create_extract_options(self):
        self.extract_name = EntryWithPlaceholder(
            self.extract_options_frame,
            placeholder="Extract Name",
            color="#555",
            font=("Arial", "24", "bold"),
            bg="#333",
            relief="flat",
            width=30,
        )
        self.extract_name.pack(side="top", fill="x", pady=(0, 2))

        game_path = ["game", self.variant.value]
        options_path = game_path + ["game_options"]

        pp = PathPicker(
            self.extract_options_frame,
            value=self.cfg.data.game[self.variant.value].extract_path,
            callback=partial(
                self.cfg.set_config_key_value, game_path + ["extract_path"], is_path=True
            ),
            bg="#333",
            button_bg=self.accent_color,
            editable=True,
        )
        pp.pack(side="top", fill="x", pady=(0, 12))

        game_options = self.cfg.data.game[self.variant.value].game_options

        checkbox_0 = CompactCheckbox(
            self.extract_options_frame,
            height=30,
            active_bg=self.accent_color,
            active=game_options.clean_extract_folder,
            on_change=partial(
                self.cfg.set_config_key_value, options_path + ["clean_extract_folder"]
            ),
            text="Clean extracted folder before extraction",
        )
        checkbox_1 = CompactCheckbox(
            self.extract_options_frame,
            height=30,
            active_bg=self.accent_color,
            active=game_options.open_extract_folder,
            on_change=partial(
                self.cfg.set_config_key_value, options_path + ["open_extract_folder"]
            ),
            text="Open extracted folder after extraction",
        )
        checkbox_2 = CompactCheckbox(
            self.extract_options_frame,
            height=30,
            active_bg=self.accent_color,
            active=game_options.delete_frame_analysis,
            on_change=partial(
                self.cfg.set_config_key_value, options_path + ["delete_frame_analysis"]
            ),
            text="Delete frame analysis after extraction",
        )
        checkbox_0.pack(side="top", pady=(3, 0), anchor="w", fill="x")
        checkbox_1.pack(side="top", pady=(3, 0), anchor="w", fill="x")
        checkbox_2.pack(side="top", pady=(3, 0), anchor="w", fill="x")

    def grid_forget_widgets(self):
        for child in self.winfo_children():
            child.grid_forget()
            # print('Forgot {}'.format(child))

    def grid_widgets(self):
        self.component_options_frame.grid(
            column=0, row=0, padx=(16, 0), pady=16, sticky="nsew", rowspan=3
        )
        self.extract_options_frame.grid(
            column=1, row=0, padx=16, pady=(16, 0), sticky="nsew"
        )
        if self.cfg.data.targeted_analysis_enabled:
            self.targeted_dump.grid(
                column=1, row=1, padx=16, pady=(16, 0), sticky="nsew"
            )
            self.extract_frame.grid(column=1, row=2, padx=16, pady=16, sticky="nsew")
        else:
            self.extract_frame.grid(
                column=1, row=1, rowspan=2, padx=16, pady=16, sticky="nsew"
            )

    def collect_input(
        self, skip_collect_nothing: bool = True
    ) -> Optional[ExtractionInput]:
        path = Path(self.parent.address_frame.path)
        extract_name = self.extract_name.get().strip().replace(" ", "")

        input_component_hashes = []
        input_component_names = []
        input_components_options = []
        for input_component in self.input_component_list.get():
            if not input_component.hash:
                continue
            if not is_valid_hash(input_component.hash):
                logger.warning("<ERROR>Invalid hash: %s</ERROR>", input_component.hash)
                return None

            # Don't include components with none of the collect options enabled
            if skip_collect_nothing:
                collect_nothing = all(
                    option_value is False
                    for option_value in input_component.options.values()
                )
                if collect_nothing:
                    continue

            input_component_hashes.append(input_component.hash)
            input_component_names.append(input_component.name)
            input_components_options.append(input_component.options)

        return ExtractionInput(
            extract_name,
            input_component_hashes,
            input_component_names,
            input_components_options,
            path,
        )

    def generated_targeted_dump_ini(self) -> None:
        inputs = self.collect_input(skip_collect_nothing=False)
        if inputs is None or not inputs.hashes:
            logger.error("Targeted Ini Generation Aborted! No valid hashes provided.")
            return

        inputs = inputs._replace(hashes=[h.lower() for h in inputs.hashes])
        game = self.variant.value
        parent_path = self.cfg.data.game[game].frame_analysis_parent_path
        reverse_shapekeys = self._reverse_shapekeys()

        def resolve() -> tuple[dict[str, ResolvedTarget], set[str]]:
            folders = []
            if parent_path and Path(parent_path).exists():
                folders = list_frame_analysis_folders(Path(parent_path))
            elif parent_path:
                logger.warning(
                    "<WARNING>The frame analysis path <PATH>%s</PATH> does not exist. "
                    "Using the built-in shader list.</WARNING>",
                    parent_path,
                )

            return resolve_targets(folders, inputs.hashes, game, reverse_shapekeys)

        request = TargetedRequest(game, inputs)
        self.state.targeted_request = request
        self.winfo_toplevel().submit_extraction(
            resolve, lambda future: self._write_targeted_ini(request, future)
        )

    def _write_targeted_ini(
        self,
        request: TargetedRequest,
        future: Future[tuple[dict[str, ResolvedTarget], set[str]]],
    ) -> None:
        is_latest = request is self.state.targeted_request
        if is_latest:
            self.state.targeted_request = None

        try:
            resolved, untraced = future.result()

            # Newer Generate, Clear or a switch to another game makes this result stale.
            if not is_latest or self.state.active_page not in (self.variant, Page.settings):
                logger.info("Discarded an outdated targeted ini request.")
                return

            inputs = request.inputs
            missing = [h for h in inputs.hashes if h not in resolved]
            capture_points = [
                p for h in inputs.hashes if h in resolved for p in resolved[h].capture_points
            ]
            write_ini = partial(
                targeted_analysis.generate,
                inputs.name,
                inputs.hashes,
                inputs.component_names,
                capture_points,
                game=request.game,
                use_builtin_shaders=bool(missing),
            )

            self._write_with_options(write_ini)
            self.state.targeted_generation = TargetedGeneration(request.game, write_ini)
            _report_targeted_ini(resolved, missing, untraced)
        except Exception:
            logger.exception(INI_NOT_UPDATED)

    def _write_with_options(self, write_ini: Callable[..., None]) -> None:
        targeted_options = self.cfg.data.game[self.variant.value].targeted_options
        write_ini(
            dump_rt=targeted_options.dump_rt,
            force_dump_dds=targeted_options.force_dump_dds,
            symlink=targeted_options.symlink,
            share_dupes=targeted_options.share_dupes,
            hide_targeted_parts=targeted_options.hide_targeted_parts,
        )

    def _set_targeted_option(self, name: str, value: bool) -> None:
        game = self.variant.value
        self.cfg.set_config_key_value(["game", game, "targeted_options", name], value)

        generation = self.state.targeted_generation
        if generation is not None and generation.game == game:
            self._rewrite_targeted_ini(generation)
            return

        # A running Generate reads the options when it finishes.
        request = self.state.targeted_request
        if request is None or request.game != game:
            logger.info("Press Generate to apply this option to the targeted ini.")

    def _rewrite_targeted_ini(self, generation: TargetedGeneration) -> None:
        try:
            self._write_with_options(generation.write_ini)
        except Exception:
            logger.exception(INI_NOT_UPDATED)
            return

        logger.info("Updated the targeted ini. Press F10 in game to reload it.")

    def clear_targeted_dump_ini(self):
        self.state.targeted_request = None
        self.state.targeted_generation = None
        targeted_analysis.clear()

    def _reverse_shapekeys(self) -> bool:
        game = self.variant.value
        return (
            self.cfg.data.reverse_shapekeys_hsr
            if game == "hsr"
            else self.cfg.data.reverse_shapekeys_zzz if game == "zzz" else False
        )

    def start_extraction(self) -> None:
        if self._extraction_active:
            return

        started_at = time.monotonic()
        self.parent.address_frame.update_path_for_extraction()
        inputs = self.collect_input()
        if inputs is None or not inputs.hashes:
            logger.error("Frame Analysis Aborted! No valid hashes provided.")
            return

        if not inputs.name:
            logger.error(
                "Frame Analysis Aborted! You must provided a name for the extracted model."
            )
            return
        if not (inputs.path / "log.txt").exists():
            logger.error(
                'Frame Analysis Aborted! Invalid frame analysis path: "%s".',
                str(inputs.path),
            )
            return

        game = self.variant.value
        reverse_shapekeys = self._reverse_shapekeys()
        game_config = self.cfg.data.game[game]
        preset = game_config.get_active_preset()
        ignore_texture_bleed = (
            game_config.multi_texture_select_options.ignore_texture_bleed
        )

        def analyze() -> tuple[FrameAnalysis, Optional[list[Component]]]:
            frame = FrameAnalysis(inputs.path)
            components = frame.extract(
                inputs.hashes,
                inputs.component_names,
                inputs.options,
                game=game,
                reverse_shapekeys=reverse_shapekeys,
            )
            if components is not None and preset is not None:
                read_match_metadata(
                    [components[i] for i in _texture_component_indices(components)],
                    preset,
                    ignore_texture_bleed=ignore_texture_bleed,
                )
            return frame, components

        self._extraction_active = True
        self.state.lock_sidebar()
        self.winfo_toplevel().submit_extraction(
            analyze, lambda future: self._analysis_complete(inputs.name, started_at, future)
        )

    def _analysis_complete(
        self,
        name: str,
        started_at: float,
        future: Future[tuple[FrameAnalysis, Optional[list[Component]]]],
    ) -> None:
        try:
            frame_analysis, components = future.result()
            if components is None:
                self._end_extraction()
                return

            self.state.set_var(State.K.FRAME_ANALYSIS, frame_analysis)
            self._select_extraction_textures(name, started_at, components)
        except Exception:
            logger.exception("Frame Analysis Failed!")
            self._end_extraction()

    def _select_extraction_textures(
        self, name: str, started_at: float, extracted_components: list[Component]
    ) -> None:
        textures_component_idx = _texture_component_indices(extracted_components)

        if textures_component_idx:
            self.parent.texture_picker.load(
                name,
                extracted_components,
                textures_component_idx,
                finish_extraction_callback=self.finish_extraction,
                game=self.variant.value,
            )
            self.parent.show_texture_picker()
            self.parent.texture_picker.focus_set()
            logger.info("Ready %.3fs", time.monotonic() - started_at)
        else:
            self.finish_extraction(name, extracted_components)

    def finish_extraction(
        self,
        extract_name: str,
        extracted_components: list[Component],
        collected_textures: Optional[list[ComponentTextures]] = None,
    ) -> None:
        frame = self.state.get_var(State.K.FRAME_ANALYSIS)
        game = self.variant.value

        def export() -> bool:
            frame.export(extract_name, extracted_components, collected_textures, game=game)
            return not frame.path.exists()

        self.winfo_toplevel().submit_extraction(export, self._export_complete)

    def _export_complete(self, future: Future[bool]) -> None:
        try:
            if future.result():
                self.parent.address_frame.load_latest_frame_analysis()
        except Exception:
            logger.exception("Frame Analysis Failed!")
        finally:
            self._end_extraction()

    def _end_extraction(self) -> None:
        if self.state.has_var(State.K.FRAME_ANALYSIS):
            self.state.del_var(State.K.FRAME_ANALYSIS)
        self._extraction_active = False
        self.state.unlock_sidebar()

    def cancel_extraction(self) -> None:
        logger.warning("Frame Analysis Canceled.")
        self._end_extraction()
