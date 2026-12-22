import logging
import tkinter as tk

from gui_collect.backend.analysis.structs import Texture
from gui_collect.backend.utils.texture_utils.TextureManager import TextureManager
from .texture_type_popup import open_texture_type_popup

logger = logging.getLogger(__name__)


class TextureGridItem(tk.Canvas):
    def __init__(
        self,
        parent,
        texture: Texture,
        component_index: int,
        first_index: int,
        get_ref,
        *args,
        **kwargs,
    ):
        tk.Canvas.__init__(self, parent)
        self.config(*args, **kwargs)
        self.config(bg="#222", highlightthickness=0)
        self.parent = parent
        self.texture = texture
        self.component_index = component_index
        self.first_index = first_index
        self.get_ref = get_ref

        self._texture_picker = State.get_instance().get_texture_picker()

        self._texture_bar = self._texture_picker.texture_bar
        self._texture_grid = self.parent.master.master.master
        self.multi_texture_select_options = self._texture_grid.multi_texture_select_options

        self.create_canvas_widgets()

    def create_canvas_widgets(self):
        outer_image_bg_tag = self.create_rectangle(
            0, 0, 272, 272, fill="#333", outline=""
        )
        inner_image_bg_tag = self.create_rectangle(
            8, 8, 264, 264, fill="#111", outline=""
        )
        self.inner_image_bg_tag = inner_image_bg_tag

        self.create_texture_hash_label()

        self.invis_event_target = self.create_rectangle(
            0, 0, 272, 272, fill="", outline=""
        )
        self.create_size_label()

        self.preview_requested = False

        self.tag_bind(
            self.invis_event_target,
            "<Enter>",
            add="+",
            func=lambda e: e.widget.itemconfig(outer_image_bg_tag, fill="#A00"),
        )
        self.tag_bind(
            self.invis_event_target,
            "<Leave>",
            add="+",
            func=lambda e: e.widget.itemconfig(outer_image_bg_tag, fill="#333"),
        )
        self.tag_bind(
            self.invis_event_target,
            "<Enter>",
            add="+",
            func=lambda e: e.widget.config(cursor="hand2"),
        )
        self.tag_bind(
            self.invis_event_target,
            "<Leave>",
            add="+",
            func=lambda e: e.widget.config(cursor=""),
        )
        self.tag_bind(
            self.invis_event_target, "<Button-1>", func=self.show_texture_type_picker
        )
        self.tag_bind(
            self.invis_event_target, "<Button-3>", func=self.show_context_menu
        )

    def create_texture_hash_label(self):
        if not self.texture.contamination:
            substrs = ("ps-t", str(self.texture.slot), "=", self.texture.hash)
            substrs_color = ("#e8eaed", "#0FF", "#e8eaed", "#0FF")
        else:
            substrs = (
                "ps-t",
                str(self.texture.slot),
                "=",
                self.texture.contamination,
                "=",
                self.texture.hash,
            )
            substrs_color = ("#e8eaed", "#0FF", "#e8eaed", "#FF0", "#e8eaed", "#0FF")
        bg_color = "#222" if not self.texture.bleed else "#420"
        create_colored_text(self, 272 - 12, substrs, substrs_color, bg_color=bg_color)

    def show_context_menu(self, event) -> None:
        self._texture_grid.context_menu.popup(self.texture, event)

    def request_preview(self) -> None:
        if self.preview_requested:
            return

        self.preview_requested = True
        TextureManager.get_instance().get_image(self.texture, 256, self.create_texture_image)

    def create_format_label(self) -> None:
        format_text_tag = self.create_text(
            11, 10, anchor="nw", font=("Arial", 8, "bold"), fill="#e8eaed",
            text=self.texture.pixel_format,
        )
        format_text_bg_tag = self.create_rectangle(
            get_padded_bbox(self.bbox(format_text_tag), 2), fill="#222", outline=""
        )
        self.tag_lower(format_text_tag, self.invis_event_target)
        self.tag_lower(format_text_bg_tag, format_text_tag)

    def create_size_label(self):
        size_text_tag = self.create_text(
            11,
            28,
            anchor="nw",
            font=("Arial", 8, "bold"),
            fill="#e8eaed",
            text=get_size_str(self.texture.get_size()),
        )
        size_text_bg_tag = self.create_rectangle(
            get_padded_bbox(self.bbox(size_text_tag), 2), fill="#222", outline=""
        )
        self.tag_lower(size_text_tag, self.invis_event_target)
        self.tag_lower(size_text_bg_tag, size_text_tag)

    def create_resolution_label(self):
        res_text_tag = self.create_text(
            11,
            46,
            anchor="nw",
            font=("Arial", 8, "bold"),
            fill="#e8eaed",
            text="x".join(map(str, self.texture.dimensions)),
        )
        res_text_bg_tag = self.create_rectangle(
            get_padded_bbox(self.bbox(res_text_tag), 2), fill="#222", outline=""
        )
        self.tag_lower(res_text_tag, self.invis_event_target)
        self.tag_lower(res_text_bg_tag, res_text_tag)

    def create_texture_image(self, image: tk.PhotoImage, width: int, height: int) -> None:
        if not self.winfo_exists():
            return

        self.preview_image = image
        self.create_format_label()
        self.create_resolution_label()
        self.img = self.create_image(
            (272 - width) // 2, (272 - height) // 2, anchor="nw", image=image
        )
        self.tag_raise(self.img, self.inner_image_bg_tag)

    def show_texture_type_picker(self, *args):
        self._texture_picker.unbind_keys()
        open_texture_type_popup(
            self,
            "",
            self.handle_texture_type_click,
            on_close=self._texture_picker.bind_keys,
        )

    def handle_texture_type_click(self, texture_type: str, *args):
        self.get_ref().add_texture(self.texture, texture_type)

        # Get all textures with the same hash for different components from the texture grid
        max_draw_call_id = self.multi_texture_select_options.max_draw_call_id
        min_draw_call_id = self.multi_texture_select_options.min_draw_call_id
        ignore_texture_bleed = self.multi_texture_select_options.ignore_texture_bleed
        only_selected_draw_call = (
            self.multi_texture_select_options.only_selected_draw_call
        )

        if self._texture_grid.multi_mode_enabled:
            for component_index, component in enumerate(self._texture_grid.components):
                for first_index in component.object_indices:
                    if (
                            component_index == self.component_index
                            and first_index == self.first_index
                    ):
                        continue

                    if only_selected_draw_call:
                        draw_call_ids = [
                            self._texture_grid.frames[component_index][first_index][
                                "active_id"
                            ]
                        ]
                    else:
                        draw_call_ids = [*component.draw_data[first_index].keys()]

                    for draw_call_id in draw_call_ids:
                        if (
                                max_draw_call_id is not None
                                and int(draw_call_id) > max_draw_call_id
                        ):
                            continue
                        if (
                                min_draw_call_id is not None
                                and int(draw_call_id) < min_draw_call_id
                        ):
                            continue

                        for texture in component.draw_data[first_index][
                            draw_call_id
                        ].textures:
                            if texture.bleed and ignore_texture_bleed:
                                continue
                            if texture.hash == self.texture.hash:
                                self._texture_bar.component_textures[component_index][
                                    first_index
                                ].add_texture(texture, texture_type)
                                break


