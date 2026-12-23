import tkinter as tk
import logging

from concurrent.futures import Future
from functools import partial
from pathlib import Path
from typing import Callable, Optional

from gui_collect.backend.config.Config import Config
from gui_collect.backend.config.texture_presets import TexturePreset
from gui_collect.backend.analysis.texture_matcher import (
    iter_part_draws,
    match_best_draw,
    read_match_metadata,
)
from gui_collect.backend.analysis.structs import Component, ComponentTextures, Texture
from gui_collect.backend.utils.texture_utils.TextureManager import TextureManager

from .state import State

from .texture_grid import TextureGrid
from .preset_select import PresetSelect
from .xtk.ScrollableFrame import ScrollableFrame
from .xtk.FlatImageButton import FlatImageButton
from .xtk.FlatButton import FlatButton


logger = logging.getLogger(__name__)


def _log_unselected_part(
    component: Component,
    first_index: int,
    draws: dict[str, list[Texture]],
    *,
    has_match: bool,
) -> None:
    part_index = sorted(component.object_indices).index(first_index)
    part_name = component.name + component.object_classification[part_index]

    if has_match:
        logger.info("%s: textures picked by hand replace all preset matches", part_name)
        return

    draw_count = f"{len(draws)} draw{'s' if len(draws) > 1 else ''}"
    texture_count = sum(len(d.textures) for d in component.draw_data[first_index].values())
    if not texture_count:
        logger.info("%s: the dump holds no textures of its %s", part_name, draw_count)
        return

    reason = f"no texture matched the preset in {draw_count}"
    if ignored_count := texture_count - sum(map(len, draws.values())):
        reason += f", {ignored_count} ignored as left over from other draws"

    logger.info("%s: %s", part_name, reason)


