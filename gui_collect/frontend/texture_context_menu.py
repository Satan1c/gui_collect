import tkinter as tk
from typing import Optional

from gui_collect.backend.analysis.structs import Texture
from gui_collect.common import reveal_file


class TextureContextMenu(tk.Menu):
    """
    One menu for every grid item: a menu per item makes building and destroying the grid slow.
    """

    def __init__(self, parent: tk.Misc):
        tk.Menu.__init__(self, parent, tearoff=0)
        self.texture: Optional[Texture] = None

        self.add_command(label="Copy Texture Hash", command=self._copy_hash)
        self.add_command(label="Show in File Explorer", command=self._reveal)

    def popup(self, texture: Texture, event: tk.Event) -> None:
        self.texture = texture
        try:
            self.tk_popup(event.x_root, event.y_root)
        finally:
            self.grab_release()

    def _copy_hash(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.texture.hash)

    def _reveal(self) -> None:
        reveal_file(self.texture.path)