def get_size_str(size: int):
    if size < 1_000:
        size_unit = "B"
    elif size < 1_000_000:
        size = size / 1024
        size_unit = "KiB"
    else:
        size = size / (1024 * 1024)
        size_unit = "MiB"
    return "{:.2f} {}".format(size, size_unit)


def get_padded_bbox(bbox: list[int], padding: int):
    return [bbox[0] - padding, bbox[1] - padding, bbox[2] + padding, bbox[3] + padding]


# TODO: move to some other file
from .state import State
from tkinter import font as tkfont


def create_colored_text(
    canvas: tk.Canvas,
    y: int,
    substrs: tuple[str],
    substrs_color: tuple[str],
    bg_color=None,
):
    state = State.get_instance()
    if not state.has_var(State.K.F_ARIAL12):
        F_Arial12 = tkfont.Font(family="Arial", size=12, weight="bold")
        state.set_var(State.K.F_ARIAL12, F_Arial12)
    else:
        F_Arial12 = state.get_var(State.K.F_ARIAL12)

    total_width = 0
    substrs_width = []
    for substr in substrs:
        width = F_Arial12.measure(substr)
        total_width += width
        substrs_width.append(width)

    offset = 0
    start = (int(canvas["width"]) - total_width) // 2

    if bg_color:
        canvas.create_rectangle(
            start - 8, y - 24, start + total_width + 8, y + 4, fill=bg_color, outline=""
        )

    for substr, color, width in zip(substrs, substrs_color, substrs_width):
        x = start + offset
        canvas.create_text(x, y, anchor="sw", text=substr, font=F_Arial12, fill=color)
        offset += width