class TexturePicker(tk.Frame):
    def __init__(self, parent, *args, **kwargs):
        tk.Frame.__init__(self, parent)
        self.config(*args, **kwargs, bg="#111")
        self.parent = parent

        self.temp_dir = Config.get_instance().temp_data["temp_dir"]
        self._state = State.get_instance()
        # Bumped on load, unload and preset change to drop late background results.
        self._preset_request = 0

        self.configure_grid()
        self.create_widgets()

    def create_widgets(self):
        self.texture_bar = TextureBar(self, on_preset_change=self.change_preset)
        self.texture_bar.grid(row=0, column=0, sticky="nsew")

        self.texture_grid = TextureGrid(
            self, get_ref=self.texture_bar.get_component_part_frame
        )
        self.texture_grid.grid(row=0, column=1, columnspan=2, sticky="nsew")

    def configure_grid(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=0)
        self.grid_columnconfigure(2, weight=1)

    def load(
        self,
        export_name: str,
        components: list[Component],
        texture_components_idx: list[int],
        finish_extraction_callback: Callable[
            [str, list[Component], Optional[list[ComponentTextures]]], None
        ],
        game: str,
    ) -> None:
        logger.info("Texture picker loaded")

        def helper_callback(collected_textures: list[ComponentTextures]) -> None:
            # We only display and pick textures of the components of idx in texture_components_idx
            # but the finish_extraction_callback expects us to return a textures list for
            # **all** components, so we provide default blank fields for those components
            # we don't care about
            iter_collected_textures = iter(collected_textures)
            visible_components = set(texture_components_idx)
            components_textures = [
                {first_index: [] for first_index in components[i].object_indices}
                if i not in visible_components
                else next(iter_collected_textures)
                for i in range(len(components))
            ]
            finish_extraction_callback(export_name, components, components_textures)

        self.callback = helper_callback
        self._state.register_texture_picker(self)

        self.update_idletasks()
        texture_components = [components[idx] for idx in texture_components_idx]
        first_index = texture_components[0].object_indices[0]
        self.texture_grid.load(
            component_index=0, first_index=first_index, components=texture_components
        )
        self.texture_bar.load(
            component_index=0, first_index=first_index, components=texture_components
        )
        self.bind_keys()
        self.bind_modifiers()
        self._load_presets(game, texture_components)

    def _load_presets(self, game: str, texture_components: list[Component]) -> None:
        self._preset_request += 1
        self.texture_bar.set_done_enabled(True)
        self._game = game
        self._texture_components = texture_components

        game_config = Config.get_instance().data.game[game]
        self.texture_bar.preset_select.load(
            [preset.name for preset in game_config.texture_presets],
            game_config.active_texture_preset,
        )

        # The extraction worker has already read the metadata for the active preset.
        preset = game_config.get_active_preset()
        if preset:
            self._apply_preset(preset)

    def change_preset(self, name: str) -> None:
        Config.get_instance().set_config_key_value(
            ["game", self._game, "active_texture_preset"], name
        )
        self._preset_request += 1
        request = self._preset_request

        game_config = Config.get_instance().data.game[self._game]
        preset = game_config.get_active_preset()
        if preset is None:
            self._apply_preset(None)
            self.texture_bar.set_done_enabled(True)
            return

        # Until the new picks are in, Done would export those of the previous preset.
        self.texture_bar.set_done_enabled(False)
        read = partial(
            read_match_metadata,
            self._texture_components,
            preset,
            ignore_texture_bleed=self._ignore_texture_bleed(),
        )
        finish = partial(self._finish_preset_switch, request, preset)
        self.winfo_toplevel().submit_extraction(read, finish)

    def _finish_preset_switch(
        self, request: int, preset: TexturePreset, future: Future
    ) -> None:
        if request != self._preset_request:
            return

        try:
            future.result()
            self._apply_preset(preset)
        except Exception:
            logger.exception("Could not apply texture preset %s", preset.name)
            self._discard_preset_picks()

        self.texture_bar.set_done_enabled(True)

    def _discard_preset_picks(self) -> None:
        for parts in self.texture_bar.component_textures:
            for part in parts.values():
                part.remove_preset_textures()

        self.texture_bar.preset_select.allow_reselect()

    def _ignore_texture_bleed(self) -> bool:
        game_config = Config.get_instance().data.game[self._game]
        return game_config.multi_texture_select_options.ignore_texture_bleed

    def _apply_preset(self, preset: Optional[TexturePreset]) -> None:
        specs = Config.get_instance().data.game[self._game].texture_specs
        for component_index, first_index, draws in iter_part_draws(
            self._texture_components,
            ignore_texture_bleed=self._ignore_texture_bleed(),
        ):
            part = self.texture_bar.get_component_part_frame(
                component_index, first_index
            )
            if preset is None:
                part.remove_preset_textures()
                continue

            draw_id, matches = match_best_draw(draws, preset, specs)
            if part.apply_preset_matches(matches):
                self.texture_grid.show_preset_draw(component_index, first_index, draw_id)
            else:
                _log_unselected_part(
                    self._texture_components[component_index],
                    first_index,
                    draws,
                    has_match=bool(matches),
                )

    def bind_keys(self):
        self.bind_all("<s>", self.texture_bar.go_to_next)
        self.bind_all("<w>", self.texture_bar.go_to_prev)

    def bind_modifiers(self):
        # unlike keys, modifiers should not be unbounded when text is focused in the texture picker
        self.bind_all("<KeyPress-Shift_L>", self.texture_grid.enable_multi_mode)
        self.bind_all("<KeyRelease-Shift_L>", self.texture_grid.disable_multi_mode)

    def unbind_keys(self):
        self.unbind_all("<s>")
        self.unbind_all("<w>")

    def unbind_modifiers(self):
        self.unbind_all("<KeyPress-Shift_L>")
        self.unbind_all("<KeyRelease-Shift_L>")

    # TODO improve later
    # def do_fake_click(self, widget, *args):
    #     widget.event_generate('<Button-1>')
    #     widget.event_generate('<Enter>')
    #     widget.after(100, lambda: widget.event_generate('<Leave>'))

    def set_active_texture_grid(self, component_index, first_index):
        self.texture_grid.set_active_grid(component_index, first_index)

    def unload(self):
        self.lower()

        self.callback = None
        self._preset_request += 1
        self._texture_components = None
        self._state.unregister_texture_picker()

        TextureManager.get_instance().clear()
        self.texture_grid.unload()
        self.texture_bar.unload()

        self.unbind_keys()
        self.unbind_modifiers()


