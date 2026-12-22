import tkinter as tk
import tkinter.ttk as ttk
from typing import Optional

WHEEL_EVENTS = ("<MouseWheel>", "<Button-4>", "<Button-5>")
# Fraction of the content scrolled by one wheel notch
WHEEL_SPEED = 1 / 6
# event.delta of one wheel notch on Windows
WHEEL_DELTA = 120
# These scroll themselves through their class bindings
SELF_SCROLLING_CLASSES = ("Listbox", "Text")


# TODO: whole class is scuff

# Tkinter has no elegant way to implement scrollable frames and it obviously isn't built in
# Adapted from https://stackoverflow.com/a/76513452
class ScrollableFrame(tk.Frame):
    """
    A scrollable frame with a scroll bar to the right, which can be moved using the mouse wheel.

    Add content to the scrollable area by making self.interior the root object.
    One wheel notch scrolls wheel_step_px pixels, or a fraction of the content if None.
    """

    def __init__(
        self,
        parent,
        scrollbar_pad_x=(0, 0),
        *args,
        wheel_step_px: Optional[int] = None,
        **kwargs,
    ):
        tk.Frame.__init__(self, parent)
        self.config(*args, **kwargs)
        self.parent = parent
        self.wheel_step_px = wheel_step_px
        # Scroll distance smaller than a pixel, which Tk would round away
        self._pending_pixels = 0.0
        self._content_offset_x = 0

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0)

        # The Scrollbar, layout to the right
        # https://tkdocs.com/shipman/scrollbar.html
        # https://www.tcl.tk/man/tcl/TkCmd/scrollbar.htm

        self._scrollbar = ttk.Scrollbar(
            self, orient="vertical", style="no_arrows.Vertical.TScrollbar"
        )
        # print(self._scrollbar.configure(elementborderwidth=0, highlightcolor='#f00', bg='#0f0', activebackground='#00f', relief='flat', troughcolor='#f00'))
        # exit()
        # self._scrollbar = tk.Scrollbar(self, orient='vertical')
        self._scrollbar.grid(row=0, column=1, sticky="nes", padx=scrollbar_pad_x)

        # The Canvas which supports the Scrollbar Interface, layout to the left
        # Width of scrollbar is 14px
        self._canvas = tk.Canvas(
            self,
            bd=0,
            highlightthickness=0,
            width=self["width"] - 14,
            height=self["height"],
        )
        self._canvas.grid(row=0, column=0, sticky="nesw")
        self._canvas.config(bg=self["bg"])

        # Bind the Scrollbar to the canvas Scrollbar Interface
        self._canvas.configure(yscrollcommand=self._scrollbar.set)
        self._scrollbar.configure(command=self.yview_wrapper)

        # Reset the view
        self._canvas.xview_moveto(0)
        self._canvas.yview_moveto(0)

        # The scrollable area, placed into the canvas
        # All widgets to be scrolled have to use this Frame as parent
        self.interior = tk.Frame(self._canvas, bg=self["bg"])
        self.interior.parent = self

        self._canvas_frame = self._canvas.create_window(
            0, 0, window=self.interior, anchor="nw"
        )

        self.interior.bind("<Configure>", self._on_interior_configure)
        self._canvas.bind("<Configure>", self._on_canvas_configure)

        _bind_wheel_events(self._root())
        for sequence in WHEEL_EVENTS:
            self._scrollbar.bind(sequence, self._on_scrollbar_wheel)

    def set_content_offset_x(self, x: int) -> None:
        """
        Shift the content right by x pixels without changing the vertical scroll position.
        """
        if x == self._content_offset_x:
            return

        self._content_offset_x = x
        self._canvas.coords(self._canvas_frame, x, 0)

    def see(self, child: tk.Widget) -> None:
        """
        Scroll a direct child of interior to the top, unless it is fully visible.
        """
        # A frame which was just shown or filled has no final size yet.
        self.update_idletasks()

        visible_top = self._canvas.canvasy(0)
        visible_bottom = visible_top + self._canvas.winfo_height()
        top, bottom = child.winfo_y(), child.winfo_y() + child.winfo_height()
        if top < visible_top or bottom > visible_bottom:
            self._canvas.yview_moveto(top / self.interior.winfo_reqheight())

    def yview_wrapper(self, *args):
        # logging.getLogger().debug(f"yview_wrapper({args})")
        moveto_val = float(args[1])
        new_moveto_val = str(moveto_val) if moveto_val > 0 else "0.0"
        return self._canvas.yview("moveto", new_moveto_val)

    def _on_interior_configure(self, event):
        """
        Configure canvas size and scroll region according to the interior frame's size
        """
        reqwidth, reqheight = (
            self.interior.winfo_reqwidth(),
            self.interior.winfo_reqheight(),
        )
        self._canvas.config(scrollregion=f"0 0 {reqwidth} {reqheight}")
        if self.interior.winfo_reqwidth() != self._canvas.winfo_width():
            # print(f'Interior Configure: Interior Width {self.interior.winfo_reqwidth()} != Canvas Width {self._canvas.winfo_width()}')
            # Update the canvas's width to fit the inner frame.
            self._canvas.config(width=self.interior.winfo_reqwidth())

    def _on_canvas_configure(self, event):
        # logging.getLogger().debug(f"_configure_canvas")
        # if self.interior.winfo_reqwidth() != self._canvas.winfo_width():
        if self.interior.winfo_reqwidth() != self._canvas.winfo_width():
            # print(f'Canvas Configure: Interior Width {self.interior.winfo_reqwidth()} != Canvas Width {self._canvas.winfo_width()}')
            # Update the inner frame's width to fill the canvas.
            self._canvas.itemconfigure(
                self._canvas_frame, width=self._canvas.winfo_width()
            )

    def scroll_by_wheel(self, event):
        notches = _wheel_notches(event)

        # Whole notches span many pixels, so Tk can round them itself.
        if notches % 1 == 0:
            self._pending_pixels = 0.0
            self._scroll_by_fraction(-notches * self._notch_fraction())
            return

        self._scroll_by_small_step(-notches * self._notch_fraction())

    def _notch_fraction(self) -> float:
        if self.wheel_step_px is None:
            return WHEEL_SPEED

        return self.wheel_step_px / self.interior.winfo_reqheight()

    def _scroll_by_small_step(self, step):
        height = self.interior.winfo_reqheight()
        distance = step * height

        if distance * self._pending_pixels < 0:
            self._pending_pixels = 0.0

        # Distance must not build up against an edge.
        top, bottom = self._canvas.yview()
        if (distance < 0 and top <= 0) or (distance > 0 and bottom >= 1):
            self._pending_pixels = 0.0
            return

        self._pending_pixels += distance
        pixels = int(self._pending_pixels)
        if pixels:
            self._pending_pixels -= pixels
            self._scroll_by_fraction(pixels / height)

    def _scroll_by_fraction(self, step):
        fraction = self._canvas.yview()[0] + step
        self._canvas.yview_moveto(max(0, fraction))

    def _on_scrollbar_wheel(self, event):
        self.scroll_by_wheel(event)

        # The class binding would send "scroll" arguments,
        # which yview_wrapper reads as a position.
        return "break"


