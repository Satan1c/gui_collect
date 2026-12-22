import tkinter as tk
from ..style import brighter

from .Tooltip import Tooltip


class FlatImageButton(tk.Canvas):
    def __init__(
        self,
        parent,
        image,
        img_width,
        img_height,
        width,
        height,
        value=None,
        tooltip_text="",
        key="",
        dual_state=False,
        active_bg="",
        text=None,
        text_dims=None,
        *args,
        **kwargs,
    ):

        if text and text_dims:
            self.text = text
            self.text_width = text_dims[0]
            self.text_padx = text_dims[1]
            self.text_pady = text_dims[2]
        else:
            self.text = None
            self.text_width = 0
            self.text_padx = (0, 0)
            self.text_pady = (0, 0)

        total_width = width + self.text_width + self.text_padx[0] + self.text_padx[1]
        tk.Canvas.__init__(
            self,
            parent,
            width=total_width,
            height=height,
            cursor="hand2",
            relief="flat",
            highlightthickness=0,
            *args,
            **kwargs,
        )

        self.key = key
        self.value = value
        # (resting, hovered) backgrounds; None while hovering changes nothing.
        self._hover_colors = None
        self.bind("<Enter>", add="+", func=self._on_enter)
        self.bind("<Leave>", add="+", func=self._on_leave)

        if dual_state:
            self.def_bg = self["bg"] if "bg" in kwargs else "#111"
            self.active_bg = active_bg
            if self.value:
                self.config(bg=self.active_bg)
            self.bind("<Button-1>", add="+", func=self.toggle)

        self.set_image(image, img_width, img_height, width, height)
        if self.text:
            self.create_text(
                self.text_padx[0],
                height // 2,
                anchor="w",
                text=self.text,
                font=("Arial", 16),
                fill="#CCC",
            )
        if "bg" in kwargs:
            self.refresh()

        if tooltip_text:
            Tooltip(self, text=tooltip_text, bg="#FFF")

    def set_image(self, image, img_width, img_height, width, height):
        self.image = image
        padx = (width - img_width) // 2
        pady = (height - img_height) // 2
        self.delete("all")
        self.create_image(
            self.text_width + self.text_padx[0] + self.text_padx[1] + padx,
            pady,
            anchor="nw",
            image=self.image,
        )

    def refresh(self):
        self.config(cursor="hand2")
        default_color = self["bg"]
        self._hover_colors = (default_color, brighter(default_color))

    def disable(self):
        self.config(cursor="left_ptr")
        self._hover_colors = None

    def get(self):
        return self.value

    def toggle(self, _):
        if self.value:
            self.config(bg=self.def_bg)
        else:
            self.config(bg=self.active_bg)
        self.value = not self.value
        self.refresh()

    def _on_enter(self, _):
        if self._hover_colors:
            self.config(bg=self._hover_colors[1])

    def _on_leave(self, _):
        if self._hover_colors:
            self.config(bg=self._hover_colors[0])