class TextureBar(tk.Frame):
    def __init__(
        self, parent, on_preset_change: Callable[[str], None], *args, **kwargs
    ):
        tk.Frame.__init__(self, parent)
        self.config(*args, **kwargs)
        self.parent = parent

        self.config(bg="#222")
        self.components: list[Component] = []
        self.component_textures: list[dict[int, ComponentPartFrame]] = []
        self.component_sequence = []
        # self.component_textures = [
        #     {
        #         first_index: ComponentPartFrame,
        #         first_index: ComponentPartFrame,
        #         ...
        #     },
        #     ...
        # ]

        self.component_index: int = 0
        self.first_index: int = 0

        self.configure_grid()
        self.create_widgets()
        self.preset_select = PresetSelect(self, on_change=on_preset_change)
        self.preset_select.grid(
            sticky="nsew", row=1, column=0, columnspan=2, pady=(0, 2)
        )

    def configure_grid(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

    def create_widgets(self):
        # Shared by every texture row: loading it per row is slow when a preset adds many.
        self.close_icon = tk.PhotoImage(
            file=Path("./resources/images/buttons/close.256.png").absolute()
        ).subsample(8)

        self.component_summary = ScrollableFrame(self, bg="#222")
        self.component_summary.grid(sticky="nsew", row=0, column=0, columnspan=2)

        self.cancel = FlatButton(self, text="Cancel", bg="#444", hover_bg="#A00")
        self.cancel.bind("<Button-1>", lambda _: self.cancel_texture_collection())
        self.cancel.grid(
            sticky="nsew", row=2, column=0, padx=(0, 2), ipadx=56, ipady=16
        )

        # self.go_back = tk.Label(self, text='Back')
        # self.go_back.bind('<Button-1>', lambda _: self.go_to_prev())

        # self.go_next = tk.Label(self, text='Next')
        # self.go_next.bind('<Button-1>', lambda _: self.go_to_next())

        # disable() only blocks clicks which were passed as on_click.
        self.done = FlatButton(
            self,
            text="Done",
            bg="#444",
            hover_bg="#A00",
            disabled_bg="#333",
            disabled_fg="#777",
            on_click=lambda _: self.done_texture_collection(),
        )
        self.done.grid(sticky="nsew", row=2, column=1, padx=(0, 0), ipadx=56, ipady=16)

        # for i, w in enumerate((self.cancel, self.done)):
        #     w.config(fg='#e8eaed', bg='#444', font=('Arial', 16, 'bold'), cursor='hand2')
        #     w.bind('<Enter>', func=lambda e: e.widget.config(bg='#A00'))
        #     w.bind('<Leave>', func=lambda e: e.widget.config(bg='#444'))

        #     padx = (0, 2) if i != 3 else None
        #     w.grid(sticky='nsew', row=1, column=i, padx=padx, ipadx=32, ipady=16)

    def populate_widgets(self):
        for child in self.component_summary.interior.winfo_children():
            child.destroy()

        for i, component in enumerate(self.components):
            for j, first_index in enumerate(sorted(component.object_indices)):
                pady = (4, 4) if j == 0 else (0, 4)
                is_active = i == self.component_index and j == self.first_index

                # component_part_name = '{} - {}{}'.format(first_index, component.name, component.object_classification[j])
                component_part_name = "{}{}".format(
                    component.name, component.object_classification[j]
                )
                component_part = ComponentPartFrame(
                    self.component_summary.interior,
                    active=is_active,
                    header_text=component_part_name,
                    close_icon=self.close_icon,
                )
                component_part.header.bind(
                    "<Button-1>", partial(self.handle_jump, i, first_index)
                )

                component_part.pack(side="top", pady=pady, fill="x", expand=True)

                self.component_textures[i][first_index] = component_part

    def load(self, component_index, first_index, components: list[Component]):
        self.components = components
        self.component_index = component_index
        self.first_index = first_index
        self.component_sequence = [
            component.object_indices for component in self.components
        ]

        self.component_textures = [{} for _ in range(len(self.components))]
        self.populate_widgets()

    def unload(self):
        for child in self.component_summary.interior.winfo_children():
            child.destroy()

        self.components = None
        self.component_index = -1
        self.first_index = -1
        self.component_sequence = None
        self.component_textures = None

        self.component_summary.destroy()
        self.component_summary = ScrollableFrame(self, bg="#222")
        self.component_summary.grid(sticky="nsew", row=0, column=0, columnspan=3)

    def set_done_enabled(self, enabled: bool) -> None:
        if enabled:
            self.done.enable()
        else:
            self.done.disable()

    def get_component_part_frame(self, component_index: int, object_index: int):
        return self.component_textures[component_index][object_index]

    def handle_jump(self, component_index: int, first_index: int, *args):
        self.component_textures[self.component_index][self.first_index].set_inactive()

        self.component_index = component_index
        self.first_index = first_index

        self.component_textures[self.component_index][self.first_index].set_active()
        self.parent.set_active_texture_grid(self.component_index, self.first_index)

    def go_to_next(self, *args):

        first_index = self.first_index
        component_index = self.component_index

        # Last Index of Component
        if first_index == self.component_sequence[component_index][-1]:
            # Last component => Loop back to the beginning
            if component_index == len(self.component_sequence) - 1:
                first_index = 0
                component_index = 0

            # Not last component => go to first index of next component
            else:
                first_index = 0
                component_index += 1
        else:
            first_index_i = self.component_sequence[component_index].index(first_index)
            first_index = self.component_sequence[component_index][first_index_i + 1]

        self.handle_jump(component_index, first_index)

    def go_to_prev(self, *args):

        first_index = self.first_index
        component_index = self.component_index

        # First Index of Component
        if first_index == 0:
            # First component => Loop back to the end
            if component_index == 0:
                first_index = self.component_sequence[-1][-1]
                component_index = len(self.component_sequence) - 1

            # Not first component => go to last index of prev component
            else:
                component_index -= 1
                first_index = self.component_sequence[component_index][-1]
        else:
            first_index_i = self.component_sequence[component_index].index(first_index)
            first_index = self.component_sequence[component_index][first_index_i - 1]

        self.handle_jump(component_index, first_index)

    def done_texture_collection(self):
        textures: list[dict[int, (Texture, str)]] = [
            {
                first_index: single_component_textures[first_index].get_textures()
                for first_index in single_component_textures
            }
            for single_component_textures in self.component_textures
        ]

        self.parent.callback(textures)
        self.parent.unload()

    def cancel_texture_collection(self):
        self.parent.unload()
        self.parent.parent.extract_form.cancel_extraction()


class ComponentPartFrame(tk.Frame):
    def __init__(
        self, parent, header_text, close_icon, active=False, *args, **kwargs
    ):
        tk.Frame.__init__(self, parent)
        self.config(*args, **kwargs)
        self.config(bg="#222")
        self.parent = parent

        self.header_text = header_text
        self.close_icon = close_icon
        self.active = active
        self.texture_frames: dict[int, ComponentPartTextureFrame] = {
            # slot: {
            #    file_path: texture.file_path
            #    add_to_json: False
            # }
        }
        self.create_widgets()

    def set_active(self):
        self.active = True
        self.conditional_config(self.header)

    def set_inactive(self):
        self.active = False
        self.conditional_config(self.header)

    def conditional_config(self, widget):
        fg = "#e8eaed"
        bg = "#444" if not self.active else "#A00"
        bg_hover = "#A00"

        widget.config(fg=fg, bg=bg)
        widget.bind("<Enter>", func=lambda e: e.widget.config(bg=bg_hover))
        widget.bind("<Leave>", func=lambda e: e.widget.config(bg=bg))

    def create_widgets(self):
        self.header = tk.Label(
            self,
            text=self.header_text,
            anchor="center",
            font=("Arial", 20, "bold"),
            cursor="hand2",
        )
        self.conditional_config(self.header)

        self.header.pack(fill="both", expand=True)

    def clear_list_widgets(self):
        for c in self.texture_frames.values():
            c.pack_forget()

    def pack_list_widgets(self):
        for _, c in sorted(self.texture_frames.items(), key=lambda item: item[0]):
            c.pack(fill="both", expand=True, pady=(2, 0))

    def add_texture(
        self, texture: Texture, texture_type: str, from_preset: bool = False
    ):
        if not from_preset:
            # Two picks of one type would export to the same file name.
            self.remove_preset_textures(texture_type)

        c = ComponentPartTextureFrame(
            self,
            texture,
            texture_type,
            handle_remove=self.handle_remove,
            close_icon=self.close_icon,
            from_preset=from_preset,
        )

        if texture.slot in self.texture_frames:
            self.handle_remove(texture.slot)

        self.clear_list_widgets()
        self.texture_frames[texture.slot] = c
        self.pack_list_widgets()

    def apply_preset_matches(self, matches: list[tuple[Texture, str]]) -> bool:
        """
        Replace the preset's picks, leaving out matches on a slot or type picked by hand.
        Return whether any texture was selected.
        """
        self.remove_preset_textures()

        taken_slots = set(self.texture_frames)
        taken_types = {c.texture_type for c in self.texture_frames.values()}
        free = [
            (texture, texture_type)
            for texture, texture_type in matches
            if texture.slot not in taken_slots and texture_type not in taken_types
        ]
        for texture, texture_type in free:
            self.add_texture(texture, texture_type, from_preset=True)

        return bool(free)

    def remove_preset_textures(self, texture_type: Optional[str] = None) -> None:
        stale_slots = [
            slot
            for slot, c in self.texture_frames.items()
            if c.from_preset and texture_type in (None, c.texture_type)
        ]
        for slot in stale_slots:
            self.handle_remove(slot)

    def get_textures(self):
        sorted_textures = sorted(self.texture_frames.items(), key=lambda item: item[0])
        return [item[1].get_texture() for item in sorted_textures]

    def handle_remove(self, slot, *args):
        self.texture_frames.pop(slot).destroy()


class ComponentPartTextureFrame(tk.Frame):
    def __init__(
        self,
        parent,
        texture: Texture,
        texture_type: str,
        handle_remove,
        close_icon: tk.PhotoImage,
        from_preset: bool = False,
        *args,
        **kwargs,
    ):
        tk.Frame.__init__(self, parent)
        self.config(*args, **kwargs)
        self.config(bg="#222")
        self.parent = parent

        self.handle_remove = handle_remove
        self.close_icon = close_icon
        self.from_preset = from_preset

        self.texture = texture
        self.texture_type = texture_type
        self.sub_level = 4  # TODO: future config option

        self.configure_grid()
        self.create_widgets()
        TextureManager.get_instance().get_image(
            self.texture, max_width=256, callback=self.set_thumbnail_image
        )

    def configure_grid(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=0)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=0)
        self.grid_columnconfigure(2, weight=1)
        self.grid_columnconfigure(3, weight=0)

    def set_thumbnail_image(self, thumbnail_image: tk.PhotoImage, width, height):
        if not self.winfo_exists():
            return

        self.thumbnail_image = thumbnail_image.subsample(self.sub_level)
        self.thumbnail_canvas.delete("all")
        self.thumbnail_canvas.create_image(
            int(self.thumbnail_canvas["width"]) // 2 - width // self.sub_level // 2,
            int(self.thumbnail_canvas["height"]) // 2 - height // self.sub_level // 2,
            anchor="nw",
            image=self.thumbnail_image,
        )

    def create_widgets(self):
        slot_label = tk.Label(
            self,
            text=self.texture.slot,
            font=("Arial", 16, "bold"),
            bg="#333",
            fg="#e8eaed",
        )
        slot_label.grid(row=0, column=0, ipadx=4, padx=(0, 2), rowspan=2, sticky="nsew")

        self.thumbnail_canvas = tk.Canvas(
            self,
            width=256 // self.sub_level,
            height=256 // self.sub_level,
            bg="#111",
            highlightthickness=0,
        )
        self.thumbnail_canvas.grid(
            row=0, column=1, padx=(0, 2), rowspan=2, sticky="nsew"
        )

        texture_type_label = tk.Label(
            self,
            text=self.texture_type,
            font=("Arial", 20, "bold"),
            bg="#333",
            fg="#e8eaed",
        )
        texture_type_label.grid(row=0, column=2, sticky="nsew")

        hash_label = tk.Label(
            self,
            text=self.texture.hash,
            font=("Arial", 12, "bold"),
            bg="#333",
            fg="#e8eaed",
        )
        hash_label.grid(row=1, column=2, sticky="nsew")

        button_frame = tk.Frame(self, bg="#333")
        button_frame.grid(row=0, rowspan=2, column=3, padx=(2, 0), sticky="nsew")

        remove_btn = FlatImageButton(
            button_frame,
            width=32,
            height=32,
            img_width=32,
            img_height=32,
            bg="#b92424",
            image=self.close_icon,
        )
        remove_btn.bind("<Button-1>", lambda _: self.handle_remove(self.texture.slot))
        remove_btn.pack(fill="both")

    def get_texture(self):
        return (self.texture, self.texture_type)

    def destroy(self):
        # This frame is in a reference cycle, so the collector may free it on a worker thread:
        # Tk images must be deleted on the UI thread.
        self.thumbnail_image = None
        super().destroy()
