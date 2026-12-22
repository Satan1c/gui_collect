import tkinter as tk
from typing import Callable

# Buttons 4 and 5 are the scroll wheel on X11.
CLICK_BUTTONS = (1, 2, 3)
BORDER_WIDTH = 1
BORDER_COLOR = "#666"

# The open dropdown of each window.
# Entries are removed on close and on destroy: the value refers to its key,
# so a WeakKeyDictionary would not release a destroyed window.
_open_dropdowns: dict[tk.Misc, "Dropdown"] = {}


class Dropdown(tk.Frame):
    """
    Frame placed over the anchor's window, under the anchor or above it.
    It takes no part in geometry management, so showing it resizes nothing.
    on_dismiss is called on a press outside it and the anchor, on Escape,
    and when another dropdown of the window is shown; it has to call hide().
    """

    def __init__(
        self, anchor: tk.Widget, on_dismiss: Callable[[], None], **frame_kwargs
    ):
        super().__init__(
            anchor.winfo_toplevel(),
            highlightthickness=BORDER_WIDTH,
            highlightbackground=BORDER_COLOR,
            highlightcolor=BORDER_COLOR,
            **frame_kwargs,
        )
        self.anchor = anchor
        self.on_dismiss = on_dismiss
        self._height = 1
        self._unbinds: list[Callable[[], None]] = []

        self.anchor.bind("<Configure>", lambda _: self._follow_anchor(), add="+")
        self.anchor.bind("<Destroy>", lambda _: self._on_anchor_destroy(), add="+")
        # An event and not a destroy() override: Tcl destroys a closed window on its own.
        self.bind("<Destroy>", lambda _: self._unregister(), add="+")

    def show(self, height: int) -> None:
        """
        Show at this height, or less if the window has no room for it.
        """
        other = _open_dropdowns.get(self.master)
        if other is not None and other is not self:
            other.on_dismiss()

        _open_dropdowns[self.master] = self
        if not self.is_open():
            self._bind_window_events()

        self._height = height
        self._place_by_anchor()
        self.lift()

    def hide(self) -> None:
        if not self.is_open():
            return

        # An unmapped widget keeps the focus, and would take keys which are typed unseen.
        focused = self.focus_get()
        if focused is not None and is_within(focused, self):
            self.anchor.focus_set()

        self.place_forget()
        self._unbind_window_events()
        self._unregister()

    def is_open(self) -> bool:
        return bool(self.winfo_exists()) and self.winfo_manager() == "place"

    def _unregister(self) -> None:
        if _open_dropdowns.get(self.master) is self:
            del _open_dropdowns[self.master]

    def _bind_window_events(self) -> None:
        self._unbinds = [
            bind_window(self.master, sequence, handler)
            for sequence, handler in (
                ("<ButtonPress>", self._on_press),
                ("<Escape>", lambda _: self._dismiss()),
                ("<Configure>", self._on_window_configure),
            )
        ]

    def _unbind_window_events(self) -> None:
        for unbind in self._unbinds:
            unbind()

        self._unbinds = []

    def _on_anchor_destroy(self) -> None:
        self._unbind_window_events()
        self.destroy()

    def _dismiss(self) -> None:
        if self.is_open():
            self.on_dismiss()

    def _on_press(self, event) -> None:
        if event.num not in CLICK_BUTTONS:
            return

        if not any(is_within(event.widget, own) for own in (self, self.anchor)):
            self._dismiss()

    def _on_window_configure(self, event) -> None:
        # The window's bindings also get the events of every widget in it.
        if str(event.widget) == str(self.master):
            self._follow_anchor()

    def _follow_anchor(self) -> None:
        # Deferred: the anchor is moved only after the window's geometry is recomputed.
        if self.is_open():
            self._root().after_idle(self._place_if_open)

    def _place_if_open(self) -> None:
        # Frames around the anchor may still be waiting to be laid out.
        self.update_idletasks()

        if self.is_open():
            self._place_by_anchor()

    def _place_by_anchor(self) -> None:
        window = self.master
        x = self.anchor.winfo_rootx() - window.winfo_rootx()
        top = self.anchor.winfo_rooty() - window.winfo_rooty()
        y, height = _fit_vertically(
            top, top + self.anchor.winfo_height(), window.winfo_height(), self._height
        )

        self.place(
            x=x,
            y=y,
            width=self.anchor.winfo_width(),
            height=height,
            # Window coordinates must not be shifted by the window's padding.
            bordermode="outside",
        )


def bind_window(
    window: tk.Misc, sequence: str, handler: Callable[[tk.Event], None]
) -> Callable[[], None]:
    """
    Add a binding of the sequence to the window. Returns the function which removes it.
    """
    funcid = window.bind(sequence, handler, add="+")

    def unbind():
        if window.winfo_exists():
            _remove_binding(window, sequence, funcid)

    # Deferred: unbinding deletes the command of the handler,
    # which Tk may still have queued for the event that is removing the binding.
    return lambda: window._root().after(0, unbind)


def _remove_binding(widget: tk.Misc, sequence: str, funcid: str) -> None:
    """
    Remove one handler of the sequence and keep the others.
    Misc.unbind() removes all of them before Python 3.13.
    """
    lines = widget.bind(sequence).split("\n")
    remaining = "\n".join(line for line in lines if f"[{funcid} " not in line)

    # A script of blank lines would still count as a binding.
    if not remaining.strip():
        remaining = ""

    widget.tk.call("bind", widget._w, sequence, remaining)
    widget.deletecommand(funcid)


def is_within(widget: tk.Misc, ancestor: tk.Misc) -> bool:
    return str(widget) == str(ancestor) or str(widget).startswith(f"{ancestor}.")


def _fit_vertically(
    top: int, bottom: int, window_height: int, height: int
) -> tuple[int, int]:
    """
    Y and height under the anchor if it fits there, else on the side with more room.
    """
    below = window_height - bottom
    if height <= below or below >= top:
        return bottom, max(1, min(height, below))

    height = max(1, min(height, top))

    return top - height, height