def _bind_wheel_events(root):
    """
    Bind the wheel once per application: the frame to scroll is looked up on each event,
    so destroyed frames leave no bindings behind.
    """
    if getattr(root, "_wheel_events_bound", False):
        return

    for sequence in WHEEL_EVENTS:
        root.bind_all(sequence, _on_wheel, add="+")
    root._wheel_events_bound = True


def _on_wheel(event):
    frame = _find_scrollable_frame(event.widget)
    if frame:
        frame.scroll_by_wheel(event)


def _find_scrollable_frame(widget):
    # Stops at the window: a Toplevel's master may sit inside a frame of another window.
    while isinstance(widget, tk.Widget):
        if widget.winfo_class() in SELF_SCROLLING_CLASSES:
            return None

        # TextureTypeFrame subclasses ScrollableFrame without running its __init__.
        if isinstance(widget, ScrollableFrame) and hasattr(widget, "_canvas"):
            return widget

        widget = widget.master

    return None


def _wheel_notches(event):
    """
    Return the wheel movement in notches, positive when scrolling up.
    """
    # X11 with Tk 8.6 reports the wheel as buttons 4 and 5.
    if event.num == 4:
        return 1
    if event.num == 5:
        return -1

    # Kept fractional: macOS sends many small deltas, so a whole notch each is too fast.
    return event.delta / WHEEL_DELTA
