import tkinter as tk
import logging
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Optional

from .xtk.ScrollableFrame import ScrollableFrame
from .xtk.FlatImageButton import FlatImageButton
from .xtk.ConditionalFilter import ConditionalFilter
from .xtk.TextFilter import TextFilter

from .state import State
from .texture_context_menu import TextureContextMenu
from .texture_grid_item import TextureGridItem

from gui_collect.backend.analysis.structs import Texture, Component
from gui_collect.backend.config.Config import Config


logger = logging.getLogger(__name__)

# Half a grid row: items are 272px high with 4px between rows
WHEEL_STEP_PX = 138
# Small enough that input is handled between chunks while a large grid fills
ITEMS_PER_CHUNK = 8


@dataclass
class DrawFrameState:
    textures: list[Texture]
    component_index: int
    first_index: int
    filter_mask: list[bool]
    # Column count its items are gridded in, which a resize while hidden leaves stale
    column_count: int
    preview_update_pending: bool = False


class TextureGrid(tk.Frame):
    def __init__(self, parent, get_ref, *args, **kwargs):
        tk.Frame.__init__(self, parent)
        self.config(*args, **kwargs, bg="#111")

        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)

        self.parent = parent
        self.get_ref = get_ref

        self.component_index = -1
        self.first_index = -1
        self.column_count = 1
        # Left margin which centers the columns
        self.content_offset_x = 0

        self.create_id_picker()
        self.create_header()
        self.id_picker.grid(row=0, column=0, rowspan=2, padx=(1, 0), sticky="nsew")
        self.header.grid(row=0, column=1, sticky="nsew", padx=4, pady=4)

        self.multi_mode_enabled = False
        self.context_menu = TextureContextMenu(self)
        # after() id of the next chunk of items
        self._build_job: Optional[str] = None

        self.frames: dict[int, dict[int, dict[str, ScrollableFrame]]] = {
            # component_index: {
            #     first_index: {
            #         id: scrollable_frame
            #     },
            #  },
        }
        self.frame_states: dict[ScrollableFrame, DrawFrameState] = {}
        # (component_index, first_index) of the parts whose draw call the user has chosen
        self._user_chosen_parts: set[tuple[int, int]] = set()

    def enable_multi_mode(self, *_, **__):
        # logger.debug('Shift pressed down')
        self.multi_mode_indicator.config(bg="#A00")
        self.multi_mode_enabled = True

    def disable_multi_mode(self, *_, **__):
        # logger.debug('Shift released')
        self.multi_mode_indicator.config(bg="#666")
        self.multi_mode_enabled = False

    def create_id_picker(self):
        self.id_picker = tk.Frame(self, width=74, bg="#333")
        self.id_picker.pack_propagate(False)

    def create_header(self):
        self.header = tk.Frame(self, bg="#111")
        self.header.grid_rowconfigure(0, weight=1)
        self.header.grid_rowconfigure(1, weight=1)
        self.header.grid_columnconfigure(0, weight=0)
        self.header.grid_columnconfigure(1, weight=1)

        self.multi_mode_indicator = tk.Label(
            self.header,
            text="M",
            font=("Arial", 16, "bold"),
            width=3,
            fg="#e8eaed",
            bg="#666",
        )
        self.vs_label = tk.Label(
            self.header,
            text="VS Hash:",
            fg="#e8eaed",
            bg="#111",
            font=("Arial", 10, "bold"),
            anchor="w",
        )
        self.ps_label = tk.Label(
            self.header,
            text="PS Hash:",
            fg="#e8eaed",
            bg="#111",
            font=("Arial", 10, "bold"),
            anchor="w",
        )
        self.multi_mode_indicator.grid(
            row=0, rowspan=2, column=0, padx=(0, 8), sticky="nsew"
        )
        self.vs_label.grid(row=0, column=1, sticky="nsw", padx=(0, 32))
        self.ps_label.grid(row=1, column=1, sticky="nsw", padx=(0, 32))

        m = tk.Menu(self, tearoff=0)

        def do_popup(event):
            try:
                m.tk_popup(event.x_root, event.y_root)
            finally:
                m.grab_release()

        def handle_copy(label):
            self.clipboard_clear()
            self.clipboard_append(label.cget("text").split(": ")[1])

        m.add_command(
            label="Copy Vertex Shader Hash", command=partial(handle_copy, self.vs_label)
        )
        m.add_command(
            label="Copy Pixel Shader Hash", command=partial(handle_copy, self.ps_label)
        )
        self.vs_label.bind("<Button-3>", func=do_popup)
        self.ps_label.bind("<Button-3>", func=do_popup)

        size_values = (16 * 1024, 256 * 1024, 1024 * 1024, 4096 * 1024)
        size_value_labels = ("16KiB", "256KiB", "1MiB", "4MiB")

        self.ext_filter = TextFilter(
            self.header,
            callback=self.regrid_active_widgets,
            active=False,
            values=("", "dds", "jpg"),
            value_labels=("", ".dds", ".jpg"),
            initial_value_index=0,
        )
        self.width_filter = ConditionalFilter(
            self.header,
            callback=self.regrid_active_widgets,
            active=True,
            label_text="W",
            values=(256, 512, 1024, 2048, 4096),
            initial_value_index=1,
        )
        self.height_filter = ConditionalFilter(
            self.header,
            callback=self.regrid_active_widgets,
            active=True,
            label_text="H",
            values=(256, 512, 1024, 2048, 4096),
            initial_value_index=1,
        )
        self.size_filter = ConditionalFilter(
            self.header,
            callback=self.regrid_active_widgets,
            active=False,
            label_text="S",
            values=size_values,
            value_labels=size_value_labels,
            initial_value_index=2,
        )
        self.pow_2_filter = FlatImageButton(
            self.header,
            image=tk.PhotoImage(
                file=Path("resources", "images", "buttons", "pow_2.inverted.44.png")
            ),
            dual_state=True,
            key="pow_2",
            value=True,
            bg="#333",
            active_bg="#E00",
            img_width=100,
            img_height=44,
            width=100,
            height=44,
        )
        self.pow_2_filter.bind(
            "<Button-1>", add="+", func=lambda _: self.regrid_active_widgets()
        )

        self.size_filter.grid(row=0, rowspan=2, column=1, padx=8, sticky="nse")
        self.width_filter.grid(row=0, rowspan=2, column=2, padx=8, sticky="nse")
        self.height_filter.grid(row=0, rowspan=2, column=3, padx=8, sticky="nse")
        self.pow_2_filter.grid(row=0, rowspan=2, column=4, padx=8, sticky="nse")
        self.ext_filter.grid(row=0, rowspan=2, column=5, padx=8, sticky="nse")

    def load(self, components: list[Component], component_index: int, first_index: int):
        self.unload()

        self.components = components
        # Read once: the active page may change while items are still being built.
        self.multi_texture_select_options = Config.get_instance().data.game[
            State.get_instance().active_page
        ].multi_texture_select_options
        self.component_index = component_index
        self.first_index = first_index
        self.active_id = components[component_index].tex_index_id[first_index]

        self.grid_refresh()
        self.vs_label.config(
            text=f"VS Hash: {self.components[component_index].draw_data[first_index][self.active_id].vs_hash}"
        )
        self.ps_label.config(
            text=f"PS Hash: {self.components[component_index].draw_data[first_index][self.active_id].ps_hash}"
        )

        for i, component in enumerate(components):
            self.frames[i] = {}
            for part_index in component.object_indices:
                draw_frames = dict.fromkeys(component.draw_data[part_index])
                draw_frames["active_id"] = component.tex_index_id[part_index]
                self.frames[i][part_index] = draw_frames

        self._ensure_frame(component_index, first_index, self.active_id)
        self._build_items(self.frames[component_index][first_index][self.active_id])
        self.frames[self.component_index][self.first_index][self.active_id].bind(
            "<Configure>", self._on_frame_configure
        )
        self.frames[self.component_index][self.first_index][self.active_id].tkraise()
        self.refresh_id_picker(self.component_index, self.first_index)

    def regrid_active_widgets(self):
        active_frame = self.frames[self.component_index][self.first_index][
            self.active_id
        ]
        textures = (
            self
            .components[self.component_index]
            .draw_data[self.first_index][self.active_id]
            .textures
        )

        filter_mask = self.get_filter_mask(textures)
        state = self.frame_states[active_frame]
        for a, b in zip(filter_mask, state.filter_mask):
            if a != b:
                state.filter_mask = filter_mask
                for child in active_frame.interior.winfo_children():
                    child.grid_forget()
                self.grid_widgets(active_frame)
                self._queue_visible_previews(active_frame)
                break

    def get_filter_mask(self, textures: list[Texture]):
        filter_mask = []
        for texture in textures:
            width, height = texture.dimensions
            is_visible = (
                (not self.pow_2_filter.get() or texture.is_power_of_two())
                and self.width_filter.get(width)
                and self.height_filter.get(height)
                and self.size_filter.get(texture.get_size())
                and self.ext_filter.get(texture.extension)
            )
            filter_mask.append(is_visible)

        return filter_mask

    def refresh_id_picker(self, component_index: int, first_index: int):
        for child in self.id_picker.winfo_children():
            child.destroy()

        header = tk.Label(self.id_picker, text="ID", font=("Arial", "24", "bold"))
        header.config(bg="#333", fg="#e8eaed")
        header.pack(side="top", pady="4", anchor="center")

        for id in self.frames[component_index][first_index]:
            if id == "active_id":
                continue
            active_id = self.frames[component_index][first_index]["active_id"]

            id_label = tk.Label(
                self.id_picker,
                text=str(id),
                cursor="hand2",
                font=("Arial", "10", "bold"),
            )
            if id == active_id:
                id_label.config(bg="#A00", fg="#e8eaed")
            else:
                id_label.config(bg="#444", fg="#e8eaed")
                id_label.bind("<Enter>", func=lambda e: e.widget.config(bg="#A00"))
                id_label.bind("<Leave>", func=lambda e: e.widget.config(bg="#444"))
                id_label.bind(
                    "<Button-1>",
                    partial(self.set_active_grid_id, component_index, first_index, id),
                )
            id_label.pack(side="top", pady="2", ipady="4", ipadx="8", anchor="center")

    def set_active_grid_id(
        self, component_index: int, first_index: int, id: str, event
    ):
        self._user_chosen_parts.add((component_index, first_index))
        self.frames[component_index][first_index]["active_id"] = id
        self.set_active_grid(component_index, first_index)

    def show_preset_draw(self, component_index: int, first_index: int, id: str) -> None:
        frames = self.frames[component_index][first_index]
        part = (component_index, first_index)
        if part in self._user_chosen_parts or frames["active_id"] == id:
            return

        frames["active_id"] = id
        if part == (self.component_index, self.first_index):
            self.set_active_grid(component_index, first_index)

    def _ensure_frame(self, component_index: int, first_index: int, draw_id: str) -> None:
        frames = self.frames[component_index][first_index]
        if frames[draw_id] is not None:
            return

        frame = ScrollableFrame(self, bg="#111", wheel_step_px=WHEEL_STEP_PX)
        frame.grid(row=1, column=1, sticky="nsew")
        frame.lower()

        textures = self.components[component_index].draw_data[first_index][draw_id].textures
        self.frame_states[frame] = DrawFrameState(
            textures=textures,
            component_index=component_index,
            first_index=first_index,
            filter_mask=self.get_filter_mask(textures),
            column_count=self.column_count,
        )
        frame.set_content_offset_x(self.content_offset_x)
        frames[draw_id] = frame

        def on_scroll(first: str, last: str) -> None:
            frame._scrollbar.set(first, last)
            self._queue_visible_previews(frame)

        frame._canvas.configure(yscrollcommand=on_scroll)

    def _queue_visible_previews(self, frame: ScrollableFrame) -> None:
        state = self.frame_states[frame]
        if state.preview_update_pending:
            return
        state.preview_update_pending = True

        def request_visible() -> None:
            state.preview_update_pending = False
            if not frame.winfo_exists() or not self.components:
                return
            current = self.frames[self.component_index][self.first_index][self.active_id]
            if frame is not current:
                return

            canvas = frame._canvas
            top = canvas.canvasy(0)
            bottom = canvas.canvasy(canvas.winfo_height())
            for item in frame.interior.winfo_children():
                if not item.winfo_ismapped():
                    continue
                item_top = item.winfo_y()
                if item_top < bottom and item_top + item.winfo_height() > top:
                    item.request_preview()

        self.after_idle(request_visible)

    def set_active_grid(self, component_index, first_index):
        previous = self.frames[self.component_index][self.first_index][self.active_id]
        previous.lower()
        previous.unbind("<Configure>")

        self.component_index = component_index
        self.first_index = first_index
        self.active_id = self.frames[component_index][first_index]["active_id"]
        self._ensure_frame(component_index, first_index, self.active_id)

        self.vs_label.config(
            text=f"VS Hash: {self.components[self.component_index].draw_data[self.first_index][self.active_id].vs_hash}"
        )
        self.ps_label.config(
            text=f"PS Hash: {self.components[self.component_index].draw_data[self.first_index][self.active_id].ps_hash}"
        )

        self.regrid_active_widgets()
        self.frames[self.component_index][self.first_index][
            self.active_id
        ]._canvas.yview_moveto(0)
        self.frames[self.component_index][self.first_index][self.active_id].bind(
            "<Configure>", self._on_frame_configure
        )
        self.frames[self.component_index][self.first_index][
            self.active_id
        ].event_generate("<Configure>")
        self.frames[self.component_index][self.first_index][self.active_id].tkraise()
        self._build_items(self.frames[component_index][first_index][self.active_id])
        self.refresh_id_picker(self.component_index, self.first_index)

    def _build_items(self, frame: ScrollableFrame) -> None:
        """
        Build the frame's next chunk of items and schedule the one after it.
        Only one frame builds at a time; a partly built one resumes when it is shown again.
        """
        self._cancel_build()
        state = self.frame_states[frame]
        built = len(frame.interior.winfo_children())
        if built == len(state.textures):
            return

        chunk = state.textures[built:built + ITEMS_PER_CHUNK]
        self.create_widgets(frame, chunk, state.component_index, state.first_index)
        self.grid_widgets(frame, start=built)
        # New items in an already visible row do not move the scrollbar.
        self._queue_visible_previews(frame)

        if built + len(chunk) < len(state.textures):
            self._build_job = self.after(1, self._build_items, frame)

    def _cancel_build(self) -> None:
        if self._build_job is None:
            return

        self.after_cancel(self._build_job)
        self._build_job = None

    def destroy(self):
        self._cancel_build()
        super().destroy()

    def unload(self):
        self._cancel_build()
        for component_index in self.frames:
            for first_index in self.frames[component_index]:
                for id in self.frames[component_index][first_index]:
                    if id == "active_id":
                        continue
                    if self.frames[component_index][first_index][id]:
                        self.frames[component_index][first_index][id].destroy()
        self.frames = {}
        self.frame_states = {}
        self._user_chosen_parts = set()
        self.components = None

    def create_widgets(self, scrollable_frame, textures: list[Texture], component_index, first_index):
        for texture in textures:
            TextureGridItem(
                scrollable_frame.interior,
                texture,
                component_index,
                first_index,
                width=272,
                height=272,
                get_ref=lambda: self.get_ref(component_index, first_index),
            )

    def grid_widgets(self, scrollable_frame: ScrollableFrame, start: int = 0):
        state = self.frame_states[scrollable_frame]
        state.column_count = self.column_count
        grid_i = sum(state.filter_mask[:start])
        items = scrollable_frame.interior.winfo_children()
        for i, item in enumerate(items[start:], start):
            if state.filter_mask and not state.filter_mask[i]:
                continue
            self.grid_widget(grid_i, item)
            grid_i += 1

    def grid_widget(self, i, item):
        row = i // self.column_count
        column = i % self.column_count

        # Only between the columns: content_offset_x pads the sides.
        # ex: [------X--X--X------]
        half_gap = self.min_padx // 2
        padx = (
            0 if column == 0 else half_gap,
            0 if column == self.column_count - 1 else half_gap,
        )
        pady = 0 if row == 0 else self.pady
        item.grid(sticky="nsew", row=row, column=column, padx=padx, pady=pady)

    def grid_refresh(self):
        self.pady = (4, 0)
        self.min_padx = 4

        # 272 is the width of a single grid item
        # 74  is the width of the id picker
        # 14  is the width of the scrollbar
        for column_count in range(1, 6):
            empty_space = self.winfo_width() - (272 * column_count) - 14 - 74
            min_empty_space = ((column_count - 1) * self.min_padx) + self.min_padx * 2
            if min_empty_space <= empty_space <= 272 + min_empty_space:
                break
        else:
            empty_space = min_empty_space

        self.column_count = column_count
        columns_gap = (column_count - 1) * self.min_padx
        self.content_offset_x = (empty_space - columns_gap) // 2

    def _on_frame_configure(self, e):
        # print(e.widget.winfo_width(), e.widget.winfo_reqwidth())
        self.grid_refresh()
        # Moving the window which holds the items keeps a resize from laying each of them out again.
        e.widget.set_content_offset_x(self.content_offset_x)
        if self.frame_states[e.widget].column_count != self.column_count:
            self.grid_widgets(e.widget)
        self._queue_visible_previews(e.widget)
