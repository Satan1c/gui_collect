import tkinter as tk
from functools import partial
from typing import Callable, Optional

from gui_collect.backend.config.texture_specs import (
    TEXTURE_TYPES,
    is_valid_texture_type,
)
from .style import ERROR_FG
from .xtk.Dropdown import CLICK_BUTTONS, bind_window, is_within
from .xtk.EntryWithPlaceholder import EntryWithPlaceholder
from .xtk.ScrollableFrame import ScrollableFrame

POPUP_SIZE = 272
HIGHLIGHT_BG = "#A00"
ROW_BG = "#222"
INVALID_CUSTOM_TEXT = "Letters, digits and _ only"

TYPE_STYLE = {
    "bg"     : ROW_BG,
    "fg"     : "#e8eaed",
    "font"   : ("Arial", 18, "bold"),
    "justify": "center",
    "cursor" : "hand2",
}


def open_texture_type_popup(
    anchor: tk.Widget,
    selected: str,
    on_pick: Callable[[str], None],
    on_close: Optional[Callable[[], None]] = None,
    close_on_outside_click: bool = False,
) -> tk.Frame:
    """
    Show the type list over an anchor large enough to hold it, else under the anchor.
    It closes after a pick and when the cursor leaves it.
    With close_on_outside_click it stays open under the cursor's moves,
    and closes on a pick, on a click outside it and on Escape instead;
    on_close runs in each case.
    """
    host = anchor if _can_hold_popup(anchor) else anchor.winfo_toplevel()
    x, y = (0, 0) if host is anchor else _position_under(anchor, host)

    # The fixed name makes Tk replace a popup that is still open in the same host.
    popup = tk.Frame(host, bg=HIGHLIGHT_BG, name="texture_type_popup")
    popup.place(
        x=x,
        y=y,
        width=POPUP_SIZE,
        height=POPUP_SIZE,
        anchor="nw",
        # Window coordinates must not be shifted by the window's padding.
        bordermode="inside" if host is anchor else "outside",
    )

    def close(*_):
        popup.destroy()
        if on_close:
            on_close()

    def pick(texture_type: str, *_):
        on_pick(texture_type)
        close()

    type_frame = TextureTypeFrame(popup, pick, selected)
    type_frame.pack(fill="both", expand=True, padx=8, pady=8)

    if close_on_outside_click:
        _close_on_outside_press(popup, close)
        _bind_while_open(popup, "<Escape>", close)
    else:
        # Py3.13 Leave Event behavior change hacky fix:
        #   Abuse type_frame drawing above popup and stealing cursor focus
        #   freezing popup leave_event until the cursors moves back into popup freeing it
        popup.bind("<Leave>", close)

    return popup


def _close_on_outside_press(popup: tk.Frame, close: Callable[[], None]) -> None:
    def on_press(event):
        if event.num in CLICK_BUTTONS and not is_within(event.widget, popup):
            close()

    _bind_while_open(popup, "<ButtonPress>", on_press)


def _bind_while_open(
    popup: tk.Frame, sequence: str, handler: Callable[[tk.Event], None]
) -> None:
    """
    Bind the sequence on the popup's window until the popup is destroyed.
    """
    window = popup.winfo_toplevel()

    def on_event(event):
        # An earlier handler of the same event may have destroyed the popup already.
        if popup.winfo_exists():
            handler(event)

    unbind = bind_window(window, sequence, on_event)
    popup.bind("<Destroy>", lambda _: unbind(), add="+")


def _can_hold_popup(widget: tk.Widget) -> bool:
    return min(widget.winfo_width(), widget.winfo_height()) >= POPUP_SIZE


def _position_under(anchor: tk.Widget, window: tk.Misc) -> tuple[int, int]:
    """
    Window coordinates below the anchor, shifted as needed to stay inside the window.
    """
    x = anchor.winfo_rootx() - window.winfo_rootx()
    y = anchor.winfo_rooty() - window.winfo_rooty() + anchor.winfo_height()

    return (
        max(0, min(x, window.winfo_width() - POPUP_SIZE)),
        max(0, min(y, window.winfo_height() - POPUP_SIZE)),
    )


class TextureTypeFrame(ScrollableFrame):
    def __init__(
        self, parent, handle_texture_type_click, selected: str, *args, **kwargs
    ):
        tk.Frame.__init__(self, parent, bg="#111", width=256, height=256)
        self.config(*args, **kwargs)
        self.parent = parent

        self.handle_texture_type_click = handle_texture_type_click
        self.selected = selected
        self.create_widgets()

    def create_widgets(self):
        custom_type = EntryWithPlaceholder(self, placeholder="Custom", **TYPE_STYLE)
        custom_type.pack(side="bottom", fill="x")

        def submit_custom_type(event):
            text = event.widget.get()
            if not text:
                return
            if not is_valid_texture_type(text):
                show_error()
                return
            self.handle_texture_type_click(text)

        is_custom = bool(self.selected) and self.selected not in TEXTURE_TYPES
        if is_custom:
            _fill_entry(custom_type, self.selected)

        show_error = self._create_error_line(custom_type)

        _bind_hover(custom_type, rest_bg=HIGHLIGHT_BG if is_custom else ROW_BG)
        custom_type.bind("<Return>", submit_custom_type)
        custom_type.bind("<Button-1>", submit_custom_type)
        custom_type.focus()

        tk.Label(
            self,
            font=("Arial", "10", "bold"),
            fg="#444",
            bg=self["bg"],
            anchor="center",
            text="Either pick one of the above\noptions or type and hit Enter",
        ).pack(side="bottom", fill="x")

        for texture_type in TEXTURE_TYPES:
            texture_type_label = tk.Label(self, text=texture_type, **TYPE_STYLE)
            texture_type_label.pack(side="top", fill="x", pady=(0, 1))

            rest_bg = HIGHLIGHT_BG if texture_type == self.selected else ROW_BG
            _bind_hover(texture_type_label, rest_bg)
            texture_type_label.bind(
                "<Button-1>", partial(self.handle_texture_type_click, texture_type)
            )

    def _create_error_line(self, entry: tk.Entry) -> Callable[[], None]:
        """
        Returns the function which shows the line under the entry, until the next edit.
        """
        error_line = tk.Label(
            self,
            font=("Arial", "10", "bold"),
            fg=ERROR_FG,
            bg=self["bg"],
            text=INVALID_CUSTOM_TEXT,
        )

        # Kept on self: a garbage collected StringVar unsets its Tcl variable.
        self.custom_text = tk.StringVar(self, value=tk.Entry.get(entry))
        entry.config(textvariable=self.custom_text)
        self.custom_text.trace_add("write", lambda *_: error_line.pack_forget())

        return partial(error_line.pack, side="bottom", fill="x", before=entry)


def _bind_hover(widget: tk.Widget, rest_bg: str) -> None:
    widget.config(bg=rest_bg)
    widget.bind("<Enter>", lambda e: e.widget.config(bg=HIGHLIGHT_BG))
    widget.bind("<Leave>", lambda e: e.widget.config(bg=rest_bg))


def _fill_entry(entry: EntryWithPlaceholder, text: str) -> None:
    entry.delete(0, "end")
    entry.insert(0, text)
    entry.config(fg=entry.default_fg_color)
    # Typing replaces the current name instead of appending to it.
    entry.select_range(0, "end")
    entry.icursor("end")
